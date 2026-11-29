"""Optional MCP endpoint. Starting or listing this server never loads model weights."""
from __future__ import annotations

import os
from pathlib import Path
import sys

from vgar.mcp.logging_setup import configure_server_logging
from vgar.mcp.server_factory import create_server

from .config import PolicyConfig
from .service import PolicyService

mcp = create_server("vgar-policy")
_service: PolicyService | None = None


@mcp.tool()
async def retrieve_code(issue: str) -> dict:
    """Locate code for an issue using the local fine-tuned model and native VGAR graph/source tools.

    Call BEFORE editing code. This tool cannot modify source or execute tests.
    If fallback_required is true, use the original VGAR tools and label the fallback.
    Pass the original issue as-is. Call once before investigating/editing code for a new task.
    READY_FOR_REVIEW means source evidence is valid; relevance/correctness still need review.
    Detailed internal tool traces and model logs stay on the host, outside the tool response.
    """
    global _service
    if _service is None:
        path = Path(os.environ["VGAR_POLICY_CONFIG"])
        cfg = PolicyConfig.load(path)
        cfg.check_runtime()
        _service = PolicyService(cfg, path)
    return await _service.retrieve_code(issue)


def main():
    global _service
    # Validate configuration without importing torch, transformers or peft.
    path = Path(os.environ["VGAR_POLICY_CONFIG"])
    cfg = PolicyConfig.load(path)
    cfg.check_runtime()
    root = Path(cfg.runtime_root)
    root.mkdir(parents=True, exist_ok=True)
    _service = PolicyService(cfg, path)
    # Redirect the OS stderr handle too: SDK handlers created at import time
    # retain that handle. Stdout remains exclusively MCP JSON-RPC.
    with (root / "policy-server.log").open("a", encoding="utf-8") as log:
        os.dup2(log.fileno(), sys.stderr.fileno())
        configure_server_logging()
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
