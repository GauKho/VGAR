"""JARVIS result reused by key in incremental updates (spec 2026-12-03-jarvis-incremental-and-patch-static-design.md §5)."""
from __future__ import annotations

import json

import pytest

from vgar.graph import jarvis_runner
from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.incremental import IncrementalGraphBuilder
from vgar.graph.jarvis_runner import JarvisConfig, JarvisResult

FILES = {
    "lib/__init__.py": "",
    "lib/a.py": "def f():\n    return 1\n",
    "lib/b.py": "from lib.a import f\n\n\ndef g():\n    return f()\n",
    "tests/test_a.py": "from lib.a import f\n\n\ndef test_f():\n    assert f() == 1\n",
}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for relative, text in FILES.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def runner(monkeypatch):
    state = {"calls": 0, "status": "ready"}

    def fake(root, files, source_roots, config):
        state["calls"] += 1
        if state["status"] != "ready":
            return JarvisResult(state["status"], reason="fake")
        return JarvisResult("ready", graph={"lib.b.g": ["lib.a.f"]})

    monkeypatch.setattr(jarvis_runner, "run_jarvis", fake)
    return state


def _incremental():
    return IncrementalGraphBuilder("r", "v1", source_roots=(".",), jarvis=JarvisConfig())


def _comparable(document: dict) -> str:
    document = json.loads(json.dumps(document))
    document["statistics"].pop("build_time_ms", None)
    return json.dumps(document, sort_keys=True)


def test_no_edit_reuses_jarvis(repo, runner):
    builder = _incremental()
    builder.build(repo)
    _, summary = builder.update(repo)
    assert runner["calls"] == 1 and summary.jarvis_mode == "reused"


def test_source_edit_reruns_jarvis(repo, runner):
    builder = _incremental()
    builder.build(repo)
    (repo / "lib/a.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    _, summary = builder.update(repo)
    assert runner["calls"] == 2 and summary.jarvis_mode == "full"


def test_test_only_edit_reuses_jarvis(repo, runner):
    builder = _incremental()
    builder.build(repo)
    (repo / "tests/test_a.py").write_text(FILES["tests/test_a.py"] + "\n\ndef test_g():\n    pass\n", encoding="utf-8")
    _, summary = builder.update(repo)
    assert runner["calls"] == 1 and summary.jarvis_mode == "reused"


def test_timeout_is_remembered_by_key(repo, runner):
    runner["status"] = "timeout"
    builder = _incremental()
    builder.build(repo)
    _, summary = builder.update(repo)
    assert runner["calls"] == 1 and summary.jarvis_mode == "failed_reused"


def test_unavailable_is_not_remembered(repo, runner):
    runner["status"] = "unavailable"
    builder = _incremental()
    builder.build(repo)
    _, summary = builder.update(repo)
    assert runner["calls"] == 2 and summary.jarvis_mode == "failed"


def test_incremental_equals_full_each_step(repo, runner):
    builder = _incremental()
    builder.build(repo)
    edits = [lambda: None,
             lambda: (repo / "lib/a.py").write_text("def f():\n    return 3\n", encoding="utf-8"),
             lambda: None,
             lambda: (repo / "lib/c.py").write_text("from lib.b import g\n\n\ndef h():\n    return g()\n", encoding="utf-8")]
    for edit in edits:
        edit()
        document, _ = builder.update(repo)
        full = PythonGraphBuilder(repo_key="r", repository_revision="v1", source_roots=(".",),
                                  jarvis=JarvisConfig()).build(repo)
        assert _comparable(document) == _comparable(full)
