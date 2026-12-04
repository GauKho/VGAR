"""Gate for spec 2026-12-02 §6.3: incremental updates with SCIP on equal a full build on a real repository.

The repository is copied (without .git) to a temp folder; the TSG edit sequence (spikes/tsg_incremental) plus a
no-edit step runs; after each step ``IncrementalGraphBuilder(scip, lsp, tsg).update`` is compared with a fresh
``PythonGraphBuilder`` build, ignoring only the run-specific fields of spec §6.1.
Mode ``scip``: SCIP with its default timeout (600 s). Mode ``lsp``: ``VGAR_SCIP_TIMEOUT=0.01`` so SCIP fails and
the LSP fallback runs. Mode ``lsp-only``: no SCIP, LSP alone (spec 2026-12-02 LSP).

Usage: python spikes/scip_incremental/edit_sequence_scip.py OUT_JSON {scip|lsp|lsp-only} NAME=REPO_ROOT [...]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tsg_incremental"))
from edit_sequence import REVISION, edits, target_module  # noqa: E402

from vgar.graph.builder import PythonGraphBuilder  # noqa: E402
from vgar.graph.incremental import IncrementalGraphBuilder  # noqa: E402
from vgar.graph.layer_config import (LSP_RUNTIME, SCIP_RUNTIME, default_tsg_entries, layer_configs,  # noqa: E402
                                     prune_layer_runs)

RUN_KEYS = ("duration_ms", "log_directory", "bundle")


def comparable(document: dict) -> str:
    document = json.loads(json.dumps(document))
    document["statistics"].pop("build_time_ms", None)
    resolver = document["statistics"].get("resolver", {})
    for part in (resolver, resolver.get("lsp") or {}):
        for key in RUN_KEYS:
            part.pop(key, None)
    return json.dumps(document, sort_keys=True)


def run(name: str, source: Path, mode: str) -> dict:
    work = Path(tempfile.mkdtemp(prefix=f"scip-inc-{name}-")) / source.name
    shutil.copytree(source, work, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    env = {"VGAR_SCIP_ENTRY": str(SCIP_RUNTIME.resolve()), "VGAR_LSP_ENTRY": str(LSP_RUNTIME.resolve()),
           "VGAR_NODE": shutil.which("node"), "VGAR_GRAPH_DATABASE": str(work.parent / "g.db"),
           **default_tsg_entries(os.environ)}
    if mode == "lsp":
        env["VGAR_SCIP_TIMEOUT"] = "0.01"
    if mode == "lsp-only":
        del env["VGAR_SCIP_ENTRY"]
    if mode == "jarvis":   # SCIP + LSP + TSG + JARVIS (spec 2026-12-03 §5.3); needs Docker and vgar/jarvis-analyzer:v1.0
        env["VGAR_JARVIS"] = "1"
    layers = layer_configs(env)
    process = psutil.Process()
    try:
        builder = IncrementalGraphBuilder(work.name, REVISION, scip=layers.scip, lsp=layers.lsp, tsg=layers.tsg,
                                          jarvis=layers.jarvis)
        started = time.perf_counter()
        builder.build(work)
        cold = time.perf_counter() - started
        steps = []
        for step, apply in [*edits(work), ("no_edit", lambda: None)]:
            apply()
            document, summary = builder.update(work)
            started = time.perf_counter()
            full = PythonGraphBuilder(repo_key=work.name, repository_revision=REVISION, **layers.builder_kwargs()).build(work)
            full_seconds = time.perf_counter() - started
            resolver = document["statistics"]["resolver"]
            lsp = resolver.get("lsp") or {}
            row = {"step": step, "equal": comparable(document) == comparable(full), "scip_mode": summary.scip_mode, "lsp_mode": summary.lsp_mode,
                   "jarvis_mode": summary.jarvis_mode, "jarvis_seconds": round(summary.jarvis_seconds, 2),
                   "lsp_seconds": round(summary.lsp_seconds, 2),
                   "scip_seconds": round(summary.scip_seconds, 2), "update_seconds": round(summary.total_seconds, 2),
                   "full_seconds": round(full_seconds, 2), "rss_mb": round(process.memory_info().rss / 2**20),
                   "resolver_active": resolver.get("active"), "tsg_status": (document["statistics"].get("tsg") or {}).get("status"),
                   "nodes": len(document["nodes"]), "edges": len(document["edges"])}
            if mode != "scip":
                row.update(lsp_status=lsp.get("status"), lsp_requests=lsp.get("request_count"),
                           lsp_time_limit=lsp.get("error_type") == "TimeoutError")
            steps.append(row)
            prune_layer_runs(layers)
            print(f"{name}/{mode} {step}: {json.dumps(row)}", flush=True)
        return {"root": str(source), "mode": mode, "python_files": sum(1 for _ in work.rglob("*.py")),
                "target": target_module(work).relative_to(work).as_posix(), "cold_seconds": round(cold, 2),
                "steps": steps}
    finally:
        shutil.rmtree(work.parent, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("mode", choices=("scip", "lsp", "lsp-only", "jarvis"))
    parser.add_argument("repos", nargs="+")
    args = parser.parse_args()
    report = json.loads(args.out.read_text(encoding="utf-8")) if args.out.exists() else {}
    for spec in args.repos:
        name, root = spec.split("=", 1)
        report[f"{name}/{args.mode}"] = run(name, Path(root).resolve(), args.mode)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    failed = [(n, s["step"]) for n, r in report.items() for s in r["steps"] if not s["equal"]]
    print("ALL EQUAL" if not failed else f"NOT EQUAL: {failed}")


if __name__ == "__main__":
    main()
