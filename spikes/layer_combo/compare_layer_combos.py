"""Compare the four layer combinations of the full build: none, TSG, SCIP, TSG+SCIP.

Checks that TSG+SCIP equals SCIP plus what TSG adds over the static build (minus what TSG removes), and times
each combination. Builds go through ``PythonGraphBuilder(**layer_configs(env).builder_kwargs())``, the same call the
graph server makes for a full build (live_build.py ``_compute``). LSP stays off.

Usage: python spikes/layer_combo/compare_layer_combos.py OUT_DIR NAME=REPO_ROOT [NAME=REPO_ROOT ...] [--reps 6]
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import Counter
from pathlib import Path

from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.layer_config import SCIP_RUNTIME, layer_configs

TSG_ENV = {"VGAR_TSG_EXECUTABLE": r"D:\tools\tsg\bin\tree-sitter-graph.exe",
           "VGAR_TSG_TREE_SITTER_DIR": r"D:\tools\tsg\tsdir"}
SCIP_ENV = {"VGAR_SCIP_ENTRY": str(SCIP_RUNTIME.resolve()), "VGAR_NODE": r"C:\Program Files\nodejs\node.exe"}
CONFIGS = {"none": {}, "tsg": TSG_ENV, "scip": SCIP_ENV, "tsg+scip": {**TSG_ENV, **SCIP_ENV}}


def build(root: Path, env: dict[str, str], work: Path) -> tuple[dict, float]:
    layers = layer_configs({**env, "VGAR_GRAPH_DATABASE": str(work / "graph.db")})   # SCIP runs go under work/
    builder = PythonGraphBuilder(repo_key=root.name, repository_revision="layer-combo", **layers.builder_kwargs())
    start = time.perf_counter()
    document = builder.build(root)
    return document, time.perf_counter() - start


def edge_key(edge: dict) -> tuple[str, str, str]:
    return edge["type"], edge["source_id"], edge["target_id"]


def edge_attrs(edge: dict) -> tuple:
    return edge["resolution"], edge["confidence"], edge["provenance"]["source_tool"], edge["provenance"]["rule_id"]


def node_attrs(node: dict) -> str:
    return json.dumps({k: v for k, v in node.items() if k != "graph_version"}, sort_keys=True)


def index(document: dict) -> tuple[dict, dict, int]:
    edges: dict[tuple, dict] = {}
    for edge in document["edges"]:
        edges.setdefault(edge_key(edge), edge)
    duplicates = len(document["edges"]) - len(edges)
    return {n["id"]: n for n in document["nodes"]}, edges, duplicates


def layer_state(document: dict) -> dict:
    stats = document["statistics"]
    resolver, tsg = stats.get("resolver") or {}, stats.get("tsg") or {}
    return {"resolver": resolver.get("active"), "resolver_status": resolver.get("status"),
            "scip_call_count": resolver.get("scip_call_count"), "static_call_count": resolver.get("static_call_count"),
            "tsg_status": tsg.get("status"), "tsg_failed_files": len(tsg.get("failed_files") or [])}


def compose(docs: dict[str, dict]) -> dict:
    """Expected TC = C + (T - S) - (S - T), for nodes and edges; report missing, extra and attribute drift."""
    (sn, se, _), (tn, te, _), (cn, ce, _), (xn, xe, _) = (index(docs[k]) for k in ("none", "tsg", "scip", "tsg+scip"))
    result = {}
    for kind, s, t, c, x, attrs in (("nodes", sn, tn, cn, xn, node_attrs), ("edges", se, te, ce, xe, edge_attrs)):
        tsg_added, tsg_removed = t.keys() - s.keys(), s.keys() - t.keys()
        expected = (c.keys() | tsg_added) - tsg_removed
        missing, extra = expected - x.keys(), x.keys() - expected
        # attribute drift: the edge/node is where expected, but its attributes differ from its expected source
        drift = [k for k in expected & x.keys() if attrs(x[k]) != attrs(c[k] if k in c else t[k])]
        result[kind] = {
            "none": len(s), "tsg": len(t), "scip": len(c), "tsg+scip": len(x),
            "tsg_added_over_none": len(tsg_added), "tsg_removed_from_none": len(tsg_removed),
            "scip_added_over_none": len(c.keys() - s.keys()), "scip_removed_from_none": len(s.keys() - c.keys()),
            "expected": len(expected), "missing": len(missing), "extra": len(extra), "attribute_drift": len(drift),
            "missing_by_type": dict(Counter(_type(k, s, t, c) for k in missing)),
            "extra_by_type": dict(Counter(_type(k, x, x, x) for k in extra)),
            "drift_by_type": dict(Counter(_type(k, x, x, x) for k in drift)),
            "missing_sample": [list(k) if isinstance(k, tuple) else k for k in sorted(missing)[:10]],
            "extra_sample": [list(k) if isinstance(k, tuple) else k for k in sorted(extra)[:10]],
            "drift_sample": [{"key": list(k) if isinstance(k, tuple) else k,
                              "expected": str(attrs(c[k] if k in c else t[k]))[:300], "got": str(attrs(x[k]))[:300]}
                             for k in sorted(drift)[:5]],
        }
    result["duplicate_edge_keys"] = {name: index(doc)[2] for name, doc in docs.items()}
    return result


def _type(key, *maps) -> str:
    if isinstance(key, tuple):
        return key[0]
    for m in maps:
        if key in m:
            return m[key]["type"]
    return "?"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("repos", nargs="+")
    parser.add_argument("--reps", type=int, default=6)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    report = {}
    for spec in args.repos:
        name, root = spec.split("=", 1)
        root = Path(root).resolve()
        times: dict[str, list[float]] = {c: [] for c in CONFIGS}
        versions: dict[str, set[str]] = {c: set() for c in CONFIGS}
        docs: dict[str, dict] = {}
        for rep in range(args.reps):   # round-robin so drift on the machine spreads over all configs
            for config, env in CONFIGS.items():
                document, seconds = build(root, env, args.out / "work" / name / config.replace("+", "_"))
                times[config].append(seconds)
                versions[config].add(document["graph_version"])
                docs.setdefault(config, document)
                print(f"{name} rep {rep} {config}: {seconds:.2f} s", flush=True)
        timed = {c: t[1:] if len(t) > 1 else t for c, t in times.items()}   # first round = warm-up
        report[name] = {
            "root": str(root),
            "python_files": sum(1 for _ in root.rglob("*.py")),
            "layers": {c: layer_state(d) for c, d in docs.items()},
            "deterministic": {c: len(v) == 1 for c, v in versions.items()},
            "seconds": {c: {"median": statistics.median(t), "min": min(t), "max": max(t), "runs": t,
                            "warmup": times[c][0]} for c, t in timed.items()},
            "composition": compose(docs),
        }
        (args.out / "layer_combos.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({n: {"seconds": {c: round(v["median"], 2) for c, v in r["seconds"].items()},
                          "layers": r["layers"], "deterministic": r["deterministic"],
                          "edges": {k: r["composition"]["edges"][k] for k in ("expected", "missing", "extra",
                                                                               "attribute_drift")},
                          "nodes": {k: r["composition"]["nodes"][k] for k in ("expected", "missing", "extra",
                                                                               "attribute_drift")}}
                      for n, r in report.items()}, indent=2))


if __name__ == "__main__":
    main()
