"""OpenCode with an optional policy MCP; no host prefetch or raw model progress UI."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import uuid
import zipfile

from filelock import FileLock

from .config import PolicyConfig, write_json
from .workflow import WorkflowConfig, export_session, launch_coding


def selected_config(config, policy, run, mode):
    value = json.loads(Path(config.opencode_config).read_text(encoding="utf-8-sig"))
    if value.get("model") != config.coding_model:
        raise ValueError("Coding model differs from pinned host configuration")
    servers = value["mcp"]["servers"]
    if "vgar-policy" not in servers:
        raise ValueError("Use a policy MCP profile for this launcher")
    if mode == "off":
        del servers["vgar-policy"]
        instruction = str(Path(config.opencode_config).parent / "policy-instructions.txt")
        value["instructions"] = [p for p in value.get("instructions", []) if p != instruction]
    else:
        servers["vgar-policy"]["environment"].update(
            VGAR_POLICY_CONFIG=str(run / "policy-config.json"), VGAR_POLICY_CLIENT_SESSION=run.name)
    for server in servers.values():
        env = server.get("environment", {})
        if "VGAR_MCP_AUDIT_LOG" in env:
            env["VGAR_MCP_AUDIT_LOG"] = str(run / Path(env["VGAR_MCP_AUDIT_LOG"]).name)
    return value


def collect(run, policy, summary):
    """Attach only workers attributed to this MCP client; preserve failures too."""
    folders, entries = [], []
    for request in sorted((Path(policy.runtime_root) / "runs").glob("*/request.json")):
        try:
            if json.loads(request.read_text(encoding="utf-8"))["client_session"] != run.name:
                continue
            folders.append(request.parent)
            result_path = request.parent / "result.json"
            result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {"status": "INCOMPLETE"}
            compact_path = request.parent / "mcp-response.json"
            compact = json.loads(compact_path.read_text(encoding="utf-8")) if compact_path.is_file() else {}
            entries.append({"run_id": request.parent.name, "status": result.get("status"),
                "stop_reason": result.get("stop_reason"), "metrics": result.get("metrics"),
                "mcp_status": compact.get("status"), "fallback_required": compact.get("fallback_required"),
                "total_seconds": result.get("total_seconds")})
        except (OSError, ValueError, KeyError):
            continue
    summary["policy_workers"] = entries
    summary["policy_activity"] = "CALLED" if entries else "NO_WORKER_OBSERVED"
    write_json(run / "summary.json", summary)
    with zipfile.ZipFile(run.with_suffix(".zip"), "w", zipfile.ZIP_DEFLATED) as archive:
        for folder, prefix in [(run, "coding")] + [(p, "policy/" + p.name) for p in folders]:
            for path in sorted(folder.iterdir()):
                if path.is_file() and path.suffix in {".json", ".jsonl", ".txt", ".log"}:
                    archive.write(path, prefix + "/" + path.name)


async def run(config, issue, mode, *, coding=launch_coding, exporter=export_session):
    if mode not in {"on", "off"} or not isinstance(issue, str) or len(issue) > 12000:
        raise ValueError("Expected on/off and an optional issue of up to 12000 characters")
    policy = PolicyConfig.load(config.policy_config)
    policy.check_runtime()
    if any((Path(policy.repo_root) / p).exists() for p in ("opencode.json", "opencode.jsonc", ".opencode")):
        raise ValueError("Project config could override the pinned external MCP profile")
    root = Path(policy.runtime_root)
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(root / "workflow.lock", timeout=0):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
        folder = root / "mcp-sessions" / stamp
        folder.mkdir(parents=True)
        value = selected_config(config, policy, folder, mode)
        write_json(folder / "opencode-config.json", value)
        write_json(folder / "policy-config.json", policy.model_dump())
        write_json(folder / "workflow-config.json", config.model_dump())
        write_json(folder / "request.json", {"issue": issue, "mode": mode, "integration": "mcp"})
        summary = {"mode": mode, "integration": "mcp", "coding_model": config.coding_model,
                   "status": "CODING_RUNNING", "policy_activity": "NOT_EVALUATED",
                   "localization_status": "NOT_EVALUATED", "repair_correctness": "NOT_EVALUATED"}
        write_json(folder / "summary.json", summary)
        started = time.monotonic()
        try:
            # Original issue is passed verbatim. Delegation instructions are in
            # OpenCode's configured instruction file, not visible console logs.
            summary["coding_exit_code"] = await coding(config, policy, folder, issue)
            summary["status"] = "CODING_EXITED" if summary["coding_exit_code"] == 0 else "CODING_ERROR"
            try:
                summary["coding_session"] = await exporter(config, policy, folder)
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
            from .telemetry import latest_snapshot
            summary['usage']=latest_snapshot(folder)
            collect(folder, policy, summary)
        return folder, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--issue-file", help="Optional: otherwise type the task directly in OpenCode")
    parser.add_argument("--mode", choices=["on", "off"], default="on")
    args = parser.parse_args()
    try:
        folder, summary = asyncio.run(run(WorkflowConfig.load(args.config),
            Path(args.issue_file).read_text(encoding="utf-8-sig") if args.issue_file else "", args.mode))
    except KeyboardInterrupt:
        raise SystemExit(130)
    print(f"Đã lưu kết quả: {folder.with_suffix('.zip')}")
    raise SystemExit(0 if summary["status"] == "CODING_EXITED" else 2)


if __name__ == "__main__":
    main()
