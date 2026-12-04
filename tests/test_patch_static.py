"""Ruff and mypy on a patch, new diagnostics only (spec 2026-12-03-jarvis-incremental-and-patch-static-design.md §6)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from vgar.graph.builder import PythonGraphBuilder
from vgar.repair import patch_static
from vgar.repair.patch_static import check, mypy_scope, run_tool


def _write(root: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(text, encoding="utf-8")


def _lint(root: Path, before: dict[str, str], after: dict[str, str], tool: str = "ruff", **kwargs) -> dict:
    """Write ``before``, run ``tool``, write ``after``, run again, compare on the files in ``after``."""
    scope = sorted(after)
    _write(root, before)
    first = run_tool(tool, root, scope, **kwargs)
    _write(root, after)
    second = run_tool(tool, root, scope, **kwargs)
    return check(first, second, {p: before.get(p, "") for p in scope}, dict(after))


def test_new_undefined_name_fails_lint(tmp_path):
    result = _lint(tmp_path, {"m.py": "def f():\n    return 1\n"}, {"m.py": "def f():\n    return missing_name\n"})
    assert result["status"] == "FAIL"
    assert result["details"]["introduced"][0]["code"] == "F821"


def test_existing_error_is_not_introduced(tmp_path):
    before = {"m.py": "def f():\n    return missing_name\n"}
    after = {"m.py": "import os\n\n\ndef f():\n    return missing_name\n"}
    assert _lint(tmp_path, before, after)["status"] == "PASS"


def test_new_file_errors_are_introduced(tmp_path):
    assert _lint(tmp_path, {"new.py": ""}, {"new.py": "x = y\n"})["status"] == "FAIL"


def test_mypy_reports_broken_import_in_unchanged_file(tmp_path):
    importer = "from pkg.a import f\n\n\ndef g() -> int:\n    return f()\n"
    before = {"src/pkg/__init__.py": "", "src/pkg/a.py": "def f() -> int:\n    return 1\n", "src/pkg/b.py": importer}
    after = {**before, "src/pkg/a.py": "def h() -> int:\n    return 1\n"}
    scope = ["src/pkg/a.py", "src/pkg/b.py"]
    _write(tmp_path, before)
    first = run_tool("mypy", tmp_path, scope, mypy_path=["src"])
    _write(tmp_path, after)
    second = run_tool("mypy", tmp_path, scope, mypy_path=["src"])
    result = check(first, second, {p: before[p] for p in scope}, {p: after[p] for p in scope})
    assert result["status"] == "FAIL", result
    assert any(item["path"] == "src/pkg/b.py" for item in result["details"]["introduced"])


def test_missing_tool_is_not_run(tmp_path, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("no python")

    monkeypatch.setattr(patch_static.subprocess, "run", missing)
    _write(tmp_path, {"m.py": "x = 1\n"})
    report = run_tool("ruff", tmp_path, ["m.py"])
    result = check(report, report, {"m.py": "x = 1\n"}, {"m.py": "x = 1\n"})
    assert result["status"] == "NOT_RUN" and result["details"]["reason"] == "TOOL_UNAVAILABLE"


def test_timeout_is_not_run(tmp_path, monkeypatch):
    real = subprocess.run

    def slow(argv, *args, **kwargs):
        if "--version" in argv:
            return real(argv, *args, **kwargs)
        raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))

    monkeypatch.setattr(patch_static.subprocess, "run", slow)
    _write(tmp_path, {"m.py": "x = 1\n"})
    report = run_tool("ruff", tmp_path, ["m.py"])
    result = check(report, report, {"m.py": "x = 1\n"}, {"m.py": "x = 1\n"})
    assert result["status"] == "NOT_RUN" and result["details"]["reason"] == "TOOL_TIMEOUT"


def test_target_config_is_ignored(tmp_path):
    _write(tmp_path, {"pyproject.toml": '[tool.ruff.lint]\nselect = ["ALL"]\n'})
    clean = {"m.py": "def f(x):\n    return x\n"}
    result = _lint(tmp_path, clean, {"m.py": clean["m.py"] + "\n\ndef g(y):\n    return y\n"})
    assert result["status"] == "PASS" and result["details"]["introduced"] == []


def test_introduced_is_capped(tmp_path):
    body = "".join(f"x{i} = missing{i}\n" for i in range(25))
    result = _lint(tmp_path, {"m.py": ""}, {"m.py": body})
    assert len(result["details"]["introduced"]) == 20 and result["details"]["introduced_count"] == 25


def test_mypy_scope_adds_importers(tmp_path):
    _write(tmp_path, {"src/pkg/__init__.py": "", "src/pkg/a.py": "def f():\n    return 1\n",
                      "src/pkg/b.py": "from pkg.a import f\n", "src/pkg/c.py": "X = 1\n"})
    document = PythonGraphBuilder(repo_key="r", repository_revision="v1").build(tmp_path)
    assert mypy_scope(document, ["src/pkg/a.py"]) == (["src/pkg/a.py", "src/pkg/b.py"], False)


def test_unchanged_file_keeps_existing_errors_on_repeated_lines(tmp_path):
    # An importer that does not change: its pre-existing error on a non-unique line is not "introduced".
    text = "x = missing\nx = missing\n"
    assert _lint(tmp_path, {"m.py": text}, {"m.py": text})["status"] == "PASS"
