"""Re-run spike comparison (A) with the pipeline rules src/vgar/graph/tsg/python.tsg.

Loads TSG facts through tsg_extractor.run_file (same loader as the build), reuses compare.py's builder side
and diff, writes compare_A_src/report.json in compare.py's format so ast_check.py can read it.
Usage: python compare_A_src.py <repo> <tree-sitter-graph.exe> <tree-sitter dir>
"""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tree_sitter_graph"))
from compare import builder_facts, diff, edge_key, node_key  # noqa: E402

from vgar.graph.builder import discover_python_files  # noqa: E402
from vgar.graph.tsg_extractor import DEFAULT_RULES, TsgConfig, run_file  # noqa: E402

repo, out = Path(sys.argv[1]).resolve(), Path(__file__).parent / "compare_A_src"
config = TsgConfig(executable=Path(sys.argv[2]), tree_sitter_dir=Path(sys.argv[3]))
print(f"rules: {DEFAULT_RULES}")

t_nodes, t_edges = [], []
for file in discover_python_files(repo):
    rel = file.relative_to(repo).as_posix()
    facts = run_file(config, repo, rel)
    nodes = {i: {**a, "path": rel} for i, a in facts.nodes.items()}
    # Same filter as builder._merge_tsg_facts: drop Discard, @overload stubs and what they own.
    excluded = {i for i, a in nodes.items() if a.get("type") in {None, "Discard"} or a.get("overload")}
    excluded |= {t for s, t, k in facts.edges if s in excluded and k in {"HAS_CALLSITE", "CONTAINS"}
                 and nodes[t].get("type") in {"CallSite", "Field"}}
    t_nodes += [a for i, a in nodes.items() if i not in excluded]
    t_edges += [(nodes[s], nodes[t], k) for s, t, k in facts.edges if s not in excluded and t not in excluded]

b_nodes, b_edges = builder_facts(repo)
report = {}
for kind in ("Class", "Function", "Method", "CallSite"):
    report[kind] = diff(kind, Counter(node_key(n) for n in t_nodes if n["type"] == kind),
                        Counter(node_key(n) for n in b_nodes if n["type"] == kind))
for kind in ("HAS_METHOD", "HAS_CALLSITE"):
    report[kind] = diff(kind, Counter(edge_key(e) for e in t_edges if e[2] == kind),
                        Counter(edge_key(e) for e in b_edges if e[2] == kind))
for kind in ("GlobalVariable", "Field"):
    report[kind] = sorted({node_key(n) for n in t_nodes if n["type"] == kind})
    print(f"{kind:<14} tsg={len(report[kind]):>4} (builder has no such node type)")
out.mkdir(exist_ok=True)
(out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
