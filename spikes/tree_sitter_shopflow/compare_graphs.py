"""Build ShopFlow twice with PythonGraphBuilder: tree-sitter-python only vs + tree-sitter-graph (pipeline rules).

Writes compare_B.md (counts by type, what TSG added) and compare_B.json (added node/edge ids).
Usage: python compare_graphs.py <repo> <tree-sitter-graph.exe> <tree-sitter dir with config.json> [output name]
"""
import json
import sys
import time
from collections import Counter
from pathlib import Path

from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.tsg_extractor import TsgConfig

repo, exe, tsdir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3])
out = Path(__file__).parent
name = sys.argv[4] if len(sys.argv) > 4 else "compare_B"


def build(tsg):
    builder = PythonGraphBuilder(repo_key=repo.name, repository_revision="local", source_roots=(".",), tsg=tsg)
    started = time.perf_counter()
    doc = builder.build(repo)
    return doc, time.perf_counter() - started, builder.tsg_report


plain, t_plain, _ = build(None)
withtsg, t_tsg, tsg_report = build(TsgConfig(executable=exe, tree_sitter_dir=tsdir))
assert tsg_report and tsg_report["status"] == "ready", tsg_report

edge_key = lambda e: (e["type"], e["source_id"], e["target_id"])
plain_nodes, tsg_nodes = {n["id"]: n for n in plain["nodes"]}, {n["id"]: n for n in withtsg["nodes"]}
plain_edges, tsg_edges = {edge_key(e) for e in plain["edges"]}, {edge_key(e) for e in withtsg["edges"]}
added_nodes = [tsg_nodes[i] for i in tsg_nodes.keys() - plain_nodes.keys()]
added_edges = sorted(tsg_edges - plain_edges)
lost_nodes, lost_edges = plain_nodes.keys() - tsg_nodes.keys(), plain_edges - tsg_edges

nt_a, nt_b = Counter(n["type"] for n in plain["nodes"]), Counter(n["type"] for n in withtsg["nodes"])
et_a, et_b = Counter(e["type"] for e in plain["edges"]), Counter(e["type"] for e in withtsg["edges"])
rows = lambda a, b: [f"| {k} | {a[k]} | {b[k]} | {b[k] - a[k]:+d} |" for k in sorted(a | b, key=lambda k: -b[k])]
lines = [f"# {repo.name}: tree-sitter-python vs + tree-sitter-graph", "",
         f"Repo `{repo}`. Both builds: static resolver, no SCIP/LSP.", "",
         "| | tree-sitter-python | + tree-sitter-graph |", "|---|---|---|",
         f"| Nodes | {len(plain['nodes'])} | {len(withtsg['nodes'])} |",
         f"| Edges | {len(plain['edges'])} | {len(withtsg['edges'])} |",
         f"| Build time (s) | {t_plain:.2f} | {t_tsg:.2f} |",
         f"| Nodes/edges lost by adding TSG | | {len(lost_nodes)} / {len(lost_edges)} |", "",
         "## Nodes by type", "", "| Type | ts-python | + TSG | diff |", "|---|---|---|---|", *rows(nt_a, nt_b), "",
         "## Edges by type", "", "| Type | ts-python | + TSG | diff |", "|---|---|---|---|", *rows(et_a, et_b), "",
         "## TSG report", "", "```json", json.dumps(tsg_report, indent=1, ensure_ascii=False), "```", "",
         "## Examples of added nodes", "",
         *[f"- {n['type']} `{n['qualified_name']}` ({n['path']}:{(n.get('range') or {}).get('start_line')})"
           for n in sorted(added_nodes, key=lambda n: (n["type"], n["qualified_name"]))[:40]]]
(out / f"{name}.md").write_text("\n".join(lines), encoding="utf-8")
(out / f"{name}.json").write_text(json.dumps({
    "added_nodes": [{k: n[k] for k in ("id", "type", "qualified_name", "path")} for n in added_nodes],
    "added_edges": [list(e) for e in added_edges],
    "lost_nodes": sorted(lost_nodes), "lost_edges": sorted(map(list, lost_edges))}, indent=1), encoding="utf-8")
print(f"plain {len(plain['nodes'])}/{len(plain['edges'])}  +tsg {len(withtsg['nodes'])}/{len(withtsg['edges'])}  "
      f"lost {len(lost_nodes)}/{len(lost_edges)}")
