"""History coverage check (step 1 before any GraphDiff retrieval rerun): how often is the bug in recently changed code?

Per task, from the first-parent window of N commits ending at ``base_commit``:
  file covered - a gold file was changed in the window;
  fn covered   - a gold function's body or signature changed in the window (``ast`` diff, as why_no_gain.py).
Gold = R1's ``extract_gold`` on the developer patch (functions owning a changed line, source files only).

Usage: PYTHONPATH=<checkout>/src python coverage_check.py <tasks.json> <out.json> <clone_root> [<clone_root> ...]
  tasks.json: list of {repo, instance_id, base_commit, patch}, or an R1 manifest {"tasks": [...]} whose rows carry
  ``gold_patch_path`` (read relative to the rt1 root, three levels above the manifest).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from vgar.evaluation.retrieval.chunks import decode_source, module_name
from vgar.evaluation.retrieval.gold_labels import extract_gold, parse_patch
from vgar.graph.ast_diff import diff_python_commit
from vgar.graph.history import read_commit_history

WINDOWS = (50, 200)


def base_sources(clone: Path, base: str, patch: str) -> dict[str, str]:
    sources = {}
    for change in parse_patch(patch):
        path = change["old_path"]
        if path and path.endswith(".py"):
            shown = subprocess.run(["git", "-C", str(clone), "show", f"{base}:{path}"], capture_output=True)
            if shown.returncode == 0:
                sources[path] = decode_source(shown.stdout)
    return sources


def coverage(clone: Path, base: str, gold: dict, max_commits: int) -> dict:
    window = read_commit_history(clone, revision=base, max_commits=max_commits)
    counts = window.change_counts
    hits = {g: 0 for g in gold["gold_functions"]}
    wanted = {g.split("::", 1)[0] for g in hits}
    for commit in window.commits:
        if not any(v.path in wanted for c in commit.files for v in (c.before, c.after) if v is not None):
            continue
        for file_diff in diff_python_commit(clone, commit):
            path = (file_diff.after or file_diff.before).path
            if path not in wanted or file_diff.parse_error is not None:
                continue
            changed = {module_name(path) + "." + e.symbol for e in file_diff.ast_diff.edits
                       if e.change != "MODIFIED" or {"body", "declaration"} & set(e.changed_parts)}
            for g in hits:
                qual = g.split("::", 1)[1]
                if g.startswith(path + "::") and any(qual == s or qual.startswith(s + ".") for s in changed):
                    hits[g] += 1
    times = [c.commit_time for c in window.commits]
    return {"commits": len(window.commits), "span_days": round((max(times) - min(times)) / 86400, 1) if times else 0,
            "file_covered": any(counts.get(f, 0) for f in gold["gold_files"]),
            "fn_covered": any(hits.values()), "gold_fn_hits": hits}


def main() -> None:
    tasks_path, out, roots = Path(sys.argv[1]), Path(sys.argv[2]), [Path(a) for a in sys.argv[3:]]
    data = json.loads(tasks_path.read_text(encoding="utf-8"))
    tasks = data["tasks"] if isinstance(data, dict) else data
    rows = []
    for task in tasks:
        patch = task.get("patch") or (tasks_path.parents[2] / task["gold_patch_path"]).read_text(encoding="utf-8")
        clone = next(r / task["repo"].replace("/", "__") for r in roots if (r / task["repo"].replace("/", "__")).is_dir())
        gold = extract_gold(patch, base_sources(clone, task["base_commit"], patch))
        row = {"instance_id": task["instance_id"], "gold_files": gold["gold_files"],
               "gold_functions": gold["gold_functions"], "multi_file": len(gold["all_changed_source_files"]) > 1}
        if gold["gold_functions"]:
            row["windows"] = {n: coverage(clone, task["base_commit"], gold, n) for n in WINDOWS}
        rows.append(row)
        print(task["instance_id"], {n: (w["file_covered"], w["fn_covered"]) for n, w in row.get("windows", {}).items()},
              file=sys.stderr)
    scored = [r for r in rows if "windows" in r]
    summary = {"tasks": len(rows), "with_gold_function": len(scored),
               "multi_file": sum(r["multi_file"] for r in rows)}
    for n in WINDOWS:
        ws = [r["windows"][n] for r in scored]
        summary[f"window_{n}"] = {"file_covered": sum(w["file_covered"] for w in ws),
                                  "fn_covered": sum(w["fn_covered"] for w in ws),
                                  "median_span_days": sorted(w["span_days"] for w in ws)[len(ws) // 2] if ws else None}
    out.write_text(json.dumps({"summary": summary, "tasks": rows}, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
