"""Summary tables of a SWE-bench-Live run (spec 2026-12-06 §5.3, §5.4).

  python ablation_matrix/summarize_swelive.py <out>    -> <out>/summary.json, summary.md, build_time.csv

Main table: every task with >= 1 source file, a failed task scoring 0 on every quality metric. Side table: succeeded
tasks only (also the cost metrics). Strata: all / multi / single / seen (repo in the dev set) / new.
"""
from __future__ import annotations

import csv
import json
import math
import random
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src"), str(HERE.parent / "scripts")]

from run_r1_ablation import _bootstrap

from vgar.evaluation.gold_impact import summarize as summarize_i1
from vgar.evaluation.trace_quality import RankedTrace, TraceScore, summarise as summarize_trace

STRATA = {"all": lambda t: True, "multi": lambda t: t["n_source_files"] >= 2, "single": lambda t: t["n_source_files"] == 1,
          "seen": lambda t: t["seen_in_dev"], "new": lambda t: not t["seen_in_dev"]}
REPORT_METRICS = ("file_recall@1", "file_recall@5", "function_recall@5", "file_mrr", "function_mrr", "file_all_gold@5",
                  "file_all_gold@10", "packed_gold_file_in_context", "packed_gold_function_in_context",
                  "packed_frontier_in_context", "packed_all_gold_files_in_context")


def is_quality(name: str) -> bool:
    return "recall" in name or "mrr" in name or "all_gold" in name or name.endswith("in_context")


def _stat(values: list[float], seed: int) -> dict[str, Any]:
    return {"mean": statistics.fmean(values), "n": len(values), "ci95": _bootstrap(values, seed)}


def _diff(a: list[float], b: list[float], seed: int, rounds: int = 2000) -> dict[str, Any]:
    """Unpaired bootstrap CI95 of mean(a) - mean(b)."""
    rng = random.Random(seed)
    deltas = sorted(statistics.fmean(rng.choices(a, k=len(a))) - statistics.fmean(rng.choices(b, k=len(b)))
                    for _ in range(rounds))
    return {"mean_delta": statistics.fmean(a) - statistics.fmean(b), "n": [len(a), len(b)],
            "ci95": [deltas[int(0.025 * rounds)], deltas[int(0.975 * rounds) - 1]]}


def _load(out: Path) -> list[dict]:
    records = [json.loads(path.read_text(encoding="utf-8")) for path in sorted((out / "tasks").glob("*.json"))]
    hashes = sorted({r["builder_hash"] for r in records if r.get("builder_hash")})
    if len(hashes) > 1:
        raise ValueError(f"task results come from several commits: {', '.join(hashes)}; rerun on one commit")
    return records


def _r1(population: list[dict], budget: str, seed: int) -> dict[str, Any]:
    values: dict[str, dict[str, dict[str, float | None]]] = {}   # instance id -> metric -> value, per table
    names = sorted({k for r in population if r["status"] == "SUCCEEDED"
                    for k, v in r["metrics"][budget].items()
                    if isinstance(v, (int, float)) and not isinstance(v, bool)})
    for r in population:
        ok = r["status"] == "SUCCEEDED"
        merged = r["metrics"][budget] if ok else {}
        values[r["instance_id"]] = {name: merged.get(name) if ok else (0.0 if is_quality(name) else None)
                                    for name in names}
    tables: dict[str, Any] = {"main": {}, "succeeded": {}}
    for table in tables:
        for stratum, keep in STRATA.items():
            rows = [r for r in population if keep(r) and (table == "main" or r["status"] == "SUCCEEDED")]
            tables[table][stratum] = {}
            for name in names:
                if table == "main" and not is_quality(name):
                    continue
                column = [values[r["instance_id"]][name] for r in rows if values[r["instance_id"]][name] is not None]
                if column:
                    tables[table][stratum][name] = _stat(column, seed)
    multi = [r for r in population if STRATA["multi"](r)]
    single = [r for r in population if STRATA["single"](r)]
    tables["multi_minus_single"] = {}
    for name in (n for n in names if is_quality(n)):
        a = [values[r["instance_id"]][name] for r in multi if values[r["instance_id"]][name] is not None]
        b = [values[r["instance_id"]][name] for r in single if values[r["instance_id"]][name] is not None]
        if a and b:
            tables["multi_minus_single"][name] = _diff(a, b, seed)
    return tables


def _resolver(record: dict) -> str:
    status = record.get("layer_status", {})
    scip, lsp = status.get("scip", {}).get("status"), status.get("lsp", {}).get("status")
    return "scip_ready" if scip == "ready" else "lsp_fallback" if lsp == "ready" else "no_resolver"


def summarize(out: Path, seed: int = 0) -> dict[str, Any]:
    """Every table of the report from ``<out>/tasks/*.json``.

    Args:
        out: Run folder.
        seed: Bootstrap seed.

    Raises:
        ValueError: Task results from more than one ``builder_hash``.
    """
    records = _load(out)
    population = [r for r in records if r["n_source_files"] >= 1]
    done = [r for r in records if r["status"] == "SUCCEEDED"]
    budgets = sorted({b for r in done for b in r["metrics"]}, key=int)
    first = budgets[0] if budgets else None
    i1_rows = {r["instance_id"]: r.get("i1") or {"task_id": r["instance_id"], "status": "ERROR"} for r in records}
    traces = {r["instance_id"]: TraceScore(**{**r["trace"], "traces": tuple(RankedTrace(**t) for t in r["trace"]["traces"])})
              for r in done if "trace" in r}
    by_stratum_i1, by_stratum_trace = {}, {}
    for stratum, keep in STRATA.items():
        chosen = [r for r in population if keep(r)]
        by_stratum_i1[stratum] = summarize_i1([i1_rows[r["instance_id"]] for r in chosen])
        scores = [traces[r["instance_id"]] for r in chosen if r["instance_id"] in traces]
        by_stratum_trace[stratum] = summarize_trace(scores, seed=seed) if scores else None
    timed = [r for r in done if r.get("source_file_count") and r["graph"]["build_seconds"] > 0]
    slope = (statistics.linear_regression([math.log(r["source_file_count"]) for r in timed],
                                          [math.log(r["graph"]["build_seconds"]) for r in timed]).slope
             if len({r["source_file_count"] for r in timed}) >= 2 else None)
    repos: dict[str, dict[str, Any]] = {}
    for r in population:
        entry = repos.setdefault(r["repo"], {"n": 0, "succeeded": 0, "file_recall@5": []})
        entry["n"] += 1
        entry["succeeded"] += r["status"] == "SUCCEEDED"
        entry["file_recall@5"].append(r["metrics"][first].get("file_recall@5", 0.0) if r["status"] == "SUCCEEDED" else 0.0)
    return {
        "n_tasks": len(records), "n_no_source": len(records) - len(population), "budgets": budgets,
        "builder_hash": next((r["builder_hash"] for r in records if r.get("builder_hash")), None),
        "r1": {b: _r1(population, b, seed) for b in budgets},
        "trace": by_stratum_trace, "i1": by_stratum_i1,
        "robustness": {"succeeded": len(done), "failed": len(records) - len(done),
                       "failed_by_error": dict(Counter(r.get("error_class") for r in records if r["status"] != "SUCCEEDED")),
                       "resolver": dict(Counter(_resolver(r) for r in done)),
                       "anchor_rate": (statistics.fmean(r["metrics"][first].get("anchor_count", 0) > 0 for r in done)
                                       if done else None)},
        "time": {"build_log_log_slope": slope,
                 "build_seconds_median": statistics.median(r["graph"]["build_seconds"] for r in done) if done else None,
                 "retrieve_seconds_median": (statistics.median(r["metrics"][first]["retrieve_seconds"] for r in done)
                                             if done else None),
                 "wall_seconds_total": sum(r.get("wall_seconds", 0.0) for r in records),
                 "peak_rss_mb_max": max((r.get("peak_rss_mb", 0.0) for r in records), default=None)},
        "repos": {repo: {"n": e["n"], "succeeded": e["succeeded"], "file_recall@5": statistics.fmean(e["file_recall@5"])}
                  for repo, e in sorted(repos.items())},
    }


def _num(value: Any) -> str:
    return "—" if value is None else f"{value:.3f}".replace(".", ",")


def render(summary: dict[str, Any]) -> str:
    """Vietnamese tables: per budget, main and succeeded table, one column per stratum."""
    lines = [f"# SWE-bench-Live: tổng hợp ({summary['n_tasks']} task, {summary['n_no_source']} task không sửa file nguồn)",
             "", f"builder_hash `{summary['builder_hash']}`", ""]
    for budget, tables in summary["r1"].items():
        for table, title in (("main", "bảng chính, task lỗi tính 0"), ("succeeded", "chỉ task chạy được")):
            lines += [f"## R1, ngân sách {budget} token, {title}", "",
                      "| Metric | " + " | ".join(f"{s} (n)" for s in STRATA) + " |", "|---" * (len(STRATA) + 1) + "|"]
            for name in REPORT_METRICS:
                cells = []
                for stratum in STRATA:
                    stat = tables[table][stratum].get(name)
                    cells.append("—" if stat is None else f"{_num(stat['mean'])} ({stat['n']})")
                lines.append(f"| {name} | " + " | ".join(cells) + " |")
            lines.append("")
        lines += [f"### Nhiều file − một file (ngân sách {budget}, bảng chính, CI95 bootstrap không ghép cặp)", "",
                  "| Metric | Hiệu | CI95 |", "|---|---|---|"]
        for name in REPORT_METRICS:
            diff = tables["multi_minus_single"].get(name)
            if diff:
                lines.append(f"| {name} | {_num(diff['mean_delta'])} | [{_num(diff['ci95'][0])}; {_num(diff['ci95'][1])}] |")
        lines.append("")
    robust, time_ = summary["robustness"], summary["time"]
    lines += ["## Độ bền và thời gian", "", f"- Chạy được {robust['succeeded']}, lỗi {robust['failed']}: {robust['failed_by_error']}",
              f"- Resolver: {robust['resolver']}; tỉ lệ issue có anchor: {_num(robust['anchor_rate'])}",
              f"- Build: trung vị {_num(time_['build_seconds_median'])} s, độ dốc log-log theo số file {_num(time_['build_log_log_slope'])}",
              f"- Retrieval: trung vị {_num(time_['retrieve_seconds_median'])} s; RAM cao nhất {_num(time_['peak_rss_mb_max'])} MB; "
              f"tổng thời gian {_num(time_['wall_seconds_total'] / 3600)} giờ", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    out = Path((argv if argv is not None else sys.argv[1:])[0])
    summary = summarize(out)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "summary.md").write_text(render(summary), encoding="utf-8")
    columns = ("instance_id", "repo", "source_file_count", "nodes", "edges", "build_seconds", "peak_rss_mb",
               "retrieve_seconds", "resolver")
    with (out / "build_time.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        for path in sorted((out / "tasks").glob("*.json")):
            r = json.loads(path.read_text(encoding="utf-8"))
            if r["status"] == "SUCCEEDED":
                first = sorted(r["metrics"], key=int)[0]
                writer.writerow([r["instance_id"], r["repo"], r["source_file_count"], r["graph"]["nodes"], r["graph"]["edges"],
                                 r["graph"]["build_seconds"], r.get("peak_rss_mb"), r["metrics"][first]["retrieve_seconds"],
                                 _resolver(r)])
    print(out / "summary.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
