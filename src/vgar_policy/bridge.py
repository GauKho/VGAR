"""Actual stdio clients of unmodified VGAR graph/repository servers."""
from __future__ import annotations

import asyncio
import copy
import json
import os
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from .config import PolicyConfig, write_json

GRAPH_TOOLS = {"search_symbols", "find_task_anchors", "get_related_context", "get_callers", "get_callees"}
HOST_FIELDS = {"graph_version", "task_id", "issue_text", "failing_tests"}
READ_SOURCE = {"type": "function", "function": {
    "name": "read_source",
    "description": "Read source lines in a relative file (max 80 lines). Inspect returned_lines and next_start_line before reading further. Native VGAR read_file adapter; no writes.",
    "parameters": {"type": "object", "properties": {
        "path": {"type": "string"}, "start_line": {"type": "integer", "minimum": 1, "default": 1},
        "end_line": {"type": "integer", "minimum": 1}}, "required": ["path"], "additionalProperties": False}}}


def unpack(result) -> dict:
    value = result.structured_content
    if not isinstance(value, dict):
        value = json.loads("\n".join(getattr(x, "text", "") for x in result.content))
    if not isinstance(value, dict):
        raise ValueError("MCP returned a non-object envelope")
    if result.is_error:
        raise RuntimeError("MCP protocol returned isError")
    return value


class NativeBridge:
    def __init__(self, cfg: PolicyConfig, run_dir: Path, issue: str, task_id: str, *, graph_database: Path | None = None):
        self.cfg, self.run_dir, self.issue, self.task_id = cfg, run_dir, issue, task_id
        self.stack = AsyncExitStack()
        self.host_calls = 0
        self.graph_version = None
        self.graph_database = (graph_database or (run_dir / "graph.db")).resolve()
        if self.graph_database.is_relative_to(Path(cfg.repo_root).resolve()):
            raise ValueError("Graph database must remain outside the leased repository")

    async def __aenter__(self):
        self.cfg.check_runtime()
        await self.stack.__aenter__()
        try:
            self.sessions = {}
            original = {}
            for server in ("graph", "repository"):
                env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(Path(self.cfg.source_root) / "src"), self.cfg.source_root]),
                       "PYTHONUTF8": "1", "PYTHON_DOTENV_DISABLED": "1",
                       "VGAR_GRAPH_BACKEND": "sqlite", "VGAR_GRAPH_DATABASE": str(self.graph_database),
                       "VGAR_LEASE_ROOT": self.cfg.repo_root, "VGAR_REPOSITORY_ROOT": self.cfg.repo_root,
                       "VGAR_JOERN": "off", "VGAR_JARVIS": "off", "VGAR_MCP_LOG_LEVEL": "WARNING",
                       "VGAR_MCP_AUDIT_LOG": str(self.run_dir / f"{server}-audit.jsonl")}
                params = StdioServerParameters(command=self.cfg.mcp_python,
                    args=["-m", f"vgar.mcp.servers.{server}_server"], env=env, cwd=self.cfg.repo_root)
                stderr = self.stack.enter_context((self.run_dir / f"{server}-stderr.log").open("w", encoding="utf-8"))
                read, write = await self.stack.enter_async_context(stdio_client(params, errlog=stderr))
                session = await self.stack.enter_async_context(ClientSession(read, write))
                await asyncio.wait_for(session.initialize(), self.cfg.tool_timeout)
                catalog = await asyncio.wait_for(session.list_tools(), self.cfg.tool_timeout)
                self.sessions[server] = session
                original[server] = [tool.model_dump(mode="json", by_alias=True) for tool in catalog.tools]
            self.original_schemas = original
            write_json(self.run_dir / "native-schemas.json", original)
            schemas = []
            for tool in original["graph"]:
                if tool["name"] not in GRAPH_TOOLS:
                    continue
                parameters = copy.deepcopy(tool["inputSchema"])
                for name in HOST_FIELDS:
                    parameters.get("properties", {}).pop(name, None)
                parameters["required"] = [n for n in parameters.get("required", []) if n not in HOST_FIELDS]
                parameters["additionalProperties"] = False
                if tool["name"] == "get_related_context":
                    parameters["properties"]["budget_tokens"]["maximum"] = 1200
                    parameters["properties"]["budget_tokens"]["default"] = 1200
                if "depth" in parameters.get("properties", {}):
                    parameters["properties"]["depth"]["maximum"] = 2
                if "limit" in parameters.get("properties", {}):
                    parameters["properties"]["limit"]["maximum"] = 20
                schemas.append({"type": "function", "function": {"name": tool["name"],
                    "description": tool.get("description", "").split("\n\n")[0][:420] + " Host pins issue, task and graph snapshot.",
                    "parameters": parameters}})
            if {s["function"]["name"] for s in schemas} != GRAPH_TOOLS:
                raise RuntimeError("Native graph tool catalog does not contain the required allowlist")
            self.schemas = schemas + [copy.deepcopy(READ_SOURCE)]
            self.host_calls += 1
            built = await self._native("graph", "build_or_update_graph", {"repo_path": self.cfg.repo_root})
            write_json(self.run_dir / "bootstrap.json", built)
            if built.get("status") != "PASS":
                raise RuntimeError("Graph bootstrap did not PASS")
            self.graph_version = built["data"]["graph_version"]
            return self
        except BaseException:
            await self.stack.__aexit__(*__import__("sys").exc_info())
            raise

    async def __aexit__(self, *args):
        return await self.stack.__aexit__(*args)

    async def _native(self, server, name, arguments):
        result = await asyncio.wait_for(self.sessions[server].call_tool(name, arguments), self.cfg.tool_timeout)
        return unpack(result)

    async def call(self, name, arguments):
        if name in GRAPH_TOOLS:
            args = dict(arguments)
            if name == "get_related_context":
                args.setdefault("budget_tokens", 1200)
            original = next(t for t in self.original_schemas["graph"] if t["name"] == name)["inputSchema"]
            values = {"graph_version": self.graph_version, "task_id": self.task_id,
                      "issue_text": self.issue, "failing_tests": []}
            for key, value in values.items():
                if key in original.get("properties", {}):
                    args[key] = value
            return await self._native("graph", name, args)
        if name == "read_source":
            result = await self._native("repository", "read_file", {"path": arguments["path"]})
            if result.get("status") != "PASS":
                return result
            data = result["data"]
            lines = data["content"].splitlines()
            if data["truncated"]:
                lines = lines[:-1]  # native byte cap may end in the middle of a source line
            start = arguments.get("start_line", 1)
            requested_end = arguments.get("end_line", start + 79)
            end = min(requested_end, start + 79, len(lines))
            if start > end:
                return {"status": "ERROR", "error": {"code": "INVALID_RANGE", "message": "No source lines in this range"}}
            return {"status": "PASS", "data": {"path": data["path"], "lines": [start, end],
                "snippet": "\n".join(lines[start - 1:end]), "file_truncated": data["truncated"],
                "requested_lines": [start, requested_end], "returned_lines": [start, end],
                "available_through_line": len(lines), "total_lines": None if data["truncated"] else len(lines),
                "range_truncated": end < min(requested_end, len(lines)),
                "has_more": end < len(lines) or data["truncated"],
                "next_start_line": end + 1 if end < len(lines) else None,
                "continuation_unavailable": bool(data["truncated"] and end == len(lines))}}
        raise ValueError("Tool is outside the retrieval allowlist")
