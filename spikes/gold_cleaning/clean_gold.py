"""M2 spike: are SWE-bench gold function labels noisy, and does cleaning them change R1 numbers?

R1 gold (``extract_gold``) marks every function owning a changed line. Here each gold function is re-classified
with the GraphDiff AST diff (``diff_python_ast``) of base vs patched file:
  behaviour  - body or signature changed (kept), or removed;
  docstring  - only the docstring changed (dropped);
  cosmetic   - AST identical: comment, blank line or formatting only (dropped).
A gold file is dropped when none of its gold functions is kept and its module-level code is unchanged.

Usage (WSL): PYTHONPATH=<checkout>/src python clean_gold.py <manifest> <rt1_root> <history_root> <r1_tasks_dir> <out.json>
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from vgar.evaluation.retrieval.chunks import decode_source, module_name
from vgar.evaluation.retrieval.gold_labels import parse_patch, patched_source
from vgar.evaluation.retrieval.metrics import evaluate_ranking
from vgar.graph.ast_diff import diff_python_ast

GRAPH_ARMS = ("task_trace", "no_task_trace", "task_trace_rt1", "a3", "ast_no_task_trace", "arch_no_task_trace")
TEXT_ARMS = ("bm25", "grep", "neighbor")
KS = (1, 3, 5, 10)


def classify(path: str, before: str, after: str, gold_ids: list[str]) -> tuple[dict[str, str], bool]:
    """Class of each gold function id in ``path``, and whether module-level code changed."""
    diff = diff_python_ast(before.encode(), after.encode())
    module = module_name(path)
    edits = {module + "." + e.symbol: e for e in diff.edits}
    result = {}
    for gold_id in gold_ids:
        qual = gold_id.split("::", 1)[1].split("@", 1)[0]
        # ast_diff counts nested functions in the outer body: walk up to the nearest diffed definition
        name, edit = qual, None
        while name and edit is None and name != module:
            edit = edits.get(name)
            name = name.rpartition(".")[0]
        if edit is None:
            result[gold_id] = "cosmetic"
        elif edit.change != "MODIFIED" or {"body", "declaration"} & set(edit.changed_parts):
            result[gold_id] = "behaviour"
        else:
            result[gold_id] = "docstring"
    return result, diff.module_statements_changed


def function_id(item_id: str) -> str | None:
    # vgar:<repo>:python:<kind>:<path>:<qualname>
    parts = item_id.split(":")
    if len(parts) < 6 or parts[3] not in {"function", "method"}:
        return None
    return parts[4] + "::" + ":".join(parts[5:])


def rows_for(arm: dict) -> list[dict]:
    if "rank_order" in arm:
        rows = []
        for item in arm["rank_order"]:
            path = item.split(":")[4] if item.startswith("vgar:") else item.split("::")[0]
            fid = function_id(item)
            rows.append({"path": path, **({"parent_id": fid} if fid else {})})
        return rows
    return [{"path": r["path"], **({"parent_id": r["function_id"]} if r.get("function_id") else {})} for r in arm["ranked"]]


def main() -> None:
    manifest, rt1, history, tasks_dir, out = (Path(a) for a in sys.argv[1:6])
    tasks = json.loads(manifest.read_text())["tasks"]
    report = {"tasks": [], "validation_mismatches": []}
    for task in tasks:
        iid = task["instance_id"]
        r1 = json.loads((tasks_dir / f"{iid}.json").read_text())
        gold = r1["gold"]
        clone = history / task["repo"].replace("/", "__")
        patch = (rt1 / task["gold_patch_path"]).read_text(encoding="utf-8")
        classes: dict[str, str] = {}
        kept_files = set()
        for change in parse_patch(patch):
            path = change["old_path"]
            if path not in gold["gold_files"]:
                continue
            raw = subprocess.run(["git", "-C", str(clone), "show", f"{r1['base_commit']}:{path}"],
                                 capture_output=True, check=True).stdout
            before = decode_source(raw)
            after = patched_source(before, change["hunks"])
            ids = [g for g in gold["gold_functions"] if g.split("::", 1)[0] == path]
            file_classes, module_changed = classify(path, before, after, ids)
            classes.update(file_classes)
            if module_changed or any(c == "behaviour" for c in file_classes.values()) or not ids:
                kept_files.add(path)   # a file with no gold function changed only module-level code: keep
        clean = {**gold, "gold_functions": sorted(g for g in gold["gold_functions"] if classes.get(g) == "behaviour"),
                 "gold_files": sorted(kept_files)}
        row = {"instance_id": iid, "multi_file": task["is_multi_file"], "classes": classes,
               "orig_functions": len(gold["gold_functions"]), "clean_functions": len(clean["gold_functions"]),
               "orig_files": len(gold["gold_files"]), "clean_files": len(clean["gold_files"]),
               "function_labels_complete": gold.get("function_labels_complete", True), "arms": {}}
        for name in GRAPH_ARMS + TEXT_ARMS:
            arm = r1["arms"].get(name)
            if arm is None:
                continue
            rows = rows_for(arm)
            before_m, after_m = evaluate_ranking(rows, gold, KS), evaluate_ranking(rows, clean, KS)
            stored = arm["metrics"]
            checked = [k for k in ("function_recall@5", "file_recall@5") + (("function_mrr",) if "rank_order" in arm else ())
                       if k in stored]
            bad = [k for k in checked if stored[k] is not None and abs((before_m[k] or 0) - stored[k]) > 1e-9]
            if bad:
                report["validation_mismatches"].append({"task": iid, "arm": name, "keys": bad,
                                                        "stored": {k: stored[k] for k in bad},
                                                        "recomputed": {k: before_m[k] for k in bad}})
            row["arms"][name] = {"orig": before_m, "clean": after_m}
        report["tasks"].append(row)
    counts = Counter(c for t in report["tasks"] for c in t["classes"].values())
    report["summary"] = {"tasks": len(report["tasks"]), "gold_function_classes": dict(counts),
                         "tasks_with_dropped_function": sum(t["clean_functions"] < t["orig_functions"] for t in report["tasks"]),
                         "tasks_with_dropped_file": sum(t["clean_files"] < t["orig_files"] for t in report["tasks"]),
                         "tasks_left_without_function": sum(t["orig_functions"] > 0 and t["clean_functions"] == 0
                                                            for t in report["tasks"]),
                         "validation_mismatch_count": len(report["validation_mismatches"])}
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(json.dumps(report["summary"], indent=1))


if __name__ == "__main__":
    main()
