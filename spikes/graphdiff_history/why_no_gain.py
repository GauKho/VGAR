"""Why did R1 history (none/raw/graphdiff) give no gain? Per-task diagnosis on the 50 dev tasks.

For each task, from the 50-commit first-parent window ending at base_commit:
  raw coverage   - commits touching each gold file (what ``raw`` adds to every node of that file);
  fn coverage    - commits whose AST diff changes a gold function's body/signature (proxy for ``graphdiff``,
                   which counts validated edits per node; RefactoringMiner filtering not re-run);
  file standing  - gold file's count relative to the window maximum, and its rank among changed files.
Then the best gold-function rank of the ``task_trace`` arm in each R1 run, grouped by coverage.

Usage (WSL): PYTHONPATH=<checkout>/src python why_no_gain.py <manifest> <history_root> <results_root> <out.json>
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

from vgar.graph.ast_diff import diff_python_commit
from vgar.graph.history import read_commit_history
from vgar.evaluation.retrieval.chunks import module_name

RUNS = ("r1_hist_none", "r1_hist_raw", "r1_hist_graphdiff")


def gold_rank(arm: dict, gold_functions: set[str]) -> int | None:
    seen: list[str] = []
    for item in arm["rank_order"]:
        parts = item.split(":")
        if len(parts) >= 6 and parts[3] in {"function", "method"}:
            fid = parts[4] + "::" + ":".join(parts[5:])
            if fid not in seen:
                seen.append(fid)
                if fid in gold_functions:
                    return len(seen)
    return None


def main() -> None:
    manifest, history_root, results, out = (Path(a) for a in sys.argv[1:5])
    rows = []
    for task in json.loads(manifest.read_text())["tasks"]:
        iid = task["instance_id"]
        runs = {r: json.loads((results / r / "tasks" / f"{iid}.json").read_text()) for r in RUNS}
        gold = runs["r1_hist_none"]["gold"]
        clone = history_root / task["repo"].replace("/", "__")
        window = read_commit_history(clone, revision=task["base_commit"], max_commits=50)
        counts = window.change_counts
        top = max(counts.values()) if counts else 0
        ordered = sorted(counts, key=lambda p: -counts[p])
        gold_files = gold["gold_files"]
        fn_hits = {g: 0 for g in gold["gold_functions"]}
        wanted = {g.split("::", 1)[0] for g in fn_hits}
        for commit in window.commits:
            if not any((v.path in wanted) for c in commit.files for v in (c.before, c.after) if v is not None):
                continue
            for file_diff in diff_python_commit(clone, commit):
                path = getattr(file_diff.after, "path", None) or getattr(file_diff.before, "path", None)
                if path not in wanted or file_diff.parse_error is not None:
                    continue
                changed = {module_name(path) + "." + e.symbol for e in file_diff.ast_diff.edits
                           if e.change != "MODIFIED" or {"body", "declaration"} & set(e.changed_parts)}
                for g in fn_hits:
                    qual = g.split("::", 1)[1]
                    if g.startswith(path + "::") and any(qual == s or qual.startswith(s + ".") for s in changed):
                        fn_hits[g] += 1
        ranks = {r: gold_rank(runs[r]["arms"]["task_trace"], set(gold["gold_functions"])) for r in RUNS}
        rows.append({
            "instance_id": iid, "window_commits": len(window.commits), "files_in_window": len(counts),
            "window_max": top,
            "gold_file_counts": {f: counts.get(f, 0) for f in gold_files},
            "gold_file_rel": max((counts.get(f, 0) / top for f in gold_files), default=0) if top else 0,
            "gold_file_rank": min((ordered.index(f) + 1 for f in gold_files if f in counts), default=None),
            "gold_fn_hits": fn_hits, "ranks": ranks})
    covered = [r for r in rows if any(r["gold_file_counts"].values())]
    fn_covered = [r for r in rows if any(r["gold_fn_hits"].values())]

    def moves(group, run):
        better = sum(1 for r in group if r["ranks"][run] and r["ranks"]["r1_hist_none"] and r["ranks"][run] < r["ranks"]["r1_hist_none"])
        worse = sum(1 for r in group if r["ranks"][run] and r["ranks"]["r1_hist_none"] and r["ranks"][run] > r["ranks"]["r1_hist_none"])
        return {"better": better, "worse": worse, "same": len(group) - better - worse}

    summary = {
        "tasks": len(rows),
        "median_window_files": statistics.median(r["files_in_window"] for r in rows),
        "gold_file_touched_in_window": len(covered),
        "gold_file_is_window_max": sum(1 for r in rows if r["gold_file_rel"] == 1),
        "gold_file_rel_median_when_touched": statistics.median(r["gold_file_rel"] for r in covered) if covered else None,
        "gold_file_rank_median_when_touched": statistics.median(r["gold_file_rank"] for r in covered) if covered else None,
        "gold_function_changed_in_window": len(fn_covered),
        "rank_moves_raw": {"gold_file_touched": moves(covered, "r1_hist_raw"),
                           "not_touched": moves([r for r in rows if r not in covered], "r1_hist_raw")},
        "rank_moves_graphdiff": {"gold_fn_changed": moves(fn_covered, "r1_hist_graphdiff"),
                                 "not_changed": moves([r for r in rows if r not in fn_covered], "r1_hist_graphdiff")},
    }
    out.write_text(json.dumps({"summary": summary, "tasks": rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
