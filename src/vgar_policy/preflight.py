"""CPU-only readiness: configuration, installed OpenCode and real MCP connections."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import urllib.parse
import urllib.request

from .config import PolicyConfig, write_json
from .workflow import WorkflowConfig, opencode_environment


def check(config: WorkflowConfig, *, policy_mcp=False):
    cfg = PolicyConfig.load(config.policy_config)
    cfg.check_runtime()
    project = Path(cfg.repo_root)
    if any((project / p).exists() for p in ("opencode.json", "opencode.jsonc", ".opencode")):
        raise ValueError("Project OpenCode configuration could override host-pinned configuration")
    run = Path(cfg.runtime_root) / "preflight" / str(time.time_ns())
    run.mkdir(parents=True)
    coding = json.loads(Path(config.opencode_config).read_text(encoding="utf-8-sig"))
    has_policy = "vgar-policy" in coding.get("mcp", {}).get("servers", {})
    if coding.get("model") != config.coding_model or has_policy != policy_mcp:
        raise ValueError("Invalid pinned coding configuration")
    write_json(run / "opencode-config.json", coding)
    expected = set(coding.get("mcp", {}).get("servers", {}))
    if not expected:
        raise ValueError("No original MCP servers configured")
    process = None
    receipt = {"model_requests_sent": False, "gpu_inference_run": False,
               "expected_servers": sorted(expected), "snapshots": [], "all_connected": False}
    adapter = Path(cfg.adapter_path) / "adapter_model.safetensors"
    receipt["adapter_pin_matches"] = adapter.is_file() and hashlib.sha256(adapter.read_bytes()).hexdigest() == cfg.adapter_sha256
    receipt["model_cache_exists"] = (Path(cfg.model_path) / "verified_weights.json").is_file()
    try:
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        debug = subprocess.run([config.opencode_binary, "debug", "config", "--standalone"],
            cwd=project, env=opencode_environment(config, run), capture_output=True,
            encoding="utf-8", timeout=30, check=True, **flags)
        sources = json.loads(debug.stdout)
        documents = [s for s in sources if s.get("type") == "document"]
        provider, model = config.coding_model.split("/", 1)
        if len(documents) != 1 or Path(documents[0]["path"]).resolve() != (run / "opencode-config.json").resolve():
            raise ValueError("OpenCode loaded an unexpected configuration document")
        selected = documents[0].get("info", {}).get("model")
        receipt["coding_model_matches"] = selected == {"providerID": provider, "model": model}
        receipt["coding_model"] = selected
        if not receipt["coding_model_matches"]:
            raise ValueError("OpenCode did not select the pinned coding model")
        process = subprocess.Popen([config.opencode_binary, "serve", "--hostname", "127.0.0.1", "--port", "0"],
            cwd=project, env=opencode_environment(config, run), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **flags)
        lines = queue.Queue()
        def pump():
            for line in process.stdout:
                lines.put(line.strip())
            lines.put(None)
        threading.Thread(target=pump, daemon=True).start()
        url = password = None
        deadline = time.monotonic() + 30
        while not url or not password:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("OpenCode startup timeout")
            line = lines.get(timeout=remaining)
            if line is None:
                raise RuntimeError("OpenCode exited before readiness")
            if line.startswith("server listening on "):
                url = line.removeprefix("server listening on ")
            elif line.startswith("server password "):
                password = line.removeprefix("server password ")
        auth = base64.b64encode(("opencode:" + password).encode()).decode()
        endpoint = url + "/api/mcp?" + urllib.parse.urlencode({"location[directory]": str(project)})
        for _ in range(45):
            request = urllib.request.Request(endpoint, headers={"Authorization": "Basic " + auth})
            with urllib.request.urlopen(request, timeout=15) as response:
                payload = json.load(response)
            states = {s["name"]: s.get("status", {}).get("status") for s in payload.get("data", [])}
            receipt["snapshots"].append(states)
            print("MCP readiness:", states, flush=True)
            if set(states) == expected and all(state == "connected" for state in states.values()):
                receipt["all_connected"] = True
                break
            time.sleep(1)
        return run, receipt
    finally:
        if process is not None and process.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                import signal
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=15)
        write_json(run / "readiness.json", receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--policy-mcp", action="store_true")
    args = parser.parse_args()
    run, receipt = check(WorkflowConfig.load(args.config), policy_mcp=args.policy_mcp)
    print(f"Readiness receipt: {run / 'readiness.json'}")
    raise SystemExit(0 if receipt["all_connected"] else 2)


if __name__ == "__main__":
    main()
