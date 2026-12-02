"""Incremental updates with SCIP on (spec 2026-12-02): whole-repo SCIP, reused when nothing it reads changed.

Every update must equal a full build (spec §6.1). The fake SCIP returns one empty document per source file and a
``semantic_sha256`` that changes with the sources, so ``graph_version`` follows the source as with the real tool.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil

import pytest
from resolver_fixture import CHAIN, needs_resolvers
from test_incremental_tsg import BASE, TSG_CHANGES, _write

from vgar.graph import builder as builder_module
from vgar.graph import incremental
from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.incremental import IncrementalGraphBuilder
from vgar.graph.layer_config import LSP_RUNTIME, SCIP_RUNTIME, layer_configs
from vgar.graph.lsp_resolver import LspConfig
from vgar.graph.scip_profile import auxiliary_fingerprint
from vgar.graph.scip_resolver import ScipConfig, source_fingerprint

REPO_KEY, REVISION = "demo/incremental-scip", "fixture-revision"
RUN_KEYS = ("duration_ms", "log_directory", "bundle")


def fake_scip(monkeypatch, tmp_path, *, status="ready", profile="managed_local", extra_documents=(), backslash=False):
    """Patch ``prepare_scip``; ``state["status"]`` can be flipped between builds, ``state["calls"]`` counts runs."""
    state = {"calls": [], "status": status}

    def prepare(root, files, config, trace):
        state["calls"].append(str(root))
        if state["status"] != "ready":
            return None, {"requested": "scip", "active": "static", "status": "fallback", "reason": "fake failure",
                          "error_type": "RuntimeError", "profile": {"mode": profile}}
        fingerprint = source_fingerprint(root, files)
        documents = [{"path": path.replace("/", "\\") if backslash else path, "encoding": 2, "occurrences": []}
                     for path in [*sorted(fingerprint), *extra_documents]]
        digest = hashlib.sha256(json.dumps(sorted(fingerprint.items())).encode()).hexdigest()
        index = {"root_uri": root.as_uri(), "tool": "fake-scip", "tool_version": "0", "documents": documents,
                 "source_fingerprint": fingerprint, "auxiliary_inputs": auxiliary_fingerprint(root)}
        report = {"requested": "scip", "active": "scip", "status": "ready", "reason": "", "semantic_sha256": digest,
                  "index_sha256": digest, "environment_sha256": "env-1", "runtime_inputs": {},
                  "profile": {"mode": profile}, "tool": "fake-scip", "tool_version": "0", "log_directory": "run",
                  "bundle": "run/manifest.json", "duration_ms": 1.0}
        return index, report

    monkeypatch.setattr(builder_module, "prepare_scip", prepare)
    monkeypatch.setattr(incremental, "scip_environment_sha256", lambda config: "env-1", raising=False)
    return ScipConfig(command=("fake-scip",), output_directory=tmp_path / "scip-runs"), state


def _comparable(document: dict) -> str:
    """Spec §6.1: everything except the run-specific fields."""
    document = json.loads(json.dumps(document))
    document["statistics"].pop("build_time_ms", None)
    resolver = document["statistics"].get("resolver", {})
    for part in (resolver, resolver.get("lsp") or {}):
        for key in RUN_KEYS:
            part.pop(key, None)
    return json.dumps(document, sort_keys=True)


def _full(root, **layers) -> dict:
    return PythonGraphBuilder(repo_key=REPO_KEY, repository_revision=REVISION, **layers).build(root)


def _started(tmp_path, monkeypatch, **options):
    config, state = fake_scip(monkeypatch, tmp_path, **options)
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, scip=config)
    builder.build(root)
    return root, builder, config, state


@pytest.mark.parametrize("change", ["edit_body", "add_file", "delete_file", "rename_global_read_across_files",
                                    "syntax_error"])
def test_scip_incremental_equals_full_build(tmp_path, monkeypatch, change):
    root, builder, config, state = _started(tmp_path, monkeypatch)
    _write(root, TSG_CHANGES[change])
    calls = len(state["calls"])
    document, summary = builder.update(root)
    assert summary.scip_mode == "full" and len(state["calls"]) == calls + 1
    assert _comparable(document) == _comparable(_full(root, scip=config))


def test_no_edit_reuses_the_index(tmp_path, monkeypatch):
    root, builder, config, state = _started(tmp_path, monkeypatch)
    calls = len(state["calls"])
    document, summary = builder.update(root)
    assert summary.scip_mode == "reused" and len(state["calls"]) == calls
    assert _comparable(document) == _comparable(_full(root, scip=config))


@pytest.mark.parametrize("change", ["add_config", "add_stub", "delete_stub"])
def test_auxiliary_change_runs_scip(tmp_path, monkeypatch, change):
    if change == "delete_stub":
        _write(tmp_path / "repo", {"src/pkg/x.pyi": "def f() -> int: ...\n"})
    root, builder, config, _ = _started(tmp_path, monkeypatch)
    _write(root, {"add_config": {"pyrightconfig.json": "{}\n"}, "add_stub": {"src/pkg/x.pyi": "X: int\n"},
                  "delete_stub": {"src/pkg/x.pyi": None}}[change])
    document, summary = builder.update(root)
    assert summary.scip_mode == "full"
    assert _comparable(document) == _comparable(_full(root, scip=config))


def test_environment_change_runs_scip(tmp_path, monkeypatch):
    root, builder, _, _ = _started(tmp_path, monkeypatch)
    monkeypatch.setattr(incremental, "scip_environment_sha256", lambda config: "env-2")
    assert builder.update(root)[1].scip_mode == "full"


def test_runtime_change_runs_scip(tmp_path, monkeypatch):
    root, builder, _, _ = _started(tmp_path, monkeypatch)
    monkeypatch.setattr(incremental, "runtime_fingerprint", lambda command: {"node": "other"})
    assert builder.update(root)[1].scip_mode == "full"


@pytest.mark.parametrize("case", ["existing_json", "outside_snapshot", "bundle", "pyproject_pyright"])
def test_reuse_refused(tmp_path, monkeypatch, case):
    """``[tool.pyright]`` paths (venvPath, extraPaths, stubPath) may point at folders the key does not hash."""
    options = {"existing_json": {"profile": "existing_json"},
               "outside_snapshot": {"extra_documents": ("build/gen.py",)}, "bundle": {},
               "pyproject_pyright": {}}[case]
    _write(tmp_path / "repo", {"build/gen.py": "X = 1\n"})
    if case == "pyproject_pyright":
        _write(tmp_path / "repo", {"pyproject.toml": '[tool.pyright]\nvenvPath = "."\nvenv = ".venv"\n'})
    config, _ = fake_scip(monkeypatch, tmp_path, **options)
    if case == "bundle":
        config = dataclasses.replace(config, bundle="unused.json")
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, scip=config)
    builder.build(root)
    assert builder.update(root)[1].scip_mode == "full"


def test_backslash_document_paths_still_reuse(tmp_path, monkeypatch):
    """scip-python 0.6.6 on Windows writes native separators; they are inside the snapshot all the same."""
    root, builder, _, _ = _started(tmp_path, monkeypatch, backslash=True)
    assert builder.update(root)[1].scip_mode == "reused"


def test_scip_failure_is_remembered_until_its_key_changes(tmp_path, monkeypatch):
    """Spec 2026-12-02 LSP §4.4 (rule 2): an unchanged key does not retry a failed SCIP."""
    root, builder, config, state = _started(tmp_path, monkeypatch, status="fallback")
    assert len(state["calls"]) == 1
    document, summary = builder.update(root)
    assert summary.scip_mode == "failed_reused" and len(state["calls"]) == 1
    assert _comparable(document) == _comparable(_full(root, scip=config))
    _write(root, TSG_CHANGES["edit_body"])
    calls = len(state["calls"])
    assert builder.update(root)[1].scip_mode == "failed" and len(state["calls"]) == calls + 1


def test_remembered_failure_retries_after_an_edit(tmp_path, monkeypatch):
    root, builder, config, state = _started(tmp_path, monkeypatch, status="fallback")
    state["status"] = "ready"
    document, summary = builder.update(root)
    assert summary.scip_mode == "failed_reused"
    _write(root, TSG_CHANGES["edit_body"])
    document, summary = builder.update(root)
    assert summary.scip_mode == "full" and _comparable(document) == _comparable(_full(root, scip=config))
    document, summary = builder.update(root)
    assert summary.scip_mode == "reused" and _comparable(document) == _comparable(_full(root, scip=config))


def test_failure_not_remembered_when_refused(tmp_path, monkeypatch):
    root, builder, _, state = _started(tmp_path, monkeypatch, status="fallback", profile="existing_json")
    calls = len(state["calls"])
    assert builder.update(root)[1].scip_mode == "failed" and len(state["calls"]) == calls + 1


def test_scip_recovers_after_a_failure(tmp_path, monkeypatch):
    root, builder, config, state = _started(tmp_path, monkeypatch, status="fallback")
    state["status"] = "ready"
    _write(root, TSG_CHANGES["edit_body"])
    document, summary = builder.update(root)
    assert summary.scip_mode == "full" and _comparable(document) == _comparable(_full(root, scip=config))
    document, summary = builder.update(root)
    assert summary.scip_mode == "reused" and _comparable(document) == _comparable(_full(root, scip=config))


def test_cached_report_is_not_changed_by_a_build(tmp_path, monkeypatch):
    root, builder, config, _ = _started(tmp_path, monkeypatch)
    cached_report = builder._scip[2]
    assert "definition_mapping" not in cached_report and "scip_call_count" not in cached_report
    document, summary = builder.update(root)
    assert summary.scip_mode == "reused" and _comparable(document) == _comparable(_full(root, scip=config))


def test_lsp_rules(tmp_path, monkeypatch):
    """Spec 2026-12-02 LSP §4.5: LSP is accepted alone or with SCIP (tests/test_incremental_lsp.py)."""
    config, _ = fake_scip(monkeypatch, tmp_path)
    IncrementalGraphBuilder(REPO_KEY, REVISION, lsp=LspConfig())
    IncrementalGraphBuilder(REPO_KEY, REVISION, scip=config, lsp=LspConfig())
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, scip=config, lsp=LspConfig(fallback_only=True))
    assert builder.build(root)["statistics"]["resolver"]["status"] == "ready"


def test_scip_off_mode(tmp_path):
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION)
    builder.build(root)
    assert builder.update(root)[1].scip_mode == "off"


REAL_STEPS = [
    ("body_edit", {"shop/repo.py": "class Repo:\n    def check(self):\n        return 2\n"}),
    ("rename_used_elsewhere", {"shop/repo.py": "class Repo:\n    def verify(self):\n        return 2\n",
                               "shop/service.py": CHAIN["shop/service.py"].replace("r.check()", "r.verify()")}),
    ("add_file", {"shop/extra.py": "from shop.repo import Repo\n\n\ndef go():\n    return Repo().verify()\n"}),
    ("delete_file", {"shop/extra.py": None}),
    ("no_edit", {}),
]


def _real_sequence(tmp_path, **env):
    layers = layer_configs({"VGAR_SCIP_ENTRY": str(SCIP_RUNTIME), "VGAR_LSP_ENTRY": str(LSP_RUNTIME),
                            "VGAR_NODE": shutil.which("node"), "VGAR_GRAPH_DATABASE": str(tmp_path / "g.db"), **env})
    root = tmp_path / "repo"
    _write(root, CHAIN)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, scip=layers.scip, lsp=layers.lsp)
    builder.build(root)
    for name, files in REAL_STEPS:
        _write(root, files)
        document, summary = builder.update(root)
        full = _full(root, scip=layers.scip, lsp=layers.lsp)
        assert _comparable(document) == _comparable(full), name
        yield name, document, summary


@needs_resolvers
def test_real_scip_incremental_equals_full(tmp_path):
    modes = [summary.scip_mode for _, _, summary in _real_sequence(tmp_path)]
    assert modes == ["full", "full", "full", "full", "reused"]


@needs_resolvers
def test_real_lsp_fallback_incremental_equals_full(tmp_path):
    modes = []
    for name, document, summary in _real_sequence(tmp_path, VGAR_SCIP_TIMEOUT="0.01"):
        modes.append((summary.scip_mode, summary.lsp_mode))
        assert document["statistics"]["resolver"]["lsp"]["status"] in {"ready", "partial"}, name
    assert [m[0] for m in modes] == ["failed"] * 4 + ["failed_reused"]
    assert modes[-1][1] == "reused"
