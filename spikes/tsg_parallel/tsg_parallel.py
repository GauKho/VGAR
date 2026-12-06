"""Spike 07/12: does running tree-sitter-graph in parallel let the Azure SDK monorepo (45k files) finish?

Served code runs one ``tree-sitter-graph`` process per file, one after another (``builder.py`` ``_collect_tsg_facts``).
This spike swaps in a thread pool (the work is in child processes, so threads are enough), times each build phase and
runs one SWE-bench-Live task the way ``run_swelive_eval.py`` does. Served code is not changed.

  PYTHONPATH=src python spikes/tsg_parallel/tsg_parallel.py <root> <manifest> <task> --out <json> [--workers 0] <runner options>

``--workers 0`` keeps the served sequential loop (baseline). Prints the phase times and writes the task record plus a
graph digest, so two runs of one task can be compared for equality.
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ablation_matrix"), str(ROOT / "src"), str(ROOT / "scripts")]

import run_swelive_eval as run

from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.tsg_extractor import TsgError

PHASES: dict[str, float] = {}
DIGEST: dict[str, str] = {}


def _timed(name, method):
    def wrapper(self, *args, **kwargs):
        started = time.perf_counter()
        try:
            return method(self, *args, **kwargs)
        finally:
            PHASES[name] = PHASES.get(name, 0.0) + time.perf_counter() - started
    return wrapper


def parallel_collect(workers: int):
    """``_collect_tsg_facts`` with the per-file calls in a pool; same report, same facts, same file order."""
    original = PythonGraphBuilder._collect_tsg_facts

    def collect(self, root, python_files):
        from vgar.graph import tsg_extractor
        reason, version = tsg_extractor.check_available(self.tsg_config)
        self.tsg_report = {"status": "fallback", "reason": reason, "version": version, "file_count": 0,
                           "failed_files": [], "added": {}, "unmatched": {}}
        if reason is not None:
            return {}
        paths = [file_path.relative_to(root).as_posix() for file_path in python_files]

        def one(relative_path):
            try:
                return relative_path, self._run_tsg_file(root, relative_path), None
            except TsgError as error:
                return relative_path, None, error

        facts = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for relative_path, result, error in pool.map(one, paths):   # map keeps input order
                if error is None:
                    facts[relative_path] = result
                else:
                    self.tsg_report["failed_files"].append({"path": relative_path, "reason": str(error)})
        self.tsg_report.update(status="partial" if self.tsg_report["failed_files"] else "ready",
                               file_count=len(facts), rules_sha256=self._hash_bytes(self.tsg_config.rules.read_bytes()))
        return facts

    return collect if workers > 0 else original


def main(argv: list[str]) -> int:
    workers = int(argv[argv.index("--workers") + 1]) if "--workers" in argv else 0
    out = Path(argv[argv.index("--out") + 1])
    rest = [a for i, a in enumerate(argv) if a not in ("--workers", "--out")
            and (i == 0 or argv[i - 1] not in ("--workers", "--out"))]
    root, manifest, task = Path(rest[0]), Path(rest[1]), rest[2]
    args = run.parse_args([str(root), str(manifest), "--out", str(out.parent / "unused"), *rest[3:]])
    row = next(t for t in json.loads(manifest.read_text(encoding="utf-8"))["tasks"] if t["instance_id"] == task)

    PythonGraphBuilder._collect_tsg_facts = _timed("tsg", parallel_collect(workers))
    PythonGraphBuilder._prepare_scip = _timed("scip", PythonGraphBuilder._prepare_scip)
    PythonGraphBuilder._resolve_lsp = _timed("lsp", PythonGraphBuilder._resolve_lsp)
    load = run.runner.load_or_build_graph

    def capture(*a, **k):
        started = time.perf_counter()
        document, meta = load(*a, **k)
        PHASES["build_total"] = time.perf_counter() - started
        body = json.dumps({"nodes": sorted(document["nodes"], key=lambda n: n["id"]),
                           "edges": sorted(document["edges"], key=lambda e: (e["source_id"], e["type"], e["target_id"], e.get("id", "")))},
                          sort_keys=True, default=str)
        DIGEST["graph"] = hashlib.sha256(body.encode()).hexdigest()
        return document, meta

    run.runner.load_or_build_graph = capture
    run.prune_task(root, row)
    started = time.perf_counter()
    record = run.evaluate_live_task(root, row, args)
    total = time.perf_counter() - started
    run.prune_task(root, row)
    result = {"task": task, "workers": workers, "total_seconds": total, "phases": PHASES, "graph_digest": DIGEST.get("graph"),
              "nodes": record["graph"]["nodes"], "edges": record["graph"]["edges"], "files": record["source_file_count"],
              "layer_status": record["layer_status"],
              "metrics_4000": {k: record["metrics"]["4000"].get(k) for k in
                               ("file_recall@5", "file_mrr", "function_recall@5", "packed_gold_file_in_context")},
              "ranked_top10": record["ranked"][:10]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("task", "workers", "total_seconds", "phases", "graph_digest", "nodes", "edges",
                                              "files", "metrics_4000")}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
