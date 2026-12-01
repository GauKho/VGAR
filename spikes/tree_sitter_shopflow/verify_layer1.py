"""Layer-1 audit (tree-sitter + tree-sitter-python builder + tree-sitter-graph), read-only.

Builds the repo twice with tree-sitter-graph on and checks, against Python's ast where it applies:
  1. determinism: both builds give the same nodes (id, type, range, properties, hash) and edges
  2. schema: validate_graph_document passes
  3. tree-sitter-graph report: status ready, no failed files, nothing unmatched
  4. Class / Function / Method / Test nodes = ast classes and defs (qualified name, start line), overloads skipped
  5. CallSite nodes = ast calls inside def bodies (line, byte column)
  6. HAS_METHOD = CONTAINS Class -> def; HAS_CALLSITE = CONTAINS def -> CallSite
  7. Identifier nodes = ast parameters (order, kind, annotation, default), leading self/cls of a method dropped
Usage: python verify_layer1.py <repo> <tree-sitter-graph.exe> <tree-sitter dir>
"""
import ast
import json
import sys
import time
from collections import Counter
from pathlib import Path

from vgar.contracts.schema import validate_graph_document
from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.tsg_extractor import TsgConfig

repo, exe, tsdir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3])
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
problems = Counter()


def report(title, ok, detail=""):
    print(f"  [{'OK ' if ok else 'BAD'}] {title}{(': ' + detail) if detail else ''}")
    problems[title] += 0 if ok else 1


def build():
    builder = PythonGraphBuilder(repo_key=repo.name, repository_revision="local", source_roots=(".",),
                                 tsg=TsgConfig(executable=exe, tree_sitter_dir=tsdir))
    started = time.perf_counter()
    return builder.build(repo), time.perf_counter() - started


first, t1 = build()
second, t2 = build()
print(f"{repo.name}: {len(first['nodes'])} nodes, {len(first['edges'])} edges; builds {t1:.1f} s / {t2:.1f} s")

# 1. determinism
def node_key(n):
    return json.dumps({k: n.get(k) for k in ("id", "type", "qualified_name", "range", "properties", "content_hash")},
                      sort_keys=True)


def edge_key(e):
    return json.dumps({k: e.get(k) for k in ("type", "source_id", "target_id", "confidence", "properties")},
                      sort_keys=True)


na, nb = Counter(map(node_key, first["nodes"])), Counter(map(node_key, second["nodes"]))
ea, eb = Counter(map(edge_key, first["edges"])), Counter(map(edge_key, second["edges"]))
report("1 determinism (two builds identical)", na == nb and ea == eb,
       f"node diff {sum(((na - nb) + (nb - na)).values())}, edge diff {sum(((ea - eb) + (eb - ea)).values())}")

# 2. schema
try:
    validate_graph_document(first)
    report("2 schema validation", True)
except Exception as error:  # noqa: BLE001 - reported
    report("2 schema validation", False, str(error)[:300])

# 3. tree-sitter-graph report
tsg = first["statistics"]["tsg"]
report("3 tsg status ready, no failed files, nothing unmatched",
       tsg["status"] == "ready" and not tsg["failed_files"] and not tsg["unmatched"],
       f"status={tsg['status']} failed={tsg['failed_files'][:3]} unmatched={tsg['unmatched']}")

nodes = {n["id"]: n for n in first["nodes"]}
by_type = Counter(n["type"] for n in first["nodes"])


def module_name(path):
    parts = Path(path).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def is_overload(node):
    return any((isinstance(d, ast.Name) and d.id == "overload") or (isinstance(d, ast.Attribute) and d.attr == "overload")
               for d in node.decorator_list)


# 4 / 5 / 7 expected from ast
expected_defs, expected_calls, expected_params = Counter(), Counter(), {}
parse_failed = []
for path in sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*.py")):
    raw = (repo / path).read_bytes()
    try:
        tree = ast.parse(raw)
    except (SyntaxError, ValueError):
        parse_failed.append(path)
        continue
    text = raw.decode("utf-8", "replace")

    def walk(body, prefix, parent_is_class, in_def):
        for node in body:
            if isinstance(node, (ast.If, ast.Try, ast.With, ast.AsyncWith, ast.For, ast.AsyncFor, ast.While)) or (
                    hasattr(ast, "TryStar") and isinstance(node, ast.TryStar)):
                for field in ("body", "orelse", "finalbody"):
                    walk(getattr(node, field, []) or [], prefix, parent_is_class, in_def)
                for handler in getattr(node, "handlers", []) or []:
                    walk(handler.body, prefix, parent_is_class, in_def)
                continue
            if isinstance(node, ast.ClassDef):
                expected_defs[("Class", path, f"{prefix}.{node.name}", node.lineno)] += 1
                walk(node.body, f"{prefix}.{node.name}", True, in_def)
            elif isinstance(node, DEFS):
                if is_overload(node):
                    continue
                qn = f"{prefix}.{node.name}"
                expected_defs[("def", path, qn, node.lineno)] += 1
                a = node.args
                ordered = ([(x, "normal") for x in a.posonlyargs + a.args] + ([(a.vararg, "var_positional")] if a.vararg else [])
                           + [(x, "normal") for x in a.kwonlyargs] + ([(a.kwarg, "var_keyword")] if a.kwarg else []))
                positional = a.posonlyargs + a.args
                with_default = {id(x) for x in positional[len(positional) - len(a.defaults):]} | {
                    id(x) for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}
                params = []
                for position, (arg, kind) in enumerate(ordered):
                    if position == 0 and parent_is_class and arg.arg in {"self", "cls"}:
                        continue
                    annotation = ast.get_source_segment(text, arg.annotation) if arg.annotation else None
                    params.append((arg.arg, position, kind, annotation, id(arg) in with_default))
                expected_params[(path, qn, node.lineno)] = params
                # calls in the body (nested defs/lambdas included), not in decorators/defaults/annotations, and
                # not in the body of a class defined in the def (class-body calls belong to no def; its methods
                # are checked as defs of their own)
                stack = list(node.body)
                while stack:
                    sub = stack.pop()
                    if isinstance(sub, ast.ClassDef):
                        continue
                    if isinstance(sub, ast.Call):  # start and end: chained calls a(x).b() share a start
                        expected_calls[(path, sub.lineno, sub.col_offset, sub.end_lineno, sub.end_col_offset)] += 1
                    stack.extend(ast.iter_child_nodes(sub))
                walk(node.body, qn, False, True)

    walk(tree.body, module_name(path), False, False)

# 4. defs
got_defs = Counter()
for n in first["nodes"]:
    if n["type"] in {"Class", "Function", "Method", "Test"}:
        group = "Class" if n["type"] == "Class" else "def"
        got_defs[(group, n["path"], n["qualified_name"], n["range"]["start_line"])] += 1
extra, missing = got_defs - expected_defs, expected_defs - got_defs
report("4 Class/def nodes = ast", not extra and not missing,
       f"{sum(got_defs.values())} nodes, {sum(expected_defs.values())} in ast, extra {sum(extra.values())}, "
       f"missing {sum(missing.values())}; e.g. extra {list(extra)[:2]} missing {list(missing)[:2]}")

# 5. call sites (dedupe position: a call can be counted by several enclosing defs in the ast walk)
got_calls = Counter((n["path"], n["range"]["start_line"], n["range"]["start_col"], n["range"]["end_line"],
                     n["range"]["end_col"]) for n in first["nodes"] if n["type"] == "CallSite")
exp_calls = Counter(set(expected_calls))
extra, missing = got_calls - exp_calls, exp_calls - got_calls
report("5 CallSite nodes = ast calls in def bodies", not extra and not missing,
       f"{sum(got_calls.values())} nodes, {sum(exp_calls.values())} in ast, extra {sum(extra.values())}, "
       f"missing {sum(missing.values())}; e.g. extra {list(extra)[:3]} missing {list(missing)[:3]}")

# 6. TSG edges vs builder containment
contains = {(e["source_id"], e["target_id"]) for e in first["edges"] if e["type"] == "CONTAINS"}
has_method = {(e["source_id"], e["target_id"]) for e in first["edges"] if e["type"] == "HAS_METHOD"}
has_call = {(e["source_id"], e["target_id"]) for e in first["edges"] if e["type"] == "HAS_CALLSITE"}
exp_method = {(s, t) for s, t in contains if nodes[s]["type"] == "Class" and nodes[t]["type"] in {"Method", "Test", "Function"}}
exp_call = {(s, t) for s, t in contains if nodes[s]["type"] in {"Function", "Method", "Test"} and nodes[t]["type"] == "CallSite"}
report("6a HAS_METHOD = CONTAINS Class->def", has_method == exp_method,
       f"{len(has_method)} vs {len(exp_method)}, extra {len(has_method - exp_method)}, missing {len(exp_method - has_method)}")
report("6b HAS_CALLSITE = CONTAINS def->CallSite", has_call == exp_call,
       f"{len(has_call)} vs {len(exp_call)}, extra {len(has_call - exp_call)}, missing {len(exp_call - has_call)}")

# 7. identifiers
owner_of = {t: s for s, t in contains if nodes[t]["type"] == "Identifier"}
got_params = {}
for n in first["nodes"]:
    if n["type"] == "Identifier":
        owner = nodes[owner_of[n["id"]]]
        key = (owner["path"], owner["qualified_name"], owner["range"]["start_line"])
        p = n["properties"]
        got_params.setdefault(key, []).append((n["name"], p["position"], p["kind"], p["annotation"], p["has_default"]))
got_params = {k: sorted(v, key=lambda x: x[1]) for k, v in got_params.items()}
exp_params = {k: v for k, v in expected_params.items() if v}
wrong = [k for k in exp_params.keys() | got_params.keys() if exp_params.get(k) != got_params.get(k)]
report("7 Identifier nodes = ast parameters", not wrong,
       f"{sum(map(len, got_params.values()))} params in {len(got_params)} defs, {len(wrong)} defs differ" +
       "".join(f"\n        {k[1]}:{k[2]} graph {got_params.get(k)} ast {exp_params.get(k)}" for k in wrong[:3]))

print(f"  files ast could not parse (skipped in 4/5/7): {parse_failed[:5]}{'...' if len(parse_failed) > 5 else ''}"
      f" ({len(parse_failed)})")
print(f"  node types: {dict(by_type.most_common())}")
print(f"  RESULT: {'ALL OK' if not sum(problems.values()) else 'PROBLEMS: ' + ', '.join(k for k, v in problems.items() if v)}")
