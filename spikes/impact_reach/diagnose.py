"""Why graph impact misses F2P tests (I1): for each F2P test of a task, find its call path to the changed nodes.

Graph is built like ``evaluate_task`` (baseline layers). Reverse walk from the changed nodes over call-like edges:
  ok      = CALLS or TESTS with confidence >= 0.6 (what ``compute_impact`` follows)
  low     = CALLS with confidence < 0.6
  may     = MAY_CALL (never followed by ``compute_impact``)
Per test: hops on ok-only edges, and the path with the fewest non-ok edges (then fewest hops), up to 4 hops.
Also lists the test's call sites that have no CALLS/MAY_CALL edge at all.

Usage (WSL): python spikes/impact_reach/diagnose.py <instance_id> [--data-root ~/w10]
             [--parquet ~/w9/dataset/test-00000-of-00001.parquet]
"""
from __future__ import annotations

import argparse
import heapq
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from vgar.evaluation.gold_impact import _list, filter_patch, match_tests, parse_f2p, patch_files, _under  # noqa: E402
from vgar.graph.builder import PythonGraphBuilder  # noqa: E402
from vgar.graph.impact import analyze_patch_impact  # noqa: E402
from vgar.repair.patch import PatchPolicy  # noqa: E402

MAX_HOPS = 4


def classify(edge: dict) -> str:
    if edge["type"] == "MAY_CALL":
        return "may"
    return "ok" if edge["confidence"] >= 0.6 else "low"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task")
    parser.add_argument("--data-root", type=Path, default=Path.home() / "w10")
    parser.add_argument("--parquet", type=Path, default=Path.home() / "w9/dataset/test-00000-of-00001.parquet")
    args = parser.parse_args()
    import pyarrow.parquet as pq

    row = next(r for r in pq.read_table(args.parquet).to_pylist() if r["instance_id"] == args.task)
    roots = json.loads((ROOT / "configs/m3/w10_dev/tasks" / f"{args.task}.json").read_text(encoding="utf-8"))["source_roots"]
    checkout = args.data_root / "repositories" / args.task
    document = PythonGraphBuilder(repo_key=args.task, repository_revision="base").build(checkout)
    nodes = {n["id"]: n for n in document["nodes"]}
    files = {n["path"] for n in document["nodes"] if n["type"] == "File"}
    diff, _ = filter_patch(row["patch"], {p for p in files if _under(p, roots)})
    changed_files = patch_files(diff)
    policy = PatchPolicy(tuple(sorted({p for p in files if _under(p, roots)})), (), max_bytes=len(diff.encode()) + 1,
                         max_files=len(changed_files), max_changed_lines=len(diff.splitlines()))
    report = analyze_patch_impact(diff, document, checkout, patch_policy=policy)
    seeds = {c.node_id for c in report.changed}
    region = {i.node_id for i in report.impacted.items}

    test_nodes = [n for n in document["nodes"] if n["type"] == "Test"]
    keys = [k for k in (parse_f2p(r) for r in _list(row["FAIL_TO_PASS"])) if k]
    f2p = sorted(set().union(*match_tests(keys, test_nodes, set(patch_files(row["test_patch"]))).values()) or [])

    parent, rev, has_edge = {}, defaultdict(list), set()
    for e in document["edges"]:
        if e["type"] == "CONTAINS":
            parent[e["target_id"]] = e["source_id"]
    for e in document["edges"]:
        if e["type"] in ("CALLS", "MAY_CALL") and nodes[e["source_id"]]["type"] == "CallSite":
            has_edge.add(e["source_id"])
            caller = parent.get(e["source_id"])
            if caller and nodes[caller]["type"] in ("Function", "Method", "Test"):
                rev[e["target_id"]].append((caller, classify(e), e["type"], round(e["confidence"], 2)))
        elif e["type"] == "TESTS":
            rev[e["target_id"]].append((e["source_id"], classify(e), "TESTS", round(e["confidence"], 2)))

    # Dijkstra on (non-ok edges, hops); remember the edge used to reach each node.
    best, via, heap = {}, {}, [(0, 0, s) for s in seeds]
    for s in seeds:
        best[s] = (0, 0)
    while heap:
        bad, hops, node = heapq.heappop(heap)
        if best.get(node) != (bad, hops) or hops == MAX_HOPS:
            continue
        for caller, cls, etype, conf in rev[node]:
            cand = (bad + (cls != "ok"), hops + 1)
            if caller not in best or cand < best[caller]:
                best[caller], via[caller] = cand, (node, cls, etype, conf)
                heapq.heappush(heap, (*cand, caller))

    print(f"task {args.task}: seeds {len(seeds)} {[nodes[s]['type'] + ':' + nodes[s]['qualified_name'] for s in sorted(seeds)][:6]}")
    print(f"impact status {report.impacted.status}, region {len(region)} nodes, F2P tests matched {len(f2p)}")
    summary = defaultdict(int)
    for t in f2p:
        name = nodes[t]["qualified_name"]
        if t not in best:
            sites = [nodes[c] for c, p in parent.items() if p == t and nodes[c]["type"] == "CallSite"]
            missing = [s.get("properties", {}).get("callee_text") or s["name"] for s in sites if s["id"] not in has_edge]
            print(f"  NOT REACHED within {MAX_HOPS} hops: {name}; call sites {len(sites)}, without edge {len(missing)}: {missing[:8]}")
            summary["not_reached"] += 1
            continue
        bad, hops = best[t]
        path, node = [], t
        while node in via:
            prev, cls, etype, conf = via[node]
            path.append(f"{nodes[node]['qualified_name'].rsplit('.', 2)[-1] if node != t else 'TEST'} -{etype}[{conf}]({cls})-> ")
            node = prev
        path.append(nodes[node]["qualified_name"])
        kinds = sorted({via_step[1] for via_step in _steps(t, via)})
        summary["reached_ok_only" if bad == 0 else "needs_" + "+".join(k for k in kinds if k != "ok")] += 1
        print(f"  {'IN REGION' if t in region else 'missed'} {name}: non-ok edges {bad}, hops {hops}: {''.join(path)}")
    print("summary:", dict(summary))


def _steps(node, via):
    while node in via:
        yield via[node]
        node = via[node][0]


if __name__ == "__main__":
    main()
