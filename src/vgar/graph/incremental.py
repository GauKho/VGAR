"""M1-W11-1 incremental graph update: re-extract only changed files, re-link the whole repository.

Each update's document equals ``PythonGraphBuilder.build`` on the same source (G3). Extraction results are cached
per file; every link phase runs over the whole repository exactly as in a full build, so name-index effects across
files (a name losing uniqueness, re-exports, aliases) need no dependency tracking. Complexity: parsing is O(changed
files), linking is O(repository). Optional tree-sitter-graph; the cache lives in memory.
With SCIP on (LSP only as its fallback), SCIP indexes the whole repository: its last ready index is reused while the
sources, stubs/config, installed-package inventory and runtime it read are unchanged, otherwise it runs again.
Per-file SCIP (``--target-only``) is not used: its answers depend on the run's scope (spec 2026-12-02).
Design: docs/superpowers/specs/2026-11-01-m1-w11-incremental-design.md, 2026-12-02-scip-incremental-design.md
"""
from __future__ import annotations

import copy
import hashlib
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vgar.contracts.schema import validate_graph_document
from vgar.graph import jarvis_runner
from vgar.graph.builder import RESOLVER_PROFILE, PythonGraphBuilder
from vgar.graph.jarvis_runner import JarvisConfig, JarvisResult
from vgar.graph.scip_profile import auxiliary_fingerprint, runtime_fingerprint
from vgar.graph.scip_resolver import ScipConfig, scip_environment_sha256
from vgar.graph.tsg_extractor import TsgConfig, TsgError, TsgFileFacts, TsgTransientError
from vgar.graph.variable_refs import VariableAccess

_INDEXES = ("symbols_by_qualified_name", "scope_tables", "scope_parents", "unmodified_parameters", "typed_parameters")


@dataclass(frozen=True)
class UpdateSummary:
    changed_files: tuple[str, ...]
    added_files: tuple[str, ...]
    deleted_files: tuple[str, ...]
    cache_hits: int
    total_files: int
    extract_seconds: float
    validate_seconds: float
    total_seconds: float
    affected_node_count: int = 0
    tsg_runs: tuple[str, ...] = ()   # files the tree-sitter-graph CLI ran on in this update
    scip_mode: str = "off"   # off | reused | full | failed | failed_reused
    scip_seconds: float = 0.0
    lsp_mode: str = "off"   # off | skipped | reused | full | failed
    lsp_seconds: float = 0.0
    jarvis_mode: str = "off"   # off | reused | full | failed | failed_reused
    jarvis_seconds: float = 0.0


@dataclass
class _FileRecord:
    """Everything one ``_extract_file`` call contributed, taken before any link phase ran."""

    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    calls: list[Any]
    classes: list[Any]
    index_writes: list[tuple[str, str, Any]]
    module: tuple[str, Any] | None
    overload_delta: int
    duplicate_delta: int
    failed_files: list[dict[str, str]] = field(default_factory=list)


def _copy(item: dict[str, Any]) -> dict[str, Any]:
    # Link phases mutate top-level ``properties`` keys (aliases, import status); keep cached items pristine.
    return {**item, "properties": dict(item["properties"])}


def _scip_key(fingerprint: dict, auxiliary: dict, environment: str, runtime: dict) -> tuple:
    return (tuple(sorted(fingerprint.items())), tuple(sorted(auxiliary.items())), environment,
            tuple(sorted(runtime.items())))


def _profile_mode(report: dict[str, Any]) -> str | None:
    profile = report.get("profile")
    return profile.get("mode") if isinstance(profile, dict) else None


def _scip_refused(config: ScipConfig, root: Path, report: dict[str, Any]) -> bool:
    """Runs whose outcome is never reused or remembered (spec 2026-12-02 §5.2, LSP §4.4).

    A root ``pyproject.toml`` with ``[tool.pyright]`` is refused like ``existing_json``: its paths (venvPath,
    extraPaths, stubPath) may point at folders the key does not hash.
    """
    if config.bundle or config.target_only or _profile_mode(report) in {"existing_json", "native"}:
        return True
    pyproject = root / "pyproject.toml"
    return pyproject.is_file() and "pyright" in tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {})


def _reusable(config: ScipConfig, root: Path, index: dict[str, Any], report: dict[str, Any]) -> bool:
    """Spec 2026-12-02 §5.2: only a managed local whole-repo index whose documents are all snapshot sources."""
    if _scip_refused(config, root, report) or _profile_mode(report) != "managed_local":
        return False
    sources = index["source_fingerprint"]
    return all(document["path"].replace("\\", "/") in sources for document in index["documents"])


def _lsp_key(root: Path, digests: dict[str, str], eligible: list[Any], config: Any) -> tuple:
    """Spec 2026-12-02 LSP §4.2: everything an LSP run reads."""
    interpreter = Path(config.python_executable or sys.executable).resolve()
    calls = tuple((c.node_id, c.path, c.line, c.column) for c in sorted(eligible, key=lambda c: c.node_id))
    limits = (config.request_timeout, config.initialize_timeout, config.total_timeout, config.max_requests,
              config.max_document_bytes, tuple(config.import_roots))
    return (tuple(sorted(digests.items())), tuple(sorted(auxiliary_fingerprint(root).items())), calls, root.as_uri(),
            str(interpreter), scip_environment_sha256(ScipConfig()), tuple(sorted(runtime_fingerprint(config.command).items())),
            tuple(config.command), limits)


def affected_node_count(previous: dict[str, Any] | None, current: dict[str, Any]) -> int:
    """U1 "nodes affected": added/removed nodes plus endpoints of edges present in only one document.

    Edges are compared by (type, source_id, target_id). Reporting only; never drives the update.
    """
    if previous is None:
        return len(current["nodes"])
    before, after = ({node["id"] for node in doc["nodes"]} for doc in (previous, current))
    # MAY_CALL candidates are name guesses across the repo; counting them would inflate the U1 metric.
    edges_before, edges_after = ({(e["type"], e["source_id"], e["target_id"]) for e in doc["edges"] if e["type"] != "MAY_CALL"}
                                 for doc in (previous, current))
    affected = before ^ after
    for _, source, target in edges_before ^ edges_after:
        affected.update((source, target))
    return len(affected)


class _CachingGraphBuilder(PythonGraphBuilder):
    """A single-use full builder whose extraction and alias parsing read from / fill a shared cache."""

    def __init__(self, files: dict[tuple[str, str, str], _FileRecord], aliases: dict[tuple[str, str], list[tuple[str, str, dict]]],
                 digests: dict[str, str], *, tsg_facts: dict[tuple[str, str, str, str], TsgFileFacts | str] | None = None,
                 accesses: dict[tuple[str, str], list[VariableAccess]] | None = None,
                 scip_cached: tuple[tuple, dict, dict] | None = None,
                 lsp_cached: tuple[tuple, dict, dict] | None = None,
                 scip_failed: tuple[tuple, dict] | None = None,
                 jarvis_cached: tuple[tuple, JarvisResult] | None = None,
                 jarvis_failed: tuple[tuple, JarvisResult] | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._jarvis_cached, self._jarvis_failed = jarvis_cached, jarvis_failed
        self.jarvis_result, self.jarvis_failed_result = jarvis_cached, jarvis_failed
        self.jarvis_mode = "off"
        self.jarvis_seconds = 0.0
        self._scip_failed = scip_failed
        self.scip_failed_result = scip_failed
        self._lsp_cached = lsp_cached
        self.lsp_mode = "off" if self.lsp_config is None else "skipped"
        self.lsp_seconds = 0.0
        self.lsp_result = lsp_cached   # kept unless the hook runs (SCIP ready: LSP skipped)
        self._scip_cached = scip_cached
        self.scip_mode = "off"
        self.scip_seconds = 0.0
        self.scip_result: tuple[tuple, dict, dict] | None = None
        self._files, self._aliases, self._digests = files, aliases, digests
        self._tsg_facts = {} if tsg_facts is None else tsg_facts
        self._accesses = {} if accesses is None else accesses
        self._rules_sha256: str | None = None
        self.tsg_runs: list[str] = []
        self._capture: list[tuple[str, str, Any]] | None = None
        self.trusted_ids: set[str] = set()
        self.cache_hits = 0
        self.extract_seconds = 0.0
        self.validate_seconds = 0.0

    def _run_jarvis(self, root: Path, python_files: list[Path]) -> JarvisResult:
        """Reuse the last JARVIS result while the files it reads are unchanged (spec 2026-12-03 §5.2)."""
        started = time.perf_counter()
        config = self.jarvis_config
        inputs = sorted(path.relative_to(root).as_posix() for path in self._jarvis_files(root, python_files))
        key = (tuple((path, self._digests[path]) for path in inputs), tuple(self.source_roots), config.image,
               jarvis_runner.JARVIS_COMMIT)
        for cached, mode in ((self._jarvis_cached, "reused"), (self._jarvis_failed, "failed_reused")):
            if cached is not None and cached[0] == key:
                result = copy.deepcopy(cached[1])
                self._set_jarvis_report(result)
                self.jarvis_mode, self.jarvis_seconds = mode, time.perf_counter() - started
                return result
        result = super()._run_jarvis(root, python_files)
        self.jarvis_seconds = time.perf_counter() - started
        if result.status == "ready":
            self.jarvis_mode, self.jarvis_result = "full", (key, copy.deepcopy(result))
        else:
            self.jarvis_mode = "failed"
            # A timeout or failure repeats on the same input; a missing Docker or image may be fixed meanwhile.
            self.jarvis_failed_result = (key, copy.deepcopy(result)) if result.status in {"failed", "timeout"} else None
        return result

    def _prepare_scip(self, root: Path, python_files: list[Path]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        started = time.perf_counter()
        config = self.scip_config
        current = _scip_key(self._digests, auxiliary_fingerprint(root), scip_environment_sha256(config),
                            runtime_fingerprint(config.command))
        if self._scip_cached is not None and self._scip_cached[0] == current:
            self.scip_mode, self.scip_result = "reused", self._scip_cached
            self.scip_seconds = time.perf_counter() - started
            # The build adds counts to its report; the cached one stays as SCIP produced it.
            return self._scip_cached[1], {**copy.deepcopy(self._scip_cached[2]), "duration_ms": self.scip_seconds * 1000}
        if self._scip_failed is not None and self._scip_failed[0] == current:
            # Rule (2) of spec 2026-12-02 LSP §4.4: the same inputs would fail the same way; retry once they change.
            self.scip_mode = "failed_reused"
            self.scip_seconds = time.perf_counter() - started
            return None, copy.deepcopy(self._scip_failed[1])
        index, report = super()._prepare_scip(root, python_files)
        self.scip_seconds = time.perf_counter() - started
        if index is not None and report.get("status") == "ready":
            self.scip_mode = "full"
            if _reusable(config, root, index, report):
                key = _scip_key(index["source_fingerprint"], index["auxiliary_inputs"], report["environment_sha256"],
                                report["runtime_inputs"])
                self.scip_result = (key, index, copy.deepcopy(report))
            self.scip_failed_result = None
        else:
            self.scip_mode = "failed"
            self.scip_failed_result = None if _scip_refused(config, root, report) else (current, copy.deepcopy(report))
        return index, report

    def _resolve_lsp(self, root: Path, eligible: list[Any]) -> tuple[dict[str, tuple[str, list[str]]], dict[str, Any]]:
        started = time.perf_counter()
        config = self.lsp_config
        key = _lsp_key(root, self._digests, eligible, config)
        if self._lsp_cached is not None and self._lsp_cached[0] == key:
            self.lsp_mode = "reused"
            self.lsp_seconds = time.perf_counter() - started
            return copy.deepcopy(self._lsp_cached[1]), copy.deepcopy(self._lsp_cached[2])
        results, report = super()._resolve_lsp(root, eligible)
        self.lsp_seconds = time.perf_counter() - started
        kept = report.get("status") in {"ready", "partial", "not_needed"}
        self.lsp_mode = "full" if kept else "failed"
        same_interpreter = Path(config.python_executable or sys.executable).resolve() == Path(sys.executable).resolve()
        # A command with no file arguments (a server on PATH) can be upgraded without the key changing.
        hashed_server = bool(runtime_fingerprint(config.command))
        self.lsp_result = ((key, copy.deepcopy(results), copy.deepcopy(report))
                           if kept and same_interpreter and hashed_server else None)
        return results, report

    def _set_index(self, index: dict, key: str, value: Any) -> None:
        if self._capture is not None:
            name = next(name for name in _INDEXES if getattr(self, name) is index)
            self._capture.append((name, key, value))
        super()._set_index(index, key, value)

    def _extract_file(self, root: Path, file_path: Path, repository_id: str) -> None:
        started = time.perf_counter()
        relative = file_path.relative_to(root).as_posix()
        key = (relative, self._digests[relative], RESOLVER_PROFILE)
        record = self._files.get(key)
        if record is None:
            record = self._extract_and_record(root, file_path, repository_id, relative)
            self._files[key] = record
        else:
            self.cache_hits += 1
            self._replay(record)
        self.extract_seconds += time.perf_counter() - started

    def _extract_and_record(self, root: Path, file_path: Path, repository_id: str, relative: str) -> _FileRecord:
        sizes = (len(self.nodes), len(self.edges), len(self.calls), len(self.classes), len(self.skipped_failed_files))
        counters = (self.skipped_overload_count, self.renamed_duplicate_count)
        module_name = self._module_name(relative)
        module_before = self.modules.get(module_name)
        self._capture = []
        try:
            super()._extract_file(root, file_path, repository_id)
        finally:
            writes, self._capture = self._capture, None
        module_after = self.modules.get(module_name)
        return _FileRecord(
            nodes=[_copy(node) for node in self.nodes[sizes[0]:]],
            edges=list(self.edges[sizes[1]:]),  # link phases never mutate extraction edges
            calls=self.calls[sizes[2]:], classes=self.classes[sizes[3]:], index_writes=writes,
            module=(module_name, module_after) if module_after is not module_before else None,
            overload_delta=self.skipped_overload_count - counters[0],
            duplicate_delta=self.renamed_duplicate_count - counters[1],
            failed_files=[dict(entry) for entry in self.skipped_failed_files[sizes[4]:]])

    def _replay(self, record: _FileRecord) -> None:
        # The only cross-file read during extraction: the Repository->File edge ordinal is len(self.modules)
        # at the moment the file is reached (builder.py, rule repository.file.v1). Recompute it here.
        file_ordinal = len(self.modules)
        version = self.graph_version
        for node in record.nodes:
            copied = _copy(node)
            copied["graph_version"] = version
            self.nodes.append(copied)
            self.trusted_ids.add(copied["id"])
        for edge in record.edges:
            copied = {**edge, "graph_version": version}
            if edge["provenance"]["rule_id"] == "repository.file.v1":
                copied["properties"] = {**edge["properties"], "ordinal": file_ordinal}
            self.edges.append(copied)
            self.trusted_ids.add(copied["id"])
        for node in self.nodes[len(self.nodes) - len(record.nodes):]:
            self.nodes_by_id[node["id"]] = node
        self.calls.extend(record.calls)
        self.classes.extend(record.classes)
        for name, key, value in record.index_writes:
            getattr(self, name)[key] = value
        if record.module is not None:
            self.modules[record.module[0]] = record.module[1]
        self.skipped_overload_count += record.overload_delta
        self.renamed_duplicate_count += record.duplicate_delta
        self.skipped_failed_files.extend(dict(entry) for entry in record.failed_files)

    def _alias_candidates(self, root: Path, path: str, symbols: list[dict[str, Any]]) -> list[tuple[str, str, dict]]:
        key = (path, self._digests[path])
        if key not in self._aliases:
            self._aliases[key] = super()._alias_candidates(root, path, symbols)
        return self._aliases[key]

    def _run_tsg_file(self, root: Path, relative_path: str) -> TsgFileFacts:
        # Key: file content, rules and CLI version, so a new python.tsg or binary re-runs every file (spec §2).
        # The merge only reads facts, so cached ones are shared across updates without copying.
        assert self.tsg_config is not None and self.tsg_report is not None
        if self._rules_sha256 is None:
            self._rules_sha256 = self._hash_bytes(self.tsg_config.rules.read_bytes())
        key = (relative_path, self._digests[relative_path], self._rules_sha256, str(self.tsg_report["version"]))
        if key not in self._tsg_facts:
            self.tsg_runs.append(relative_path)
            try:
                self._tsg_facts[key] = super()._run_tsg_file(root, relative_path)
            except TsgTransientError:
                raise   # a timeout or OS error says nothing about the file: run it again next update
            except TsgError as error:
                self._tsg_facts[key] = str(error)   # a failed file is not retried until its bytes change
        cached = self._tsg_facts[key]
        if isinstance(cached, str):
            raise TsgError(cached)
        return cached

    def _variable_accesses(self, root: Path, path: str) -> list[VariableAccess]:
        key = (path, self._digests[path])
        if key not in self._accesses:
            self._accesses[key] = super()._variable_accesses(root, path)
        return self._accesses[key]

    def _validate(self, document: dict[str, Any]) -> None:
        started = time.perf_counter()
        validate_graph_document(document, trusted_ids=frozenset(self.trusted_ids))
        self.validate_seconds = time.perf_counter() - started


class IncrementalGraphBuilder:
    """Keeps per-file extraction results across updates of one repository snapshot lineage."""

    def __init__(self, repo_key: str, repository_revision: str, *, source_roots: tuple[str, ...] = ("src",),
                 scip: Any = None, lsp: Any = None, tsg: TsgConfig | None = None,
                 jarvis: JarvisConfig | None = None) -> None:
        self._options = {"repo_key": repo_key, "repository_revision": repository_revision, "source_roots": source_roots,
                         "tsg": tsg, "scip": scip, "lsp": lsp, "jarvis": jarvis}
        self._jarvis: tuple[tuple, JarvisResult] | None = None   # (key, result) of the last ready JARVIS run
        self._jarvis_failed: tuple[tuple, JarvisResult] | None = None   # (key, result) of the last remembered failure
        self._scip: tuple[tuple, dict, dict] | None = None   # (reuse key, index, report) of the last ready SCIP run
        self._lsp: tuple[tuple, dict, dict] | None = None   # (reuse key, results, report) of the last kept LSP run
        self._scip_failed: tuple[tuple, dict] | None = None   # (key, report) of the last remembered SCIP failure
        self._files: dict[tuple[str, str, str], _FileRecord] = {}
        self._aliases: dict[tuple[str, str], list[tuple[str, str, dict]]] = {}
        self._tsg_facts: dict[tuple[str, str, str, str], TsgFileFacts | str] = {}
        self._accesses: dict[tuple[str, str], list[VariableAccess]] = {}
        self._digests: dict[str, str] = {}
        self._document: dict[str, Any] | None = None

    def build(self, root: str | Path) -> dict[str, Any]:
        """First build (or rebuild from an empty cache)."""
        self._files.clear()
        self._aliases.clear()
        self._tsg_facts.clear()
        self._accesses.clear()
        self._digests, self._document, self._scip, self._lsp, self._scip_failed = {}, None, None, None, None
        self._jarvis, self._jarvis_failed = None, None
        return self.update(root)[0]

    def update(self, root: str | Path) -> tuple[dict[str, Any], UpdateSummary]:
        started = time.perf_counter()
        root = Path(root).resolve()
        builder = _CachingGraphBuilder(self._files, self._aliases, {}, tsg_facts=self._tsg_facts,
                                       accesses=self._accesses, scip_cached=self._scip, lsp_cached=self._lsp,
                                       scip_failed=self._scip_failed, jarvis_cached=self._jarvis,
                                       jarvis_failed=self._jarvis_failed, **self._options)
        paths = [path.relative_to(root).as_posix() for path in builder._discover_python_files(root)]
        digests = {path: hashlib.sha256((root / path).read_bytes()).hexdigest() for path in paths}
        builder._digests = digests
        previous = self._digests
        changed = tuple(sorted(path for path in digests if path in previous and previous[path] != digests[path]))
        added = tuple(sorted(set(digests) - set(previous)))
        deleted = tuple(sorted(set(previous) - set(digests)))
        live = {(path, digest, RESOLVER_PROFILE) for path, digest in digests.items()}
        for key in [key for key in self._files if key not in live]:
            del self._files[key]
        for key in [key for key in self._aliases if (key[0], key[1], RESOLVER_PROFILE) not in live]:
            del self._aliases[key]
        for cache in (self._tsg_facts, self._accesses):
            for key in [key for key in cache if digests.get(key[0]) != key[1]]:
                del cache[key]
        document = builder.build(root)
        total = time.perf_counter() - started
        summary = UpdateSummary(changed_files=changed, added_files=added, deleted_files=deleted,
                                cache_hits=builder.cache_hits, total_files=len(paths),
                                extract_seconds=builder.extract_seconds, validate_seconds=builder.validate_seconds,
                                total_seconds=total,
                                affected_node_count=affected_node_count(self._document, document),
                                tsg_runs=tuple(sorted(builder.tsg_runs)), scip_mode=builder.scip_mode,
                                scip_seconds=builder.scip_seconds, lsp_mode=builder.lsp_mode,
                                lsp_seconds=builder.lsp_seconds, jarvis_mode=builder.jarvis_mode,
                                jarvis_seconds=builder.jarvis_seconds)
        self._jarvis, self._jarvis_failed = builder.jarvis_result, builder.jarvis_failed_result
        self._lsp = builder.lsp_result
        self._scip_failed = builder.scip_failed_result
        if builder.scip_mode != "off":
            self._scip = builder.scip_result
        self._digests, self._document = digests, document
        return document, summary
