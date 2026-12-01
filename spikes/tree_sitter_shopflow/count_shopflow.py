"""Show how tree-sitter turns ShopFlow into graph nodes/edges.

Step 1: raw tree-sitter CST per file (node counts by syntax type).
Step 2: VGAR PythonGraphBuilder (tree-sitter + static resolver, no SCIP/LSP/TSG) -> graph nodes/edges by type.
Writes report.md + graph.json next to this script.
Usage: .venv/Scripts/python spikes/tree_sitter_shopflow/count_shopflow.py D:/kltn/shopflow-clean/shopflow
"""
import json
import sys
from collections import Counter
from pathlib import Path

import tree_sitter_python
from tree_sitter import Language, Parser

from vgar.graph.builder import PythonGraphBuilder

repo = Path(sys.argv[1]).resolve()
out = Path(__file__).parent
files = sorted(p for p in repo.rglob("*.py") if not {".git", ".venv", "node_modules"} & set(p.parts))

# Step 1: raw CST
parser = Parser(Language(tree_sitter_python.language()))
lines = ["# tree-sitter on ShopFlow", "", f"Repo: `{repo}`, {len(files)} .py files", "",
         "## Step 1: tree-sitter CST (syntax tree, before any graph)", "",
         "| File | CST nodes | named | def | class | call | import |", "|---|---|---|---|---|---|---|"]
cst_total = Counter()
for path in files:
    tree = parser.parse(path.read_bytes())
    kinds, named, stack = Counter(), 0, [tree.root_node]
    while stack:
        node = stack.pop()
        kinds[node.type] += 1
        named += node.is_named
        stack.extend(node.children)
    cst_total += kinds
    lines.append(f"| {path.relative_to(repo).as_posix()} | {sum(kinds.values())} | {named} | "
                 f"{kinds['function_definition']} | {kinds['class_definition']} | {kinds['call']} | "
                 f"{kinds['import_statement'] + kinds['import_from_statement']} |")
lines += ["", f"**Total CST nodes: {sum(cst_total.values())}**", ""]

# Step 2: VGAR graph built from those trees
roots = tuple(p.name for p in repo.iterdir() if p.is_dir() and (p / "__init__.py").exists()) or ("src",)
graph = PythonGraphBuilder(repo_key="shopflow", repository_revision="local", source_roots=roots).build(repo)
node_types = Counter(n["type"] for n in graph["nodes"])
edge_types = Counter(e["type"] for e in graph["edges"])
assert sum(node_types.values()) == len(graph["nodes"]) and sum(edge_types.values()) == len(graph["edges"])
lines += ["## Step 2: VGAR graph (PythonGraphBuilder, static resolver)", "",
          f"**Nodes: {len(graph['nodes'])}  Edges: {len(graph['edges'])}**", "",
          "| Node type | count |", "|---|---|", *[f"| {k} | {v} |" for k, v in node_types.most_common()], "",
          "| Edge type | count |", "|---|---|", *[f"| {k} | {v} |" for k, v in edge_types.most_common()], ""]
(out / "report.md").write_text("\n".join(lines), encoding="utf-8")
(out / "graph.json").write_text(json.dumps(graph, indent=1, ensure_ascii=False), encoding="utf-8")
print(f"nodes={len(graph['nodes'])} edges={len(graph['edges'])} -> {out / 'report.md'}")
