"""Managed retrieval -> verified context -> unchanged OpenCode coding workflow."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
import zipfile

from filelock import FileLock
from pydantic import BaseModel, ConfigDict, Field

from .config import PolicyConfig, write_json
from .handoff import coding_prompt, validate_handoff
from .progress import follow_worker
from .reporting import failure
from .runner import communicate, retrieve, terminate_tree


class WorkflowConfig(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    policy_config: str
    opencode_binary: str
    opencode_config: str
    coding_model: str
    xdg_data_home: str
    xdg_cache_home: str
    context_bytes: int = Field(default=10000, ge=2000, le=12000)

    @classmethod
    def load(cls, path):
        result = cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8-sig")))
        for name in ("policy_config", "opencode_binary", "opencode_config", "xdg_data_home", "xdg_cache_home"):
            if not Path(getattr(result, name)).is_absolute():
                raise ValueError(f"{name} must be absolute")
        return result


def opencode_environment(config: WorkflowConfig, run: Path) -> dict:
    """Private sessions/config; existing provider credentials remain in user data."""
    env = dict(os.environ)
    # Ignore inherited config overrides, so the host pins the exact same coding
    # configuration/model in both modes. Never copy provider secrets to receipts.
    for name in ("OPENCODE_CONFIG_CONTENT", "OPENCODE_CONFIG", "OPENCODE_DB"):
        env.pop(name, None)
    frozen = run / "opencode-config.json"
    env.update(OPENCODE_CONFIG=str(frozen) if frozen.is_file() else config.opencode_config,
               XDG_CONFIG_HOME=str(run / "user-config"),
               XDG_STATE_HOME=str(run / "user-state"),
               XDG_DATA_HOME=config.xdg_data_home, XDG_CACHE_HOME=config.xdg_cache_home,
               OPENCODE_DB=str(run / "opencode.db"), PYTHON_DOTENV_DISABLED="1", PYTHONUTF8="1")
    pinned=run/'policy-config.json'
    policy=PolicyConfig.load(pinned if pinned.is_file() else config.policy_config)
    env.update(VGAR_STATS_RUN=str(run),VGAR_STATS_PYTHON=policy.mcp_python)
    return env


async def prepare(policy, config_path, issue, mode, run, *, retriever=retrieve, progress=True, context_bytes=10000):
    """Exactly one host retrieval when enabled; cancellation never starts coding."""
    write_json(run / "request.json", {"issue": issue, "mode": mode, "coding_started": False})
    if mode == "off":
        result = None
        decision = {"state": "DISABLED", "reasons": [], "context": None}
    else:
        try:
            operation = retriever(policy, config_path, issue)
            result = await follow_worker(operation, runs_root=Path(policy.runtime_root) / "runs") if progress else await operation
        except Exception as exc:
            result = failure("RETRIEVAL_HOST_ERROR", str(exc))
        write_json(run / "retrieval.json", result)
        decision = validate_handoff(result, Path(policy.repo_root), policy.handoff_required_level, context_bytes)
    write_json(run / "handoff.json", decision)
    prompt = coding_prompt(issue, decision, mode)
    (run / "coding-prompt.txt").write_text(prompt, encoding="utf-8")
    return decision, prompt, result


async def launch_coding(config, policy, run, prompt):
    # Interactive child deliberately inherits the user's terminal. No shell
    # interpolation, --auto permission bypass or credential-bearing arguments.
    arguments = [config.opencode_binary, policy.repo_root, "--standalone"]
    if prompt.strip():
        arguments.extend(["--prompt", prompt])
    spawn = asyncio.create_task(asyncio.create_subprocess_exec(*arguments, cwd=policy.repo_root,
        env=opencode_environment(config, run),
        **({} if os.name == "nt" else {"start_new_session": True})))
    try:
        process = await asyncio.shield(spawn)
    except asyncio.CancelledError:
        process = await spawn
        await terminate_tree(process)
        raise
    try:
        return await process.wait()
    finally:
        if process.returncode is None:
            await terminate_tree(process)


async def export_session(config, policy, run):
    async def command(*args):
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        process = await asyncio.create_subprocess_exec(config.opencode_binary, *args,
            cwd=policy.repo_root, env=opencode_environment(config, run),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, **flags)
        out, _ = await communicate(process, None, 30)
        if process.returncode:
            raise RuntimeError("OpenCode session export failed")
        return json.loads(out.decode("utf-8-sig"))

    sessions = await command("session", "list", "--format", "json", "--max-count", "1", "--standalone")
    if not sessions:
        return {"session_exported": False, "reason": "NO_SESSION"}
    session = await command("session", "export", sessions[0]["id"], "--standalone")
    write_json(run / "opencode-session.json", session)
    info = session.get("info", {})
    tools = [part for message in session.get("messages", []) for part in message.get("content", [])
             if isinstance(part, dict) and part.get("type") == "tool"]
    return {"session_exported": True, "session_id": info.get("id"), "model": info.get("model"),
            "tokens": info.get("tokens"), "time": info.get("time"), "tool_entries": len(tools),
            "tool_errors": sum(p.get("state", {}).get("status") == "error" for p in tools),
            "handoff_used_by_coding": "NOT_EVALUATED", "repair_correctness": "NOT_EVALUATED"}


def bundle(run: Path, result):
    """Package only this invocation's receipts/logs; exclude weights and databases."""
    with zipfile.ZipFile(run.with_suffix(".zip"), "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(run.rglob("*")):
            if path.is_file() and path.suffix in {".json", ".jsonl", ".txt", ".log"} and path.parent == run:
                archive.write(path, "workflow/" + path.name)
        if isinstance(result, dict) and result.get("log_directory"):
            worker = Path(result["log_directory"]).resolve()
            expected = (run.parents[1] / "runs").resolve()
            if worker.parent == expected:
                for path in sorted(worker.iterdir()):
                    if path.is_file() and path.suffix in {".json", ".jsonl", ".txt", ".log"}:
                        archive.write(path, "retrieval/" + path.name)


async def run_workflow(config: WorkflowConfig, issue: str, mode: str, *, prepare_only=False,
                       retriever=retrieve, coding=launch_coding, exporter=export_session, progress=True):
    if mode not in {"on", "off"} or not isinstance(issue, str) or not 1 <= len(issue.strip()) <= 12000:
        raise ValueError("Expected on/off and an issue of 1..12000 characters")
    policy = PolicyConfig.load(config.policy_config)
    policy.check_runtime()
    if any((Path(policy.repo_root) / p).exists() for p in ("opencode.json", "opencode.jsonc", ".opencode")):
        raise ValueError("Project OpenCode configuration could override the host-pinned profile")
    coding_config = json.loads(Path(config.opencode_config).read_text(encoding="utf-8-sig"))
    if coding_config.get("model") != config.coding_model:
        raise ValueError("Coding model does not match the host-pinned configuration")
    servers = coding_config.get("mcp", {}).get("servers", {})
    if "vgar-policy" in servers:
        raise ValueError("Managed workflow already retrieves once; remove the optional vgar-policy MCP endpoint")
    root = Path(policy.runtime_root)
    root.mkdir(parents=True, exist_ok=True)
    # A second invocation must not retrieve while OpenCode is editing this repo.
    with FileLock(root / "workflow.lock", timeout=0):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
        run = root / "workflows" / stamp
        run.mkdir(parents=True)
        for server in coding_config.get("mcp", {}).get("servers", {}).values():
            environment = server.get("environment", {})
            if "VGAR_MCP_AUDIT_LOG" in environment:
                name = Path(environment["VGAR_MCP_AUDIT_LOG"]).name
                environment["VGAR_MCP_AUDIT_LOG"] = str(run / name)
        started = time.monotonic()
        summary = {"mode": mode, "coding_model": config.coding_model, "status": "PREPARING",
                   "coding_started": False, "repair_correctness": "NOT_EVALUATED",
                   "localization_status": "NOT_EVALUATED", "handoff_used_by_coding": "NOT_EVALUATED"}
        write_json(run / "workflow-config.json", config.model_dump())
        write_json(run / "policy-config.json", policy.model_dump())
        write_json(run / "opencode-config.json", coding_config)
        write_json(run / "code-identity.json", {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in Path(__file__).parent.glob("*.py")})
        result = None
        print(f"Workflow logs: {run}", file=sys.stderr, flush=True)
        try:
            retrieval_started = time.monotonic()
            decision, prompt, result = await prepare(policy, Path(config.policy_config), issue, mode, run,
                retriever=retriever, progress=progress, context_bytes=config.context_bytes)
            summary.update(handoff_state=decision["state"], fallback_reasons=decision["reasons"],
                           retrieval_stage_seconds=round(time.monotonic() - retrieval_started, 3))
            if isinstance(result, dict):
                summary["retrieval"] = {k: result.get(k) for k in
                    ("status", "stop_reason", "fallback_reasons", "run_id", "log_directory", "metrics", "total_seconds")}
            print(f"Retrieval: {decision['state']}; coding model: {config.coding_model}", file=sys.stderr, flush=True)
            if prepare_only:
                summary["status"] = "PREPARED_ONLY"
            else:
                summary.update(status="CODING_RUNNING", coding_started=True)
                write_json(run / "summary.json", summary)
                coding_started = time.monotonic()
                summary["coding_exit_code"] = await coding(config, policy, run, prompt)
                summary["coding_process_seconds"] = round(time.monotonic() - coding_started, 3)
                summary["status"] = "CODING_EXITED" if summary["coding_exit_code"] == 0 else "CODING_ERROR"
                try:
                    summary["coding_session"] = await exporter(config, policy, run)
                except Exception as exc:
                    summary["session_export_error"] = str(exc)
        except (asyncio.CancelledError, KeyboardInterrupt):
            summary["status"] = "CANCELLED"
            raise
        except Exception as exc:
            summary.update(status="HOST_ERROR", error=str(exc))
            raise
        finally:
            summary["total_seconds"] = round(time.monotonic() - started, 3)
            # A standalone read-only snapshot also survives TUI/CLI export failure.
            from .telemetry import latest_snapshot
            summary['usage']=latest_snapshot(run)
            write_json(run / "summary.json", summary)
            bundle(run, result)
            print(f"Result ZIP: {run.with_suffix('.zip')}", file=sys.stderr, flush=True)
        return run, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--issue-file", required=True)
    parser.add_argument("--mode", choices=["on", "off"], default="off")
    parser.add_argument("--prepare-only", action="store_true", help="Run retrieval and save prompt, without launching coding")
    args = parser.parse_args()
    try:
        _, summary = asyncio.run(run_workflow(WorkflowConfig.load(args.config),
            Path(args.issue_file).read_text(encoding="utf-8-sig"), args.mode, prepare_only=args.prepare_only))
    except KeyboardInterrupt:
        raise SystemExit(130)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    raise SystemExit(0 if summary["status"] in {"PREPARED_ONLY", "CODING_EXITED"} else 2)


if __name__ == "__main__":
    main()
