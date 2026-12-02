"""Incremental vs full build with tree-sitter-graph on a real repository, over a fixed edit sequence.

Spec 2026-12-01 §6 (real repos). The repository is copied (without .git) to a temp folder; after each edit
``IncrementalGraphBuilder(tsg=...).update`` is compared with a fresh ``PythonGraphBuilder(tsg=...).build``
(canonical JSON, ``statistics.build_time_ms`` dropped).

Usage (VGAR_TSG_EXECUTABLE and VGAR_TSG_TREE_SITTER_DIR set):
    python spikes/tsg_incremental/edit_sequence.py OUT_JSON NAME=REPO_ROOT [NAME=REPO_ROOT ...]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.incremental import IncrementalGraphBuilder
from vgar.graph.tsg_extractor import TsgConfig

REVISION = "tsg-incremental-spike"


def canonical(document: dict) -> str:
    document = json.loads(json.dumps(document))
    document["statistics"].pop("build_time_ms", None)
    return json.dumps(document, sort_keys=True)


def target_module(root: Path) -> Path:
    """First non-test module, in sorted order, that sits in a package and is not ``__init__.py``."""
    for path in sorted(root.rglob("*.py"), key=lambda p: p.relative_to(root).as_posix()):
        relative = path.relative_to(root).as_posix()
        if (path.name != "__init__.py" and (path.parent / "__init__.py").is_file()
                and "test" not in relative.lower()):
            return path
    raise SystemExit(f"no package module under {root}")


def module_name(root: Path, path: Path) -> str:
    parts, folder = [path.stem], path.parent
    while folder != root and (folder / "__init__.py").is_file():   # stops below source roots such as src/
        parts.insert(0, folder.name)
        folder = folder.parent
    return ".".join(parts)


def edits(root: Path):
    """Yield (step name, function applying the edit)."""
    a = target_module(root)
    new = a.parent / "_vgar_new.py"
    absolute = module_name(root, a)

    def append(path: Path, text: str):
        return lambda: path.write_bytes(path.read_bytes() + text.encode("utf-8"))

    def replace(path: Path, old: str, new_text: str):
        return lambda: path.write_bytes(path.read_bytes().replace(old.encode(), new_text.encode()))

    yield "edit_body", append(a, "\n_vgar_marker = 1\n")
    yield "add_function", append(a, "\ndef _vgar_added():\n    return _vgar_marker\n")
    yield "add_file", lambda: new.write_text(
        f"from .{a.stem} import _vgar_marker\n\ndef reader():\n    return _vgar_marker\n", encoding="utf-8")
    yield "rename_global_read_across_files", lambda: (replace(a, "_vgar_marker", "_vgar_renamed")(),
                                                       replace(new, "_vgar_marker", "_vgar_renamed")())
    yield "switch_import", replace(new, f"from .{a.stem} import", f"from {absolute} import")
    yield "syntax_error", append(new, "def broken(:\n")
    yield "fix_syntax", replace(new, "def broken(:\n", "")
    yield "delete_file", new.unlink


def run(name: str, source: Path, config: TsgConfig) -> dict:
    work = Path(tempfile.mkdtemp(prefix=f"tsg-inc-{name}-")) / source.name
    shutil.copytree(source, work, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    try:
        builder = IncrementalGraphBuilder(work.name, REVISION, tsg=config)
        started = time.perf_counter()
        builder.build(work)
        cold_incremental = time.perf_counter() - started
        started = time.perf_counter()
        PythonGraphBuilder(repo_key=work.name, repository_revision=REVISION, tsg=config).build(work)
        cold_full = time.perf_counter() - started
        steps = []
        for step, apply in edits(work):
            apply()
            document, summary = builder.update(work)
            started = time.perf_counter()
            full = PythonGraphBuilder(repo_key=work.name, repository_revision=REVISION, tsg=config).build(work)
            full_seconds = time.perf_counter() - started
            steps.append({"step": step, "equal": canonical(document) == canonical(full),
                          "update_seconds": round(summary.total_seconds, 2), "full_seconds": round(full_seconds, 2),
                          "tsg_runs": list(summary.tsg_runs), "tsg_status": document["statistics"]["tsg"]["status"],
                          "nodes": len(document["nodes"]), "edges": len(document["edges"])})
            print(f"{name} {step}: equal={steps[-1]['equal']} update={steps[-1]['update_seconds']}s "
                  f"full={steps[-1]['full_seconds']}s runs={steps[-1]['tsg_runs']}", flush=True)
        return {"root": str(source), "python_files": sum(1 for _ in work.rglob("*.py")),
                "target": target_module(work).relative_to(work).as_posix(),
                "cold_incremental_seconds": round(cold_incremental, 2), "cold_full_seconds": round(cold_full, 2),
                "steps": steps}
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("repos", nargs="+")
    args = parser.parse_args()
    config = TsgConfig.from_env()
    if config is None:
        sys.exit("set VGAR_TSG_EXECUTABLE and VGAR_TSG_TREE_SITTER_DIR")
    report = {}
    for spec in args.repos:
        name, root = spec.split("=", 1)
        report[name] = run(name, Path(root).resolve(), config)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    failed = [(n, s["step"]) for n, r in report.items() for s in r["steps"] if not s["equal"]]
    print("ALL EQUAL" if not failed else f"NOT EQUAL: {failed}")


if __name__ == "__main__":
    main()
