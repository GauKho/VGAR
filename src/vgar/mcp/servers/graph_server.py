from __future__ import annotations

import hashlib
import logging
import threading

import anyio
import os
from contextlib import nullcontext
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Any

from pydantic import Strict

from vgar.contracts.error import GraphError, GraphNotReadyError
from vgar.graph.factory import create_graph_service
from vgar.graph.retrieval import RetrievalConfig
from vgar.mcp.agent_output import agent_context, compact_json, verify_view
from vgar.mcp.audit import AuditLogger
from vgar.mcp.proposal import contracts as proposal_contracts
from vgar.mcp.proposal.context import current_context, request_scope
from vgar.mcp.proposal.locking import no_links
from vgar.mcp.proposal.ports import ProviderRegistry
from vgar.mcp.proposal.prompts import (
    PROMPT_NAME,
    PromptRenderer,
    serve_prompt,
)
from vgar.mcp.proposal.resources import ResourceReader
from vgar.mcp.proposal.tools import CoreTools, legacy_binding
from vgar.mcp.logging_setup import configure_server_logging, server_log_level
from vgar.mcp.schemas import PATH_OUTSIDE_ROOT, ROOT_NOT_LEASED, CodedToolError
from vgar.mcp.server_factory import create_resource_server
from vgar.mcp.tooling import PYTEST_OUTPUT_CAP, PYTEST_TIMEOUT_SECONDS, audit_resource, run_tool
from vgar.mcp.host_config import require_host_config
from vgar.observability.instrumentation import instrument_mcp_tool
from vgar.repair.patch_evidence import require_diff, resolve_diff, with_checked_diff

# Run as `python -m`, __name__ is "__main__"; keep the module name so the vgar log handler applies.
logger = logging.getLogger("vgar.mcp.servers.graph_server" if __name__ == "__main__" else __name__)

if __name__ == "__main__":  # started by a host: everything it works on comes from the host configuration
    from vgar.graph.layer_config import default_resolver_entries, default_tsg_entries
    os.environ.update(default_resolver_entries(os.environ))   # SCIP/LSP on when installed (spec 2026-11-24 §4.1)
    os.environ.update(default_tsg_entries(os.environ))   # TSG on when installed (spec 2026-12-01 §5.1)
    require_host_config("graph")


mcp = create_resource_server("vgar-graph", lambda uri: _read_resource(uri), log_level=server_log_level(),
                             prompt_reader=lambda name, arguments: _get_prompt(name, arguments))
try:
    graph_service = create_graph_service()
except Exception as error:
    configure_server_logging()  # the error must reach the host's log before the process exits
    logger.error("vgar-graph cannot start: %s", error, exc_info=True)
    raise
core_tools = CoreTools(ProviderRegistry())  # Trusted bootstrap may replace before serving; never a tool argument.
prompt_renderer = PromptRenderer()  # Host may configure lower limits/redaction before serving.
_audit_logger = AuditLogger(Path(os.getenv("VGAR_MCP_AUDIT_LOG", "logs/mcp_audit.jsonl")))


def _tool(tool: str, call, audit_fields: dict[str, Any], summarize, verdict=None) -> dict[str, Any]:
    # Module globals are looked up at call time so tests can swap the backend/logger.
    def guarded_call():
        ctx = legacy_binding()
        store = getattr(graph_service, "store", None)
        if ctx is not None and store is not None and store.requested_graph_version != ctx.snapshot_hash:
            raise ValueError("Bound legacy store must explicitly pin the snapshot; latest is not allowed")
        if ctx is not None and graph_service.get_repository_summary().graph_version != ctx.snapshot_hash:
            raise ValueError("Legacy backend snapshot does not match host binding")
        value = call()
        legacy_binding()
        return value
    kwargs = {
        "server": "graph", "tool": tool, "backend": graph_service.backend_name, "audit": _audit_logger,
        "call": guarded_call, "audit_fields": audit_fields, "summarize": summarize,
        "untrusted": True,  # S12: names, paths and snippets come from the repository
        "verdict": verdict,
    }
    try:
        ctx = current_context()
        if ctx is None and core_tools.context_factory is not None:
            ctx = core_tools._context(tool, MappingProxyType(dict(audit_fields)))
    except Exception as exc:  # noqa: BLE001 - preserve terminal envelope/audit on bootstrap failure
        def fail(error=exc): raise error
        kwargs["call"] = fail
        return run_tool(**kwargs)
    with request_scope(ctx) if ctx is not None else nullcontext():
        return run_tool(**kwargs)


def _resource(resource: str, **fields: Any):
    return audit_resource(
        server="graph",
        resource=resource,
        backend=graph_service.backend_name,
        audit=_audit_logger,
        fields=fields,
    )


def _read_resource(uri: str) -> str:
    # Resolve globals at call time for trusted bootstrap and isolated tests.
    return ResourceReader(core_tools, graph_service, _audit_logger).read(uri)


@mcp.tool()
@instrument_mcp_tool("search_symbols")
def search_symbols(query: str, limit: int = 20) -> dict[str, Any]:
    """Search repository symbols by name, qualified name or path. Returns the VGAR envelope; data = {query, limit, symbols}.

    Several names separated by spaces return the symbols matching any of them, the ones matching the most names first.

    Args:
        query: One name, or several names separated by spaces.
        limit: Maximum number of symbols, 1 to 100.
    """

    def call() -> dict[str, Any]:
        legacy_binding()
        result = graph_service.search_symbols(query=query, limit=limit)
        return {
            "query": result.query,
            "limit": limit,
            "symbols": [symbol.model_dump() for symbol in result.symbols],
        }

    return _tool(
        "search_symbols", call,
        {"query": query, "limit": limit},
        lambda data: {"result_count": len(data["symbols"])},
    )


@mcp.tool()
@instrument_mcp_tool("get_callers")
def get_callers(symbol_id: str, depth: int = 1) -> dict[str, Any]:
    """Return the functions that call a symbol, following up to ``depth`` caller hops.

    Args:
        symbol_id: Graph node id of the function, method, class or test.
        depth: Number of caller hops; 1 returns direct callers. Possible callers through
            unresolved calls (MAY_CALL) are listed separately in ``may_call`` when depth > 1.
    """

    if type(depth) is int and depth > 1:
        return _multihop(symbol_id, depth, "callers") if _has_provider("traversal") else _traverse(symbol_id, depth, "callers")
    def call() -> dict[str, Any]:
        legacy_binding()
        if type(depth) is not int or depth < 1:
            raise ValueError("Depth must be a positive integer")
        result = graph_service.get_callers(symbol_id)
        return {
            "symbol_id": symbol_id,
            "depth": depth,
            "callers": [symbol.model_dump() for symbol in result.symbols],
        }

    return _tool(
        "get_callers", call,
        {"symbol_id": symbol_id, "depth": depth},
        lambda data: {"result_count": len(data["callers"])},
    )


@mcp.tool()
@instrument_mcp_tool("get_callees")
def get_callees(symbol_id: str, depth: int = 1) -> dict[str, Any]:
    """Return the functions a symbol calls, following up to ``depth`` callee hops.

    Args:
        symbol_id: Graph node id of the function, method, class or test.
        depth: Number of callee hops; 1 returns direct callees. Possible callees through
            unresolved calls (MAY_CALL) are listed separately in ``may_call`` when depth > 1.
    """

    if type(depth) is int and depth > 1:
        return _multihop(symbol_id, depth, "callees") if _has_provider("traversal") else _traverse(symbol_id, depth, "callees")
    def call() -> dict[str, Any]:
        legacy_binding()
        if type(depth) is not int or depth < 1:
            raise ValueError("Depth must be a positive integer")
        result = graph_service.get_callees(symbol_id)
        return {
            "symbol_id": symbol_id,
            "depth": depth,
            "callees": [symbol.model_dump() for symbol in result.symbols],
        }

    return _tool(
        "get_callees", call,
        {"symbol_id": symbol_id, "depth": depth},
        lambda data: {"result_count": len(data["callees"])},
    )


@mcp.resource("vgar://repo/summary")
def repo_summary() -> str:
    return _read_resource("vgar://repo/summary")


@mcp.tool()
@instrument_mcp_tool("find_task_anchors")
def find_task_anchors(issue_text: str, graph_version: str, task_id: str,
                      failing_tests: list[str] | None = None) -> dict[str, Any]:
    """Ground an issue and reported failing tests on one explicit repository snapshot.

    Anchors come from names, paths and routes the text mentions; parts of compound names (``name_part``, e.g. "coupon"
    for coupon_rate); error messages in a labelled log line or quoted in prose (``error_message``,
    ``quoted_message``); and, only when nothing else matched, functions whose body shares the issue's words
    (``text_match``, low score: check them).

    Args:
        issue_text: The issue or bug description.
        graph_version: Graph version to ground on (the one build_or_update_graph returned).
        task_id: Identifier the task is bound to for get_related_context.
        failing_tests: Optional failing test selectors.
    """
    def call():
        legacy_binding(graph_version=graph_version, task_id=task_id)
        return graph_service.find_task_anchors(issue_text, failing_tests, graph_version=graph_version, task_id=task_id)
    return _tool("find_task_anchors", call,
        {"graph_version": graph_version, "task_id": task_id},
        lambda data: {"anchor_count": len(data["anchors"])})


# Deviates from [P] §9.2 line 972 (budget_tokens=12000): host output limits and the batch-5 measurements
# (spec 2026-11-24 §4.2). Agents may still ask for up to MAX_CONTEXT_BUDGET.
DEFAULT_CONTEXT_BUDGET = 4000
MAX_CONTEXT_BUDGET = 12000  # [P] §10.5 line 1134: resource limit per tool; value from §9.2


@mcp.tool()
@instrument_mcp_tool("get_related_context")
def get_related_context(anchor_ids: list[str], graph_version: str, task_id: str,
                        budget_tokens: Annotated[int, Strict()] = DEFAULT_CONTEXT_BUDGET, issue_text: str = "",
                        failing_tests: list[str] | None = None) -> dict[str, Any]:
    """Retrieve and pack graph context around anchors under a token budget; task inputs are request-local.

    The budget is the most code this one call returns, not a cost for the session: unused budget costs nothing,
    and a higher budget only adds code when there is more. Tokens are UTF-8 bytes / 4, not the model's own
    tokens. The response is also kept under 32 KiB: the lowest-ranked items are dropped first and
    ``diagnostics.response_limit`` says how many. Each item gives ``node_id``, ``path``, ``lines`` [start, end],
    ``score``, ``distance`` (graph hops), ``why`` (TASK_ANCHOR, or ``RELATION a -> b`` steps) and ``snippet``. ``diagnostics.budget`` in the result gives the requested and effective budget and whether the
    request was clamped to the server ceiling; ``diagnostics.traversal_limited`` says whether the candidate
    resource limit cut the k=2 neighbourhood. The full ranking diagnostics go to the audit log only.
    The context is the code the graph was built from, even after you edit files; ``diagnostics.worktree_changes``
    lists the Python files that differ from it (edited, added or deleted).

    Args:
        anchor_ids: Code node ids to start from: the ``anchors`` of find_task_anchors (not its trace_nodes) or
            symbol ids from search_symbols.
        graph_version: Graph version the anchors belong to.
        task_id: Task identifier used for the task overlay; a task bound by find_task_anchors is ranked against.
        budget_tokens: Optional token budget for the code; defaults to 4000 and is capped at 12000.
        issue_text: Issue text used for ranking when find_task_anchors has not bound task_id.
        failing_tests: Optional failing test selectors.
    """
    effective = min(budget_tokens, MAX_CONTEXT_BUDGET)  # min(True, n) stays a bool, rejected below as INVALID_LIMIT
    held: dict[str, Any] = {}

    def call():
        legacy_binding(graph_version=graph_version, task_id=task_id)
        limit = os.getenv("VGAR_RETRIEVAL_MAX_CANDIDATES", "").strip()   # host setting (§10.5 resource limit)
        settings: dict[str, Any] = {"max_candidates": int(limit)} if limit else {}
        # Host opt-in (spec 2026-11-15 §4): follow tree-sitter-graph reader edges (variables and their readers).
        if os.getenv("VGAR_RETRIEVAL_VARIABLE_REFERENCES", "").strip().lower() in {"1", "true", "yes", "on"}:
            settings["use_variable_references"] = True
        config = RetrievalConfig(**settings) if settings else None
        data = graph_service.get_related_context(anchor_ids, effective, graph_version=graph_version,
                                                 task_id=task_id, issue_text=issue_text, failing_tests=failing_tests,
                                                 config=config)
        held["diagnostics"] = data["diagnostics"]
        # §9.2 returns the packed context, not the whole candidate set (spec 2026-11-20 §5.2).
        data["diagnostics"] = {"traversal_limited": data["diagnostics"]["traversal_limited"],
                               "budget": {"requested": budget_tokens, "effective": effective,
                                          "ceiling": MAX_CONTEXT_BUDGET, "clamped": budget_tokens > MAX_CONTEXT_BUDGET}}
        for key in ("worktree_changes", "worktree_note"):   # spec 2026-11-23 §4.1
            if key in held["diagnostics"]:
                data["diagnostics"][key] = held["diagnostics"][key]
        if not anchor_ids and not data["context"]["items"]:
            data["diagnostics"]["hint"] = ("no anchor_ids and nothing in issue_text matched the graph: pass the anchors "
                                           "returned by find_task_anchors, or symbol ids from search_symbols")
        if data["context"]["truncated"]:
            data["diagnostics"]["budget_hint"] = (f"the token budget ({effective}) left out lower-ranked items; "
                                                  f"budget_tokens can go up to {MAX_CONTEXT_BUDGET}")
        return agent_context(data)
    return _tool("get_related_context", call,
        {"graph_version": graph_version, "task_id": task_id, "budget_tokens": budget_tokens,
         "effective_budget_tokens": effective},
        lambda data: {"item_count": len(data["context"]["items"]),
                      "total_token_count": data["context"]["total_token_count"],
                      "response_bytes": len(compact_json(data).encode("utf-8")),
                      **({"dropped_items": data["diagnostics"]["response_limit"]["dropped_items"]}
                         if "response_limit" in data["diagnostics"] else {}),
                      "diagnostics": _audit_diagnostics(held.get("diagnostics"))})


# An audit line is capped at 64 KiB (vgar.mcp.audit) and a candidate is ~1 KB: keep the head of the long lists.
AUDIT_LIST_ITEMS = 20


def _audit_diagnostics(diagnostics: dict[str, Any] | None) -> dict[str, Any] | None:
    """Ranking diagnostics for the audit line: the top candidates and omissions plus their full counts.

    Args:
        diagnostics: Full diagnostics returned by the graph service, or None when the call failed.
    """
    if not diagnostics:
        return diagnostics
    kept = dict(diagnostics)
    for key, count in (("candidates", "candidate_count"), ("omissions", "omission_count")):
        if isinstance(kept.get(key), list):
            kept[count] = len(kept[key])
            kept[key] = kept[key][:AUDIT_LIST_ITEMS]
    return kept


@mcp.resource("vgar://graph/node/{node_id}")
def graph_node(node_id: str) -> str:
    return _read_resource("vgar://graph/node/" + node_id)


@mcp.tool()
@instrument_mcp_tool("get_related_tests")
def get_related_tests(symbol_ids: list[str], graph_version: str, changed_paths: list[str] | None = None,
                      failing_tests: list[str] | None = None, selected_tests: list[str] | None = None,
                      max_hops: int = 2, limit: int = 50) -> dict[str, Any]:
    """Select static test candidates; keep failing tests, fall back to supplied tests when links are absent."""
    return _tool("get_related_tests", lambda: graph_service.get_related_tests(
        symbol_ids, graph_version=graph_version, changed_paths=changed_paths, failing_tests=failing_tests,
        selected_tests=selected_tests, max_hops=max_hops, limit=limit),
        {"graph_version": graph_version, "symbol_ids": symbol_ids, "max_hops": max_hops, "limit": limit},
        lambda data: {"test_count": len(data["tests"]), "selection_mode": data["selection_mode"]})


@mcp.tool()
@instrument_mcp_tool("analyze_patch_impact")
def analyze_patch_impact(graph_version: str, diff: str = "", max_hops: int = 2, max_nodes: int = 200) -> dict[str, Any]:
    """Report what a change does and what depends on it. Call it BEFORE build_or_update_graph.

    Walks callers, importers, subclasses and tests backwards, adds the affected Port and
    Component nodes, and reports Ports and public API removed by the patch in port_check.
    ``checked_diff`` in the result says which diff was analyzed and which changes it could not carry.

    Args:
        graph_version: Snapshot to analyze.
        diff: Optional unified diff. Leave it empty: the server diffs the working tree against the source the
            graph was built from. A diff given here is applied to that same source.
        max_hops: Traversal depth, 1 to 5.
        max_nodes: Maximum impacted nodes, 1 to 1000.
    """
    patch_sha256 = "sha256:" + hashlib.sha256(diff.encode("utf-8")).hexdigest()
    def call():
        legacy_binding(graph_version=graph_version)
        checked, record = resolve_diff(graph_service, graph_version, diff)
        if not checked and record["not_checked"]:
            raise ValueError(f"nothing this check can analyze: the working tree only has {'; '.join(record['not_checked'])}")
        if not checked:
            raise ValueError(f"no change between the working tree and graph {graph_version}; if you just rebuilt "
                             "the graph, the change is already in it and that build checked it: see "
                             "checks_before_update in its result")
        data = _analyzed(checked, graph_version, max_hops, max_nodes)
        return {**data, "checked_diff": record}
    return _tool("analyze_patch_impact", call,
        {"graph_version": graph_version, "patch_sha256": patch_sha256, "max_hops": max_hops, "max_nodes": max_nodes},
        lambda data: {"changed_count": len(data["changed"]), "impacted_count": len(data["impacted"]["items"]),
                      "impacted_status": data["impacted"]["status"], **_checked_audit(data)})


@mcp.resource("vgar://graph/subgraph/{node_id}")
def graph_subgraph(node_id: str) -> str:
    return _read_resource("vgar://graph/subgraph/" + node_id)


@mcp.resource("vgar://graph/subgraph/{node_id}?k=2")
def graph_subgraph_canonical(node_id: str) -> str:
    return _read_resource("vgar://graph/subgraph/" + node_id + "?k=2")


@mcp.resource("vgar://repo/schema")
def repo_schema() -> str:
    return _read_resource("vgar://repo/schema")


@mcp.resource("vgar://component/{component_id}")
def component_resource(component_id: str) -> str:
    return _read_resource("vgar://component/" + component_id)


@mcp.resource("vgar://task/{task_id}")
def task_resource(task_id: str) -> str:
    return _read_resource("vgar://task/" + task_id)


@mcp.resource("vgar://evidence/baseline")
def baseline_resource() -> str:
    return _read_resource("vgar://evidence/baseline")


@mcp.resource("vgar://audit/log")
def audit_log_resource() -> str:
    return _read_resource("vgar://audit/log")


def _diff_hash(diff: str) -> str:
    return "sha256:" + hashlib.sha256(diff.encode("utf-8")).hexdigest()


_verify_cache: dict[str, dict[str, Any]] = {}
_test_cache: dict[str, dict[str, Any]] = {}


def _cache_key(diff: str) -> tuple[str, str]:
    return graph_service.get_repository_summary().graph_version, _diff_hash(diff)


def _verified(diff: str) -> dict[str, Any]:
    """verify_patch result for ``diff`` on the served snapshot, kept per (snapshot, diff) unless ERROR."""
    from vgar.repair.patch_evidence import verify_patch
    version, key = _cache_key(diff)
    if (version, key) in _verify_cache:
        return _verify_cache[(version, key)]
    from vgar.graph.layer_config import layer_configs
    result = verify_patch(graph_service, diff, graph_version=version, layers=layer_configs(os.environ))
    if result["status"] != "ERROR":   # an unfinished check depends on the working tree: never replay it
        _verify_cache[(version, key)] = result
    return result


_impact_cache: dict[tuple[int, str, str, int, int], dict[str, Any]] = {}


def _analyzed(diff: str, graph_version: str, max_hops: int = 2, max_nodes: int = 200) -> dict[str, Any]:
    """analyze_patch_impact result for ``diff`` on ``graph_version``, kept per (snapshot, diff, limits) unless it fails."""
    key = (id(graph_service), graph_version, _diff_hash(diff), max_hops, max_nodes)   # one service = one repository
    if key not in _impact_cache:   # an exception is never cached: it propagates
        _impact_cache[key] = graph_service.analyze_patch_impact(diff, graph_version=graph_version, max_hops=max_hops,
                                                                max_nodes=max_nodes)
    return _impact_cache[key]


def _checks_before_update() -> dict[str, Any]:
    """Check the working tree's changes the graph does not have yet, before a build absorbs them (spec 2026-11-23 §4.2)."""
    try:
        version = graph_service.get_repository_summary().graph_version
    except GraphNotReadyError:
        return {"status": "NOT_RUN", "reason": "first build"}
    try:
        if graph_service.snapshot_sources(version) is None:
            return {"status": "NOT_RUN", "reason": "graph has no stored source"}
        try:
            checked, record = resolve_diff(graph_service, version, "")
        except ValueError as error:
            return {"status": "NOT_RUN", "reason": str(error)}
        if not checked:
            if record["not_checked"]:
                return {"status": "NOT_RUN", "reason": "only changes the checks cannot carry", "checked_diff": record}
            return {"status": "NO_CHANGES"}
        verify, impact = _verified(checked), _analyzed(checked, version)
        return {"status": "CHECKED", "verify": {"status": verify["status"], "reasons": verify["reasons"]},
                "impact": {"status": impact["impacted"]["status"], "changed_count": len(impact["changed"]),
                           "impacted_count": len(impact["impacted"]["items"]), "port_check": impact.get("port_check")},
                "checked_diff": record, "tests": "not run"}
    except Exception as error:   # a failed check must not block the build; it is reported instead
        logger.warning("checks before update failed: %s", error)
        return {"status": "NOT_RUN", "reason": f"{type(error).__name__}: {error}"}


def _tested(diff: str) -> dict[str, Any]:
    """run_patch_tests result for ``diff`` on the served snapshot, kept per (snapshot, diff) unless ERROR."""
    from vgar.repair.patch_evidence import run_patch_tests
    version, key = _cache_key(diff)
    if (version, key) in _test_cache:
        return _test_cache[(version, key)]
    result = run_patch_tests(graph_service, diff, graph_version=version,
                             timeout_seconds=PYTEST_TIMEOUT_SECONDS, output_cap=PYTEST_OUTPUT_CAP)
    if result["status"] != "ERROR":   # same rule as _verified
        _test_cache[(version, key)] = result
    return result


def _has_provider(capability: str) -> bool:
    """True when the host registered a provider for ``capability``; otherwise the guide-style path serves it."""
    return core_tools.registry.get(capability) is not None


def _traverse(symbol_id, depth, direction):
    def call() -> dict[str, Any]:
        legacy_binding()
        result = graph_service.traverse(symbol_id, direction, depth, max_nodes=core_tools.limits.max_nodes)
        return {"symbol_id": symbol_id, "depth": depth, direction: result["symbols"],
                "may_call": result["may_call"], "truncated": result["truncated"]}

    return _tool("get_" + direction, call, {"symbol_id": symbol_id, "depth": depth},
                 lambda data: {"result_count": len(data[direction]), "truncated": data["truncated"]})


def _multihop(symbol_id, depth, direction):
    return core_tools.respond("get_" + direction, lambda: proposal_contracts.TraversalRequest(
        symbol_id=symbol_id, direction=direction, depth=depth, max_nodes=core_tools.limits.max_nodes,
        max_examined_edges=core_tools.limits.max_examined_edges), server="graph", audit=_audit_logger,
        invoke=core_tools.traverse, serialize=lambda result: {
            "symbol_id": symbol_id, "depth": depth, direction: [s.model_dump(exclude={"hop"}) for s in result.symbols],
            "traversal": result.model_dump(mode="json")})


@mcp.tool()
@instrument_mcp_tool("build_or_update_graph")
async def build_or_update_graph(repo_path: str) -> dict[str, Any]:
    """Build the graph of the configured repository, or update it after edits. This tool WRITES the graph.

    Call it once before the other tools on a new repository, and again after changing code: later calls
    re-extract only the changed files (incremental update), and every read tool sees the new graph at once.
    Run the patch checks (analyze_patch_impact, verify_patch_graph_constraints, run_relevant_tests) before
    rebuilding: they apply a diff to the code the graph was built from.
    If the working tree has changes the graph does not have, the server first checks them (analyze_patch_impact and
    verify_patch_graph_constraints, no tests) and returns the results in checks_before_update; read them before
    continuing.
    Calls are resolved with SCIP when installed, with LSP only when SCIP fails, otherwise with the built-in static
    resolver; ``layers`` says which ran (``ready``, ``skipped``, ``failed`` with the reason, ``off``). The first build,
    a build after a new commit (HEAD) and every build with Joern are full builds (``mode`` ``cold``); otherwise the
    update is incremental, resolvers included. ``changed_files`` lists the files that changed.

    Args:
        repo_path: The repository root this server is configured for (VGAR_REPOSITORY_ROOT); any other path is refused.
    """
    if _trusted_build_host():  # host with a trusted build provider, job controller or bound context (TV1, L6-6)
        return await core_tools.respond_async("build_or_update_graph",
                                              lambda: proposal_contracts.BuildRequest(repo_path=repo_path),
                                              server="graph", audit=_audit_logger, invoke=core_tools.build)

    def call() -> dict[str, Any]:
        return _live().run()

    def checked() -> dict[str, Any]:
        _same_repository(repo_path)
        checks = _checks_before_update()
        data = call()
        data["checks_before_update"] = checks
        graph_service.forget_other_versions(data["graph_version"])
        return data

    # Building can take minutes on a large repository: run it off the event loop (build-server guide).
    return await anyio.to_thread.run_sync(lambda: _tool(
        "build_or_update_graph", checked, {"repo_path_sha256": _diff_hash(repo_path)},
        lambda data: {"mode": data["mode"], "graph_version": data["graph_version"],
                      "changed_files": len(data["changed_files"]),
                      "checks_status": data["checks_before_update"]["status"]}))


def _trusted_build_host() -> bool:
    """True when TV1's trusted path owns builds: a registered build provider, a graph job controller or a host context."""
    return (_has_provider("build") or core_tools.graph_jobs is not None
            or core_tools.context_factory is not None or current_context() is not None)


_live_builder = None
_live_lock = threading.Lock()


def _live():
    """The process-wide LiveGraphBuilder for the configured repository and database (created on first use)."""
    global _live_builder
    with _live_lock:
        if _live_builder is None:
            from vgar.graph.live_build import LiveGraphBuilder
            root, database = os.getenv("VGAR_REPOSITORY_ROOT", "").strip(), os.getenv("VGAR_GRAPH_DATABASE", "").strip()
            if not root or not database:
                raise CodedToolError(ROOT_NOT_LEASED, "VGAR_REPOSITORY_ROOT and VGAR_GRAPH_DATABASE must be configured")
            from vgar.graph.layer_config import layer_configs

            _live_builder = LiveGraphBuilder(Path(root), Path(database),
                                             timeout_seconds=float(os.getenv("VGAR_GRAPH_BUILD_TIMEOUT_SECONDS", "900")),
                                             layers=layer_configs(os.environ))
        return _live_builder


def _same_repository(repo_path: str) -> None:
    """Path jail (proposal §10.5): only the configured repository may be built; links are refused."""
    configured = os.getenv("VGAR_REPOSITORY_ROOT", "").strip()
    if not configured:
        raise CodedToolError(ROOT_NOT_LEASED, "VGAR_REPOSITORY_ROOT is not configured")
    try:
        requested = no_links(Path(repo_path)).resolve(strict=True)
        root = no_links(Path(configured)).resolve(strict=True)
    except (OSError, ValueError):
        raise CodedToolError(PATH_OUTSIDE_ROOT, "repo_path is not the configured repository") from None
    if os.path.normcase(str(requested)) != os.path.normcase(str(root)):
        raise CodedToolError(PATH_OUTSIDE_ROOT, "repo_path is not the configured repository")


@mcp.tool()
@instrument_mcp_tool("explain_dependency_path")
def explain_dependency_path(source_id: str, target_id: str) -> dict[str, Any]:
    """Explain how one symbol depends on another: the shortest typed edge path between them.

    The path follows edges forwards only (CALLS, MAY_CALL, IMPORTS, DEPENDS_ON, CONTAINS, HAS_METHOD,
    HAS_CALLSITE): caller -> callee, importer -> imported module. ``found: false`` can mean the ids are swapped.

    Args:
        source_id: Graph node id of the depending side (the caller or importer), where the path starts.
        target_id: Graph node id of the side it depends on (the callee or imported module), where the path ends.
    """
    if not _has_provider("path"):
        def call() -> dict[str, Any]:
            legacy_binding()
            return graph_service.explain_dependency_path(source_id, target_id, max_nodes=core_tools.limits.max_nodes)

        return _tool("explain_dependency_path", call, {"source_id": source_id, "target_id": target_id},
                     lambda data: {"found": data["found"], "edge_count": len(data["edges"])})
    return core_tools.respond("explain_dependency_path", lambda: proposal_contracts.PathRequest(
        source_id=source_id, target_id=target_id, max_hops=core_tools.limits.max_hops,
        max_nodes=core_tools.limits.max_nodes, max_examined_edges=core_tools.limits.max_examined_edges),
        server="graph", audit=_audit_logger, invoke=core_tools.path)


@mcp.tool()
@instrument_mcp_tool("verify_patch_graph_constraints")
async def verify_patch_graph_constraints(diff: str = "", details: bool = False) -> dict[str, Any]:
    """Check a change against the graph: schema, structure, public API, import cycles, lost Ports, Ruff and mypy.

    ``lint`` (Ruff) and ``typecheck`` (mypy, on the changed files and the files importing them) count only errors
    the change introduces. A new Ruff error makes the verdict FAIL; mypy is reported but does not change it.

    Call it BEFORE build_or_update_graph. The repository is never modified; the change is checked on a temporary
    copy of the source the graph was built from. ``checked_diff`` in the result says which diff was checked;
    each change it could not carry (new or deleted file, line endings only) adds a ``NOT_CHECKED`` reason.
    The outer ``status`` is the verdict: PASS, FAIL, NOT_RUN (not verified) or ERROR (the check did not finish;
    ``data`` is kept).

    Args:
        diff: Optional unified diff. Leave it empty: the server diffs the working tree against the graph's source.
        details: False (default) returns a summary: ``summary``, each check's status and reasons,
            ``unsupported_changes``, ``diagnostic_counts``; True adds every check's details and the checked diff.
    """
    if not _has_provider("verification"):
        def call() -> dict[str, Any]:
            legacy_binding()
            version = graph_service.get_repository_summary().graph_version
            checked, record = resolve_diff(graph_service, version, diff)
            if not checked:
                return verify_view(with_checked_diff({"status": "NOT_RUN", "checks": {}, "reasons": ["NO_CHANGES"],
                                                      "graph_version": version, "diff_sha256": _diff_hash("")}, record),
                                   details)
            return verify_view(with_checked_diff(_verified(checked), record), details)

        # Building the candidate graph is slow: run it off the event loop (build-server guide: stay responsive).
        return await anyio.to_thread.run_sync(lambda: _tool(
            "verify_patch_graph_constraints", call, {"diff_sha256": _diff_hash(diff)},
            lambda data: {"verdict": data["status"], "reason_count": len(data["reasons"]), **_checked_audit(data)},
            verdict=lambda data: data["status"]))
    return core_tools.respond("verify_patch_graph_constraints",
                              lambda: proposal_contracts.DiffRequest.from_diff(require_diff(diff, "verification")),
                              server="graph", audit=_audit_logger, invoke=core_tools.verify)


def _checked_audit(data: dict[str, Any]) -> dict[str, Any]:
    """Audit fields of the diff a check ran on: known only after the call when the server computed it."""
    checked = data.get("checked_diff") or {}
    return {"checked_sha256": checked.get("sha256"), "diff_source": checked.get("source")}


@mcp.tool()
@instrument_mcp_tool("rank_patch_candidates")
async def rank_patch_candidates(candidates: list[proposal_contracts.Candidate]) -> dict[str, Any]:
    """Rank candidate patches by their evidence: eligible patches first, then score(patch).

    A high score never lifts a patch whose required check failed. Patches not yet verified or
    tested are checked first (on temporary copies; the repository is never modified).

    Args:
        candidates: Candidate patches, each with ``candidate_id``, ``diff`` and ``diff_hash``.
    """
    if not _has_provider("ranking"):
        def call() -> dict[str, Any]:
            legacy_binding()
            from vgar.repair.patch_evidence import load_ranking_weights, rank_candidates
            items = [{"candidate_id": item.candidate_id, "diff": item.diff} for item in candidates]
            verify = {_diff_hash(item["diff"]): _verified(item["diff"]) for item in items}
            tests = {_diff_hash(item["diff"]): _tested(item["diff"]) for item in items}
            return rank_candidates(items, verify_results=verify, test_results=tests, weights=load_ranking_weights())

        # Ranking may verify and test each candidate: run it off the event loop.
        return await anyio.to_thread.run_sync(lambda: _tool(
            "rank_patch_candidates", call, {"candidate_count": len(candidates)},
            lambda data: {"ranked": len(data["ranking"]), "eligible": sum(row["eligible"] for row in data["ranking"])}))
    return core_tools.respond("rank_patch_candidates", lambda: proposal_contracts.RankRequest(candidates=tuple(candidates)),
                              server="graph", audit=_audit_logger, invoke=core_tools.rank)


@mcp.prompt()
def repair_with_graph_context(issue_text: str, failing_tests: str, context_budget: str) -> list[dict[str, Any]]:
    """Seven-step repair workflow. failing_tests is a JSON string array; context_budget is positive decimal text."""
    return _get_prompt(PROMPT_NAME, {"issue_text": issue_text, "failing_tests": failing_tests, "context_budget": context_budget})


def _get_prompt(name, arguments):
    return serve_prompt(prompt_renderer, name, arguments, _audit_logger)


def main() -> None:
    if core_tools.registry.test_only:
        raise ValueError("Synthetic registry is forbidden in production entrypoint")
    configure_server_logging()
    if logger.isEnabledFor(logging.INFO):
        from importlib.metadata import version
        try:
            graph_version = graph_service.get_repository_summary().graph_version
        except GraphError:  # no graph yet: the agent builds it with build_or_update_graph
            graph_version = "not built"
        logger.info("server=vgar-graph mcp=%s backend=%s database=%s graph_version=%s repository_root=%s scip=%s lsp=%s",
                    version("mcp"), os.getenv("VGAR_GRAPH_BACKEND", "sqlite"), os.getenv("VGAR_GRAPH_DATABASE"),
                    graph_version, os.getenv("VGAR_REPOSITORY_ROOT"), os.getenv("VGAR_SCIP_ENTRY") or "off",
                    os.getenv("VGAR_LSP_ENTRY") or "off")
    try:
        mcp.run(transport="stdio")
    finally:
        if core_tools.graph_jobs is not None:
            core_tools.graph_jobs.close()


if __name__ == "__main__":
    main()
