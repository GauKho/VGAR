"""Compact, source-validated MCP boundary; detailed inference traces stay on disk."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
import logging
from pathlib import Path

from .config import PolicyConfig, write_json
from .handoff import validate_handoff
from .runner import retrieve

logger = logging.getLogger(__name__)


def fallback(*reasons):
    return {"status": "FALLBACK", "fallback_required": True, "reasons": list(reasons),
            "stop_reason": reasons[0] if reasons else "FALLBACK",
            "message": "Continue with the original VGAR tools; do not retry this issue in a loop.",
            "files": [], "functions": [], "evidence": [], "localization_status": "NOT_EVALUATED"}


class PolicyService:
    def __init__(self, config: PolicyConfig, config_path: Path, *, retriever=retrieve):
        self.config, self.path, self.retriever = config, config_path, retriever
        self.lock = asyncio.Lock()
        self.cache = OrderedDict()

    async def retrieve_code(self, issue: str):
        if not isinstance(issue, str) or not 1 <= len(issue.strip()) <= 12000:
            return fallback("INVALID_ISSUE")
        if issue in self.cache:
            raw = self.cache[issue]
            self.cache.move_to_end(issue)
            return self.compact(raw, cached=True)
        if self.lock.locked():
            return fallback("BUSY")
        async with self.lock:
            try:
                raw = await self.retriever(self.config, self.path, issue)
            except Exception:
                logger.exception("Policy retrieval failed")
                raw = {"fallback_required": True, "stop_reason": "HOST_ERROR"}
            self.cache[issue] = raw
            while len(self.cache) > 8:
                self.cache.popitem(last=False)
            compact = self.compact(raw, cached=False)
            if isinstance(raw, dict) and raw.get("log_directory"):
                folder = Path(raw["log_directory"]).resolve()
                if folder.parent == (Path(self.config.runtime_root) / "runs").resolve():
                    write_json(folder / "mcp-response.json", compact)
            return compact

    def compact(self, raw, *, cached):
        decision = validate_handoff(raw, Path(self.config.repo_root), self.config.handoff_required_level)
        if decision["state"] != "HANDOFF_SUPPLIED":
            reasons = decision["reasons"]
            if isinstance(raw, dict) and raw.get("fallback_required") is True:
                reason = raw.get("stop_reason")
                if isinstance(reason, str) and reason.replace("_", "").isalnum() and len(reason) <= 80:
                    reasons = [reason]
            result = fallback(*reasons)
        else:
            context = decision["context"]
            result = {"status": "READY_FOR_REVIEW", "fallback_required": False,
                "stop_reason": raw["stop_reason"],
                "message": "Source-backed candidates. Check relevance, investigate further and test your repair.",
                "files": context["files"], "functions": context["functions"],
                "evidence": [{k: item[k] for k in ("id", "path", "lines", "snippet")} for item in context["evidence"]],
                "graph_version": context["graph_version"], "localization_status": "NOT_EVALUATED"}
        result["cached"] = cached
        if isinstance(raw, dict) and isinstance(raw.get("run_id"), str):
            result["run_id"] = raw["run_id"]
        return result
