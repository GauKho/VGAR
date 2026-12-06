"""E1 (experiment brief 02/12 §5): cold full-build time and memory by repository size, four layer configs.

Each build runs in a fresh Python process (no in-process caches) with a fresh work dir, through the same call the
graph server makes for a full build (``compare_layer_combos.build``). Round 0 is a warm-up and is not reported;
later rounds go round-robin over the configs so machine drift spreads evenly. Peak memory = largest sum of RSS over
the build process and its children (TSG CLI, node/SCIP), sampled every 0.25 s.

Usage:
  python e1_build_time.py run OUT.jsonl NAME=ROOT [NAME=ROOT ...] --reps N   (appends; reruns skip done runs)
  python e1_build_time.py summarize OUT.jsonl [OUT2.jsonl ...] SUMMARY.json
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layer_combo"))
from compare_layer_combos import CONFIGS, build  # noqa: E402

SCIP_TIMEOUT = "1800"   # default 600 s; sympy/django SCIP must finish for the layer's cost to be measured


def one(root: Path, config: str) -> None:
    env = dict(CONFIGS[config])
    if "VGAR_SCIP_ENTRY" in env:
        env["VGAR_SCIP_TIMEOUT"] = SCIP_TIMEOUT
    work = Path(tempfile.mkdtemp(prefix="e1-"))
    try:
        document, seconds = build(root, env, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    stats = document["statistics"]
    resolver, tsg = stats.get("resolver") or {}, stats.get("tsg") or {}
    scip = resolver.get("scip") if isinstance(resolver.get("scip"), dict) else resolver
    print(json.dumps({"seconds": seconds, "nodes": len(document["nodes"]), "edges": len(document["edges"]),
                      "graph_version": document["graph_version"], "resolver": resolver.get("active"),
                      "resolver_status": resolver.get("status"), "scip_ms": scip.get("duration_ms"),
                      "tsg_status": tsg.get("status"), "tsg_failed_files": len(tsg.get("failed_files") or []),
                      "failed_file_count": stats.get("failed_file_count")}))


def measured(root: Path, config: str) -> dict:
    started = time.perf_counter()
    proc = psutil.Popen([sys.executable, __file__, "one", str(root), config], stdout=subprocess.PIPE, text=True)
    peak = 0
    while proc.poll() is None:
        try:
            peak = max(peak, sum(p.memory_info().rss for p in [proc, *proc.children(recursive=True)]))
        except psutil.Error:
            pass
        time.sleep(0.25)
    out = proc.stdout.read().strip().splitlines()
    if proc.returncode != 0 or not out:
        return {"error": f"exit {proc.returncode}", "wall_seconds": time.perf_counter() - started}
    return {**json.loads(out[-1]), "peak_rss_mb": round(peak / 2**20), "wall_seconds": time.perf_counter() - started}


def run(out: Path, repos: list[str], reps: int) -> None:
    done = {(r["repo"], r["round"], r["config"]) for r in map(json.loads, out.read_text().splitlines())} \
        if out.exists() else set()
    for spec in repos:
        name, root = spec.split("=", 1)
        root = Path(root).resolve()
        py = list(root.rglob("*.py"))
        size = {"py_files": len(py), "loc": sum(p.read_bytes().count(b"\n") for p in py)}
        for rnd in range(reps + 1):
            for config in CONFIGS:
                if (name, rnd, config) in done:
                    continue
                row = {"repo": name, "round": rnd, "warmup": rnd == 0, "config": config, **size,
                       **measured(root, config)}
                with out.open("a") as f:
                    f.write(json.dumps(row) + "\n")
                print(name, rnd, config, row.get("seconds", row.get("error")), row.get("peak_rss_mb"), flush=True)


def median_ci(xs: list[float]) -> tuple[float, float, float, float]:
    """Median and the distribution-free order-statistic CI with coverage closest to and >= 95% (or the widest)."""
    xs, n = sorted(xs), len(xs)
    best = (xs[0], xs[-1], 1 - 2 * 0.5 ** n)
    for k in range(n // 2):
        cover = sum(math.comb(n, i) for i in range(k + 1, n - k)) / 2 ** n   # P(x_(k+1) <= median <= x_(n-k))
        if cover >= 0.95:
            best = (xs[k], xs[n - k - 1], cover)
    return statistics.median(xs), *best


def loglog(points: list[tuple[float, float]]) -> dict:
    lx, ly = [math.log10(x) for x, _ in points], [math.log10(y) for _, y in points]
    mx, my = statistics.fmean(lx), statistics.fmean(ly)
    sxx = sum((x - mx) ** 2 for x in lx)
    slope = sum((x - mx) * (y - my) for x, y in zip(lx, ly)) / sxx
    ss_res = sum((y - (my + slope * (x - mx))) ** 2 for x, y in zip(lx, ly))
    ss_tot = sum((y - my) ** 2 for y in ly)
    return {"slope": round(slope, 3), "r2": round(1 - ss_res / ss_tot, 4), "n": len(points)}


def summarize(inputs: list[Path], out: Path) -> None:
    rows = [json.loads(line) for p in inputs for line in p.read_text().splitlines()]
    cells: dict = {}
    for r in rows:
        cells.setdefault((r["repo"], r["config"]), []).append(r)
    table = []
    for (repo, config), rs in cells.items():
        ok = [r for r in rs if not r["warmup"] and "seconds" in r]
        if not ok:
            table.append({"repo": repo, "config": config, "error": [r.get("error") for r in rs]})
            continue
        med, lo, hi, cover = median_ci([r["seconds"] for r in ok])
        table.append({"repo": repo, "config": config, "n": len(ok), "py_files": ok[0]["py_files"], "loc": ok[0]["loc"],
                      "nodes": ok[0]["nodes"], "edges": ok[0]["edges"], "median_s": round(med, 2),
                      "ci_low_s": round(lo, 2), "ci_high_s": round(hi, 2), "ci_coverage": round(cover, 3),
                      "peak_rss_mb_median": statistics.median(r["peak_rss_mb"] for r in ok),
                      "scip_ms_median": statistics.median(r["scip_ms"] for r in ok) if ok[0].get("scip_ms") else None,
                      "graph_versions": len({r["graph_version"] for r in ok}),
                      "layer_status": sorted({f'{r["resolver"]}/{r["resolver_status"]}/tsg:{r["tsg_status"]}' for r in ok}),
                      "errors": sum("error" in r for r in rs if not r["warmup"])})
    fits = {}
    for config in CONFIGS:
        cs = [t for t in table if t["config"] == config and "median_s" in t]
        if len(cs) >= 3:
            fits[config] = {"time_vs_loc": loglog([(t["loc"], t["median_s"]) for t in cs]),
                            "time_vs_nodes_edges": loglog([(t["nodes"] + t["edges"], t["median_s"]) for t in cs]),
                            "rss_vs_loc": loglog([(t["loc"], t["peak_rss_mb_median"]) for t in cs])}
    env = {"python": platform.python_version(), "os": platform.platform(), "cpu": platform.processor(),
           "logical_cpus": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30, 1)}
    out.write_text(json.dumps({"environment": env, "cells": table, "loglog": fits}, indent=1))
    print(json.dumps(fits, indent=1))


if __name__ == "__main__":
    if sys.argv[1] == "one":
        one(Path(sys.argv[2]), sys.argv[3])
        sys.exit()
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("run", "summarize"))
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--reps", type=int, default=10)
    args = parser.parse_args()
    if args.mode == "run":
        run(Path(args.paths[0]), args.paths[1:], args.reps)
    else:
        summarize([Path(p) for p in args.paths[:-1]], Path(args.paths[-1]))
