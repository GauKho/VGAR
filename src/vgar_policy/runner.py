"""Host-owned subprocess lifecycle, timeout, serialization and inference receipts."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import hashlib
import os
from pathlib import Path
import signal
import subprocess
import time
import uuid

from filelock import FileLock, Timeout

from .config import PolicyConfig, write_json
from .reporting import failure
from .paths import package_directory


async def terminate_tree(process):
    if process.returncode is not None:
        return
    if os.name == "nt":
        killer = await asyncio.create_subprocess_exec("taskkill", "/PID", str(process.pid), "/T", "/F",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        await killer.wait()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    await process.wait()


async def communicate(process, body, timeout):
    try:
        return await asyncio.wait_for(process.communicate(body), timeout)
    finally:
        if process.returncode is None:
            await terminate_tree(process)


async def retrieve(cfg: PolicyConfig, config_path: Path, issue: str):
    if not isinstance(issue, str) or not 1 <= len(issue.strip()) <= 12000:
        return failure("INVALID_ISSUE", "Issue must contain 1..12000 characters")
    cfg.check_runtime()
    root = Path(cfg.runtime_root)
    root.mkdir(parents=True, exist_ok=True)
    lock = FileLock(root / "gpu.lock")
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return failure("BUSY", "Another retrieval worker holds the GPU lock")
    try:
        return await _retrieve_locked(cfg, config_path, issue, root)
    finally:
        lock.release()


async def _retrieve_locked(cfg, config_path, issue, root):
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    run_dir = root / "runs" / run_id
    run_dir.mkdir(parents=True)
    started = time.monotonic()
    write_json(run_dir / "host-config.json", cfg.model_dump())
    write_json(run_dir / "request.json", {"issue": issue, "run_id": run_id,
                                         "configuration_source": str(config_path.resolve()),
                                         "client_session": os.environ.get("VGAR_POLICY_CLIENT_SESSION")})
    source = Path(cfg.source_root)
    policy_package=package_directory(source,'vgar_policy')
    core_package=package_directory(source,'vgar')
    recorded = list(policy_package.glob("*.py")) + [
        core_package / "mcp/servers/graph_server.py", core_package / "mcp/servers/repository_server.py"]
    write_json(run_dir / "code-identity.json", {str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
                                               for p in recorded})
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(Path(cfg.source_root) / "src"), cfg.source_root]),
        "PYTHONUTF8": "1", "PYTHON_DOTENV_DISABLED": "1", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    try:
        with (run_dir / "worker.log").open("wb") as stderr:
            spawn = asyncio.create_task(asyncio.create_subprocess_exec(cfg.worker_python, "-B", "-m", "vgar_policy.worker",
                "--config", str((run_dir / "host-config.json").resolve()), "--run-dir", str(run_dir),
                cwd=cfg.repo_root, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=stderr, **kwargs))
            try:
                process = await asyncio.shield(spawn)
            except asyncio.CancelledError:
                process = await spawn
                await terminate_tree(process)
                raise
            try:
                stdout, _ = await communicate(process, json.dumps({"issue": issue}).encode("utf-8"), cfg.max_seconds)
                write_json(run_dir / "worker-exit.json", {"exit_code": process.returncode})
                if process.returncode != 0:
                    result = failure("WORKER_EXIT", "Worker failed; inspect worker.log")
                else:
                    result = json.loads(stdout.decode("utf-8"))
                    if not isinstance(result, dict):
                        raise ValueError("Worker output is not an object")
            except asyncio.TimeoutError:
                result = failure("TIMEOUT", "Worker exceeded total request deadline and was terminated")
    except asyncio.CancelledError:
        write_json(run_dir / "cancelled.json", {"cancelled": True, "worker_tree_terminated": True})
        raise
    except Exception as exc:
        result = failure("HOST_ERROR", str(exc)[:500])
    result["run_id"] = run_id
    result["total_seconds"] = time.monotonic() - started
    result["log_directory"] = str(run_dir)
    write_json(run_dir / "result.json", result)
    return result
