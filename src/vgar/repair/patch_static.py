"""Ruff and mypy on a patch, on the host: count only the diagnostics the patch introduces.

Spec: docs/superpowers/specs/2026-12-03-jarvis-incremental-and-patch-static-design.md §6. Both tools always get
VGAR's pinned config file, so the target repository's config and plugins are never read.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Literal

from vgar.repair.evidence import digest
from vgar.repair.static_diagnostics import (DiagnosticReport, build_line_map, compare_diagnostics, parse_tool_report,
                                            scope_digest)

logger = logging.getLogger(__name__)

_CONFIGS = Path(__file__).resolve().parents[3] / "configs"
RUFF_CONFIG = _CONFIGS / "mcp_server" / "static" / "ruff.toml"
MYPY_CONFIG = _CONFIGS / "m2" / "static" / "mypy.ini"
RUFF_TIMEOUT = 30
MYPY_TIMEOUT = 120
MYPY_SCOPE_LIMIT = 50
INTRODUCED_LIMIT = 20
_VERSION_TIMEOUT = 30


def _report(tool: str, scope: list[str], config: Path, status: str, reason: str | None = None,
            version: str = "") -> DiagnosticReport:
    return DiagnosticReport(execution_status=status, tool=tool, tool_version=version, config_hash=digest(config.read_bytes()),
                            scope=tuple(sorted(scope)), scope_hash=scope_digest(scope),
                            interpreter_ref=f"{sys.executable}|{sys.version}", reason=reason)


def run_tool(tool: Literal["ruff", "mypy"], root: Path, scope: list[str], *, mypy_path: list[str] = ()) -> DiagnosticReport:
    """Run one tool over ``scope`` inside ``root``; a missing tool or a timeout is ``UNAVAILABLE``, never an exception.

    Args:
        tool: ``"ruff"`` or ``"mypy"``.
        root: Folder the tool runs in; ``scope`` paths are relative to it.
        scope: Repository-relative ``.py`` paths to report on.
        mypy_path: Folders (relative to ``root``) put on ``MYPYPATH`` so packages under ``src/`` resolve.
    """
    config = RUFF_CONFIG if tool == "ruff" else MYPY_CONFIG
    try:
        probe = subprocess.run([sys.executable, "-m", tool, "--version"], capture_output=True, text=True,
                               timeout=_VERSION_TIMEOUT, cwd=root)
    except (OSError, subprocess.TimeoutExpired):
        probe = None
    match = re.match(rf"^{tool} (\S+)", probe.stdout.strip()) if probe is not None and probe.returncode == 0 else None
    if match is None:
        return _report(tool, scope, config, "UNAVAILABLE", "TOOL_UNAVAILABLE")
    version = match[1]
    with tempfile.TemporaryDirectory(prefix="vgar-mypy-cache-") as cache:
        if tool == "ruff":
            argv = [sys.executable, "-m", "ruff", "check", "--config", str(config), "--no-cache", "--no-fix",
                    "--output-format", "json", *scope]
            env, timeout = None, RUFF_TIMEOUT
        else:
            argv = [sys.executable, "-m", "mypy", "--config-file", str(config), "--no-incremental", "--cache-dir", cache,
                    "--output", "json", "--no-error-summary", *scope]
            env = {**os.environ, "MYPYPATH": os.pathsep.join(str(root / folder) for folder in mypy_path)}
            timeout = MYPY_TIMEOUT
        try:
            done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=timeout, cwd=root, env=env)
        except subprocess.TimeoutExpired:
            logger.info("%s timed out after %s s", tool, timeout)
            return _report(tool, scope, config, "UNAVAILABLE", "TOOL_TIMEOUT", version)
        except OSError as error:
            logger.info("%s did not start: %s", tool, error)
            return _report(tool, scope, config, "UNAVAILABLE", "TOOL_UNAVAILABLE", version)
    has_output = bool(done.stdout.strip()) and done.stdout.strip() != "[]"
    command = {"cwd": str(root), "stdout": done.stdout, "stderr": done.stderr, "exit_code": done.returncode,
               "complete": True, "timed_out": False, "output_truncated": False,
               "status": "FAIL" if done.returncode == 1 and has_output else "PASS" if done.returncode == 0 else "ERROR",
               "diagnostic_context": {"scope": sorted(scope), "scope_hash": scope_digest(scope),
                                      "config_hash": digest(config.read_bytes()),
                                      "interpreter_ref": f"{sys.executable}|{sys.version}"}}
    return parse_tool_report(tool, command, version)


def check(before: DiagnosticReport, after: DiagnosticReport, before_sources: dict[str, str],
          after_sources: dict[str, str], *, scope_truncated: bool | None = None) -> dict[str, Any]:
    """``{"status", "reasons", "details"}`` for one tool: PASS, FAIL (new error/warning), NOT_RUN or ERROR.

    Args:
        before: Report on the code before the patch.
        after: Report on the same scope after the patch.
        before_sources: Text of each scope file before the patch (``""`` for a new file).
        after_sources: Text of each scope file after the patch.
        scope_truncated: For mypy, whether the scope was cut at ``MYPY_SCOPE_LIMIT``.
    """
    line_map = build_line_map(before_sources, after_sources)
    for path, text in after_sources.items():   # unchanged files: every line is itself, repeated lines included
        if before_sources.get(path) == text:
            line_map[path] = {line: line for line in range(1, text.count("\n") + 2)}
    delta = compare_diagnostics(before, after, line_map)
    status = {"PASS": "PASS", "FAIL": "FAIL", "UNAVAILABLE": "NOT_RUN"}.get(delta.status, "ERROR")
    details: dict[str, Any] = {
        "tool_version": after.tool_version, "scope": list(after.scope),
        "introduced": [{"path": d.path, "line": d.line, "code": d.code, "message": d.message}
                       for d in delta.introduced[:INTRODUCED_LIMIT]],
        "introduced_count": len(delta.introduced), "resolved_count": len(delta.resolved),
        "persisting_count": len(delta.persisting)}
    if scope_truncated is not None:
        details["scope_truncated"] = scope_truncated
    reasons: list[str] = []
    if status != "PASS":
        details["reason"] = delta.reason or after.reason or before.reason or ("NEW_DIAGNOSTICS" if status == "FAIL" else None)
        # The agent's default (summary) view shows only each check's status and reasons.
        reasons = ([f"{d['code']} {d['path']}:{d['line']} {d['message']}" for d in details["introduced"]]
                   if status == "FAIL" else [details["reason"]])
    return {"status": status, "reasons": reasons, "details": details}


def mypy_scope(document: dict, changed_paths: list[str]) -> tuple[list[str], bool]:
    """Changed ``.py`` files plus the files importing them (one hop over ``Import -IMPORTS-> Module``), at most 50.

    Args:
        document: Baseline graph document.
        changed_paths: Repository-relative ``.py`` paths the patch changes or adds.
    """
    nodes = {node["id"]: node for node in document["nodes"]}
    changed = set(changed_paths)
    modules = {node["id"] for node in nodes.values() if node["type"] == "Module" and node.get("path") in changed}
    importers = {nodes[edge["source_id"]]["path"] for edge in document["edges"]
                 if edge["type"] == "IMPORTS" and edge["target_id"] in modules and nodes[edge["source_id"]].get("path")}
    scope = sorted(changed | {path for path in importers if path.endswith(".py")})
    return scope[:MYPY_SCOPE_LIMIT], len(scope) > MYPY_SCOPE_LIMIT
