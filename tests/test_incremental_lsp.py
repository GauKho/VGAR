"""LSP takes SCIP's path (spec 2026-12-02 LSP): incremental, answers reused while the LSP inputs are unchanged."""
from __future__ import annotations

import hashlib
import shutil
import sys

import pytest
from test_incremental_scip import REPO_KEY, REVISION, _comparable, _full, fake_scip
from test_incremental_tsg import BASE, TSG_CHANGES, _write

from vgar.graph import builder as builder_module
from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.incremental import IncrementalGraphBuilder
from vgar.graph.lsp_resolver import LspConfig


def fake_lsp(monkeypatch, *, status="ready") -> dict:
    """Patch ``resolve_lsp_calls``; ``state["calls"]`` counts runs, ``state["status"]`` can be flipped."""
    state = {"calls": 0, "status": status}

    def resolve(root, nodes, calls, config, trace):
        state["calls"] += 1
        ids = sorted(call.node_id for call in calls)
        report = {"requested": "lsp", "active": "static", "status": state["status"], "reason": "",
                  "semantic_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest(),
                  "eligible_call_count": len(calls), "request_count": len(calls), "log_directory": "run",
                  "duration_ms": 1.0}
        if state["status"] == "fallback":
            report.update(reason="fake failure", error_type="RuntimeError")
        return {node_id: ("no_definition", []) for node_id in ids}, report

    monkeypatch.setattr(builder_module, "resolve_lsp_calls", resolve)
    return state


def _lsp(tmp_path, **options) -> LspConfig:
    # A file argument, as the real command (node + langserver.index.js) has: its hash is part of the key.
    server = tmp_path / "fake-langserver.js"
    server.write_text("// fake\n", encoding="utf-8")
    return LspConfig(command=("node", str(server), "--stdio"), output_directory=tmp_path / "lsp-runs", **options)


def _started(tmp_path, monkeypatch, *, status="ready", **options):
    state = fake_lsp(monkeypatch, status=status)
    config = _lsp(tmp_path, **options)
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, lsp=config)
    builder.build(root)
    return root, builder, config, state


@pytest.mark.parametrize("change", ["edit_body", "add_file", "delete_file", "rename_global_read_across_files",
                                    "syntax_error"])
def test_lsp_alone_incremental_equals_full(tmp_path, monkeypatch, change):
    root, builder, config, _ = _started(tmp_path, monkeypatch)
    _write(root, TSG_CHANGES[change])
    document, summary = builder.update(root)
    assert summary.lsp_mode == "full"
    assert _comparable(document) == _comparable(_full(root, lsp=config))


def test_lsp_no_edit_is_reused(tmp_path, monkeypatch):
    root, builder, config, state = _started(tmp_path, monkeypatch)
    calls = state["calls"]
    document, summary = builder.update(root)
    assert summary.lsp_mode == "reused" and state["calls"] == calls
    assert _comparable(document) == _comparable(_full(root, lsp=config))


def test_lsp_stub_change_runs_lsp(tmp_path, monkeypatch):
    root, builder, _, _ = _started(tmp_path, monkeypatch)
    _write(root, {"src/pkg/x.pyi": "X: int\n"})
    assert builder.update(root)[1].lsp_mode == "full"


def test_changed_eligible_calls_run_lsp(tmp_path, monkeypatch):
    _write(tmp_path / "repo", {"src/pkg/dyn.py": "def go(x, y):\n    x.run()\n    return y.stop()\n"})
    root, builder, _, state = _started(tmp_path, monkeypatch)
    assert builder._lsp[2]["eligible_call_count"] == 2   # BASE alone has no LSP-eligible call
    original = PythonGraphBuilder._lsp_eligible_calls
    monkeypatch.setattr(PythonGraphBuilder, "_lsp_eligible_calls", lambda self: original(self)[:-1])
    assert builder.update(root)[1].lsp_mode == "full"


def test_other_interpreter_is_never_reused(tmp_path, monkeypatch):
    other = tmp_path / "python-copy.exe"
    shutil.copy(sys.executable, other)
    root, builder, _, _ = _started(tmp_path, monkeypatch, python_executable=other)
    assert builder.update(root)[1].lsp_mode == "full"


def test_lsp_fallback_report_is_not_kept(tmp_path, monkeypatch):
    root, builder, _, state = _started(tmp_path, monkeypatch, status="fallback")
    calls = state["calls"]
    assert builder.update(root)[1].lsp_mode == "failed" and state["calls"] == calls + 1
    assert builder._lsp is None


def test_cached_lsp_report_is_not_changed_by_a_build(tmp_path, monkeypatch):
    root, builder, config, _ = _started(tmp_path, monkeypatch)
    keys = set(builder._lsp[2])
    document, summary = builder.update(root)
    assert summary.lsp_mode == "reused" and set(builder._lsp[2]) == keys
    assert _comparable(document) == _comparable(_full(root, lsp=config))


def test_lsp_skipped_when_scip_ready(tmp_path, monkeypatch):
    scip, _ = fake_scip(monkeypatch, tmp_path)
    state = fake_lsp(monkeypatch)
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, scip=scip, lsp=_lsp(tmp_path, fallback_only=True))
    builder.build(root)
    assert builder.update(root)[1].lsp_mode == "skipped" and state["calls"] == 0


def test_lsp_cache_survives_a_skipped_update(tmp_path, monkeypatch):
    scip, scip_state = fake_scip(monkeypatch, tmp_path, status="fallback")
    fake_lsp(monkeypatch)
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, scip=scip, lsp=_lsp(tmp_path, fallback_only=True))
    builder.build(root)
    stored = builder._lsp
    assert stored is not None
    scip_state["status"] = "ready"
    _write(root, TSG_CHANGES["edit_body"])
    summary = builder.update(root)[1]
    assert summary.scip_mode == "full" and summary.lsp_mode == "skipped" and builder._lsp is stored


def test_lsp_off_mode(tmp_path):
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION)
    builder.build(root)
    assert builder.update(root)[1].lsp_mode == "off"


def test_command_without_files_is_never_reused(tmp_path, monkeypatch):
    """A server found on PATH can be upgraded without any hashed file changing."""
    fake_lsp(monkeypatch)
    root = tmp_path / "repo"
    _write(root, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, lsp=LspConfig(command=("pyright-langserver", "--stdio"),
                                                                        output_directory=tmp_path / "lsp-runs"))
    builder.build(root)
    assert builder.update(root)[1].lsp_mode == "full"
