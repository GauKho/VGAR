"""Incremental updates with tree-sitter-graph on (spec 2026-12-01 §5.2): every update equals a full build.

The fake CLI turns module-level ``NAME = ...`` assignments into GlobalVariable facts, so edits change the
REFERENCES the builder derives from them; a file containing ``# tsg-fail`` fails in the CLI.
"""
from __future__ import annotations

import ast
import copy
import json
import os
from pathlib import Path

import pytest

from vgar.graph import tsg_extractor
from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.incremental import IncrementalGraphBuilder
from vgar.graph.tsg_extractor import DEFAULT_RULES, TsgConfig, TsgError, TsgFileFacts, TsgTransientError

REPO_KEY, REVISION = "demo/incremental-tsg", "fixture-revision"

BASE = {
    "src/pkg/__init__.py": "",
    "src/pkg/cfg.py": "LIMIT = 1\nNAME = 'x'\n\ndef read():\n    return LIMIT\n",
    "src/pkg/use.py": "from pkg.cfg import LIMIT\n\ndef check(n):\n    return n < LIMIT\n",
    "src/pkg/other.py": "def h():\n    return 0\n",
}

TSG_CHANGES = {
    "edit_body": {"src/pkg/cfg.py": "LIMIT = 1\nNAME = 'x'\n\ndef read():\n    return LIMIT + 1\n"},
    "add_global": {"src/pkg/cfg.py": BASE["src/pkg/cfg.py"] + "EXTRA = 2\n"},
    "add_file": {"src/pkg/new.py": "from pkg.cfg import LIMIT\n\ndef reader():\n    return LIMIT\n"},
    "delete_file": {"src/pkg/other.py": None},
    "rename_global_read_across_files": {
        "src/pkg/cfg.py": "MAX_ITEMS = 1\nNAME = 'x'\n\ndef read():\n    return MAX_ITEMS\n",
        "src/pkg/use.py": "from pkg.cfg import MAX_ITEMS\n\ndef check(n):\n    return n < MAX_ITEMS\n"},
    "relative_import": {"src/pkg/use.py": "from .cfg import LIMIT\n\ndef check(n):\n    return n < LIMIT\n"},
    "syntax_error": {"src/pkg/cfg.py": "LIMIT = (\n"},
    "tsg_failure": {"src/pkg/other.py": "# tsg-fail\ndef h():\n    return 0\n"},
}


def fake_tsg(monkeypatch, *, version="tree-sitter-graph 0.12.0", rules=None):
    runs: list[str] = []

    def run_file(config, root, path):
        runs.append(path)
        source = (root / path).read_text(encoding="utf-8")
        if "# tsg-fail" in source:
            raise TsgError(f"{path}: fake failure")
        facts = TsgFileFacts()
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return facts
        for statement in (s for s in tree.body if isinstance(s, ast.Assign)):
            for target in statement.targets:
                if isinstance(target, ast.Name):
                    facts.nodes[len(facts.nodes)] = {"type": "GlobalVariable", "name": target.id,
                                                     "line": target.lineno, "col": target.col_offset,
                                                     "end_line": target.end_lineno, "end_col": target.end_col_offset}
        return facts

    monkeypatch.setattr(tsg_extractor, "check_available", lambda config: (None, version))
    monkeypatch.setattr(tsg_extractor, "run_file", run_file)
    return TsgConfig(executable=Path("tsg"), tree_sitter_dir=Path("."), rules=rules or DEFAULT_RULES), runs


def _write(root: Path, files: dict[str, str | None]) -> None:
    for relative, text in files.items():
        path = root / relative
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")


def _full(root: Path, tsg: TsgConfig | None) -> dict:
    return PythonGraphBuilder(repo_key=REPO_KEY, repository_revision=REVISION, tsg=tsg).build(root)


def _normalized(document: dict) -> str:
    document = json.loads(json.dumps(document))
    document["statistics"].pop("build_time_ms", None)
    return json.dumps(document, sort_keys=True)


@pytest.mark.parametrize("change", sorted(TSG_CHANGES))
def test_incremental_with_tsg_equals_full_build(tmp_path, monkeypatch, change):
    config, _ = fake_tsg(monkeypatch)
    _write(tmp_path, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, tsg=config)
    builder.build(tmp_path)

    _write(tmp_path, TSG_CHANGES[change])
    document, _ = builder.update(tmp_path)

    assert _normalized(document) == _normalized(_full(tmp_path, config))
    assert document["statistics"]["tsg"]["status"] in {"ready", "partial"}


def test_fake_tsg_facts_reach_the_graph(tmp_path, monkeypatch):
    # Guards the fixture: without TSG facts the equality tests above would compare two plain graphs.
    config, _ = fake_tsg(monkeypatch)
    _write(tmp_path, BASE)
    document = IncrementalGraphBuilder(REPO_KEY, REVISION, tsg=config).build(tmp_path)
    nodes = {n["id"]: n for n in document["nodes"]}
    references = {(nodes[e["source_id"]]["qualified_name"], nodes[e["target_id"]]["qualified_name"])
                  for e in document["edges"] if e["type"] == "REFERENCES"
                  and nodes[e["target_id"]]["type"] == "GlobalVariable"}
    assert {("pkg.cfg.read", "pkg.cfg.LIMIT"), ("pkg.use.check", "pkg.cfg.LIMIT")} <= references


def test_noop_update_equals_full_build(tmp_path, monkeypatch):
    config, _ = fake_tsg(monkeypatch)
    _write(tmp_path, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, tsg=config)
    first = builder.build(tmp_path)
    second, _ = builder.update(tmp_path)
    assert _normalized(second) == _normalized(first) == _normalized(_full(tmp_path, config))


def test_tsg_fallback_equals_full_build(tmp_path, monkeypatch):
    config, _ = fake_tsg(monkeypatch)
    monkeypatch.setattr(tsg_extractor, "check_available",
                        lambda config: ("tree-sitter-graph executable not found: tsg", None))
    _write(tmp_path, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, tsg=config)
    builder.build(tmp_path)
    _write(tmp_path, TSG_CHANGES["add_global"])
    document, _ = builder.update(tmp_path)
    assert document["statistics"]["tsg"]["status"] == "fallback"
    assert _normalized(document) == _normalized(_full(tmp_path, config))


# --- per-file caches (spec 2026-12-01 §5.2) -----------------------------------------------------------
PY_FILES = tuple(sorted(BASE))


def _started(tmp_path, monkeypatch, **kwargs):
    config, runs = fake_tsg(monkeypatch, **kwargs)
    _write(tmp_path, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, tsg=config)
    _, first = builder.update(tmp_path)
    return builder, config, runs, first


def test_only_changed_and_added_files_run_tsg(tmp_path, monkeypatch):
    builder, config, runs, first = _started(tmp_path, monkeypatch)
    assert first.tsg_runs == PY_FILES
    _write(tmp_path, {"src/pkg/cfg.py": BASE["src/pkg/cfg.py"] + "EXTRA = 2\n", "src/pkg/new.py": "X = 1\n"})
    runs.clear()
    document, second = builder.update(tmp_path)
    assert second.tsg_runs == ("src/pkg/cfg.py", "src/pkg/new.py") and sorted(runs) == list(second.tsg_runs)
    assert _normalized(document) == _normalized(_full(tmp_path, config))


def test_noop_update_runs_tsg_on_nothing(tmp_path, monkeypatch):
    builder, _, runs, _ = _started(tmp_path, monkeypatch)
    runs.clear()
    _, summary = builder.update(tmp_path)
    assert summary.tsg_runs == () and runs == []


def test_deleted_file_facts_leave_the_graph(tmp_path, monkeypatch):
    builder, config, _, _ = _started(tmp_path, monkeypatch)
    _write(tmp_path, {"src/pkg/cfg.py": None})
    document, _ = builder.update(tmp_path)
    assert not any(n["path"] == "src/pkg/cfg.py" for n in document["nodes"])
    assert _normalized(document) == _normalized(_full(tmp_path, config))


def test_rules_change_reruns_every_file(tmp_path, monkeypatch):
    rules = tmp_path / "rules.tsg"
    rules.write_text("; v1\n", encoding="utf-8")
    builder, config, _, _ = _started(tmp_path / "repo", monkeypatch, rules=rules)
    rules.write_text("; v2\n", encoding="utf-8")
    document, summary = builder.update(tmp_path / "repo")
    assert summary.tsg_runs == PY_FILES
    assert _normalized(document) == _normalized(_full(tmp_path / "repo", config))


def test_new_tsg_version_reruns_every_file(tmp_path, monkeypatch):
    builder, _, _, _ = _started(tmp_path, monkeypatch)
    config, _ = fake_tsg(monkeypatch, version="tree-sitter-graph 0.13.0")
    document, summary = builder.update(tmp_path)
    assert summary.tsg_runs == PY_FILES
    assert document["statistics"]["tsg"]["version"] == "tree-sitter-graph 0.13.0"
    assert _normalized(document) == _normalized(_full(tmp_path, config))


def test_failed_file_is_not_retried_until_it_changes(tmp_path, monkeypatch):
    builder, config, runs, _ = _started(tmp_path, monkeypatch)
    _write(tmp_path, TSG_CHANGES["tsg_failure"])
    builder.update(tmp_path)
    runs.clear()
    document, summary = builder.update(tmp_path)
    assert "src/pkg/other.py" not in runs and summary.tsg_runs == ()
    assert [f["path"] for f in document["statistics"]["tsg"]["failed_files"]] == ["src/pkg/other.py"]
    assert _normalized(document) == _normalized(_full(tmp_path, config))


def test_failed_file_is_retried_after_it_changes(tmp_path, monkeypatch):
    builder, config, _, _ = _started(tmp_path, monkeypatch)
    _write(tmp_path, TSG_CHANGES["tsg_failure"])
    builder.update(tmp_path)
    _write(tmp_path, {"src/pkg/other.py": BASE["src/pkg/other.py"]})
    document, summary = builder.update(tmp_path)
    assert summary.tsg_runs == ("src/pkg/other.py",)
    assert document["statistics"]["tsg"]["failed_files"] == []
    assert document["statistics"]["tsg"]["status"] == "ready"
    assert _normalized(document) == _normalized(_full(tmp_path, config))


def test_three_updates_keep_cached_tsg_facts_pristine(tmp_path, monkeypatch):
    builder, config, _, _ = _started(tmp_path, monkeypatch)
    snapshot = copy.deepcopy(builder._tsg_facts)
    for step, text in enumerate(("def h():\n    return 1\n", "def h():\n    return 2\n"), start=2):
        _write(tmp_path, {"src/pkg/other.py": text})
        document, _ = builder.update(tmp_path)
        assert _normalized(document) == _normalized(_full(tmp_path, config)), step
    kept = {key: value for key, value in builder._tsg_facts.items() if key[0] != "src/pkg/other.py"}
    assert kept and kept == {key: value for key, value in snapshot.items() if key[0] != "src/pkg/other.py"}


def test_variable_accesses_run_only_for_changed_files(tmp_path, monkeypatch):
    from vgar.graph import builder as builder_module
    builder, _, _, _ = _started(tmp_path, monkeypatch)
    seen: list[str] = []
    original = builder_module.variable_accesses
    monkeypatch.setattr(builder_module, "variable_accesses",
                        lambda source, filename="<module>": seen.append(filename) or original(source, filename))
    _write(tmp_path, {"src/pkg/use.py": BASE["src/pkg/use.py"] + "\nY = 1\n"})
    builder.update(tmp_path)
    assert seen == ["src/pkg/use.py"]


needs_cli = pytest.mark.skipif(
    not (os.getenv("VGAR_TSG_EXECUTABLE") and os.getenv("VGAR_TSG_TREE_SITTER_DIR")),
    reason="needs a tree-sitter-graph CLI and a tree-sitter-python v0.23.6 grammar")


@needs_cli
def test_real_cli_incremental_equals_full(tmp_path):
    config = TsgConfig.from_env()
    assert config is not None
    _write(tmp_path, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, tsg=config)
    builder.build(tmp_path)
    for change in ("add_global", "rename_global_read_across_files", "syntax_error"):
        _write(tmp_path, TSG_CHANGES[change])
        document, summary = builder.update(tmp_path)
        assert document["statistics"]["tsg"]["status"] == "ready", change
        assert summary.tsg_runs == tuple(sorted(TSG_CHANGES[change])), change
        assert _normalized(document) == _normalized(_full(tmp_path, config)), change


def test_transient_tsg_failure_is_retried_on_the_next_update(tmp_path, monkeypatch):
    # Final review: a timeout / OSError is not a property of the file; caching it would diverge from a full build.
    config, _ = fake_tsg(monkeypatch)
    fake = tsg_extractor.run_file
    failed_once: list[str] = []

    def flaky(cfg, root, path):
        if path == "src/pkg/cfg.py" and not failed_once:
            failed_once.append(path)
            raise TsgTransientError(f"{path}: timed out after 60 seconds")
        return fake(cfg, root, path)

    monkeypatch.setattr(tsg_extractor, "run_file", flaky)
    _write(tmp_path, BASE)
    builder = IncrementalGraphBuilder(REPO_KEY, REVISION, tsg=config)
    first = builder.build(tmp_path)
    assert [f["path"] for f in first["statistics"]["tsg"]["failed_files"]] == ["src/pkg/cfg.py"]
    _write(tmp_path, {"src/pkg/other.py": "def h():\n    return 1\n"})
    document, summary = builder.update(tmp_path)
    assert "src/pkg/cfg.py" in summary.tsg_runs
    assert document["statistics"]["tsg"]["failed_files"] == []
    assert _normalized(document) == _normalized(_full(tmp_path, config))


def test_run_file_marks_timeouts_transient(tmp_path, monkeypatch):
    import subprocess

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="tree-sitter-graph", timeout=60)

    monkeypatch.setattr(subprocess, "run", timeout)
    config = TsgConfig(executable=tmp_path / "tsg", tree_sitter_dir=tmp_path)
    with pytest.raises(TsgTransientError):
        tsg_extractor.run_file(config, tmp_path, "src/a.py")
