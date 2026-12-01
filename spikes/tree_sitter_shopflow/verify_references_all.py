"""Precision and recall of all REFERENCES edges (function -> GlobalVariable / Field) with Python's ast.

Precision: every edge whose target is a GlobalVariable or Field is checked against the source code.
  global, same file   : the def reads X, or writes it under ``global X``; X is not a local of the def
  imported, other file: the file imports X from the target module at module scope and the def reads it
  field               : a method of the target's class uses ``<first param>.attr``
Recall: the same rules are run over every def in the repo against the GlobalVariable / Field nodes the
build created; a hit with no edge is a miss. ``m.X`` / ``pkg.m.X`` counts when the prefix is a repo module
bound by a module-level import (``from pkg import m``, ``import pkg.m [as m]``).
Nested defs, lambdas and comprehensions belong to their outer def, as in variable_refs.py.
Usage: python verify_references_all.py <repo> <compare json with added_nodes and added_edges>
"""
import ast
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

repo, report = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def split_id(node_id):
    _, _, _, kind, rest = node_id.split(":", 4)
    path, qualified = rest.split(":", 1)
    return kind, path, qualified


def module_name(path):
    parts = Path(path).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def own_scope(nodes):
    stack = list(nodes)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def params(func):
    a = func.args
    return {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs} | {x.arg for x in (a.vararg, a.kwarg) if x}


def global_uses(func):
    """{name: {"read", "write"}} for module globals the def (with its nested scopes) reads or writes."""
    declared = {n for s in own_scope(func.body) if isinstance(s, ast.Global) for n in s.names}
    stored = {n.id for n in own_scope(func.body) if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del))}
    stored |= {s.name for s in own_scope(func.body) if isinstance(s, (*DEFS, ast.ClassDef))}
    stored |= {(a.asname or a.name).split(".")[0] for s in own_scope(func.body)
               if isinstance(s, (ast.Import, ast.ImportFrom)) for a in s.names}
    local = (params(func) | stored) - declared
    uses = defaultdict(set)
    for node in own_scope(func.body):
        if isinstance(node, ast.Name) and node.id not in local:
            uses[node.id].add("read" if isinstance(node.ctx, ast.Load) else "write")
        elif isinstance(node, SCOPES) and node is not func:  # nested scope: its own locals shadow
            inner = node if isinstance(node, DEFS) else None
            if inner is not None:  # decorators and defaults run in the outer scope
                for expr in [*inner.decorator_list, *inner.args.defaults, *inner.args.kw_defaults]:
                    for m in ast.walk(expr) if expr is not None else ():
                        if isinstance(m, ast.Name) and m.id not in local:
                            uses[m.id].add("read")
                for name, kinds in global_uses(inner).items():
                    if name not in local:
                        uses[name] |= kinds
            elif isinstance(node, ast.ClassDef):  # class body names and its methods' globals (symtable children)
                for name, kinds in class_uses(node).items():
                    if name not in local:
                        uses[name] |= kinds
            elif isinstance(node, ast.Lambda):
                shadow = {x.arg for x in node.args.args}
                for n in ast.walk(node.body):
                    if isinstance(n, ast.Name) and n.id not in local | shadow:
                        uses[n.id].add("read")
    return uses


def class_uses(node):
    """Globals read by a nested class: bases/decorators, its body, its methods and nested classes."""
    uses = defaultdict(set)
    class_local = {n.id for n in own_scope(node.body) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} | \
                  {s.name for s in node.body if isinstance(s, (*DEFS, ast.ClassDef))}
    for n in [*node.bases, *node.keywords, *node.decorator_list]:
        for m in ast.walk(n):
            if isinstance(m, ast.Name):
                uses[m.id].add("read")
    for n in own_scope(node.body):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in class_local:
            uses[n.id].add("read")
        elif isinstance(n, DEFS):
            for name, kinds in global_uses(n).items():
                uses[name] |= kinds
        elif isinstance(n, ast.ClassDef):
            for name, kinds in class_uses(n).items():
                uses[name] |= kinds
    return uses


def field_uses(func):
    if not func.args.args:
        return set()
    receiver = func.args.args[0].arg
    return {n.attr for n in ast.walk(func) if isinstance(n, ast.Attribute)
            and isinstance(n.value, ast.Name) and n.value.id == receiver}


def module_imports(tree, path):
    """from-imports at module scope: {local name: (module, name)}; plain imports: {local name: module}."""
    package = module_name(path).split(".")
    if not path.endswith("__init__.py"):
        package = package[:-1]
    froms, plain = {}, {}
    for stmt in own_scope(tree.body):
        if isinstance(stmt, ast.ImportFrom):
            base = package[:len(package) - stmt.level + 1] if stmt.level else []
            source = ".".join(base + ([stmt.module] if stmt.module else []))
            froms.update({a.asname or a.name: (source, a.name) for a in stmt.names if a.name != "*"})
        elif isinstance(stmt, ast.Import):
            for a in stmt.names:  # import a.b binds a; import a.b as m binds m -> a.b
                plain[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
    return froms, plain


def module_attr_targets(func, binds, global_names, modules):
    """``m.X`` / ``pkg.m.X`` in the def whose dotted prefix is a repo module bound by a module-level import."""
    for node in ast.walk(func):
        if not isinstance(node, ast.Attribute):
            continue
        parts, root = [], node.value
        while isinstance(root, ast.Attribute):
            parts.append(root.attr)
            root = root.value
        if isinstance(root, ast.Name) and root.id in binds and root.id in global_names:
            prefix = ".".join([binds[root.id], *reversed(parts)])
            if prefix in modules:
                yield f"{prefix}.{node.attr}", "read" if isinstance(node.ctx, ast.Load) else "write"


def defs_in(tree, prefix, cls=None):
    """(qualified name, def node, owning class qualified name or None) for top-level defs and (nested) methods."""
    for node in tree.body:
        if isinstance(node, DEFS):
            yield f"{prefix}.{node.name}", node, cls
        elif isinstance(node, ast.ClassDef):
            yield from defs_in(node, f"{prefix}.{node.name}", f"{prefix}.{node.name}")


variables = {n["qualified_name"]: n for n in report["added_nodes"] if n["type"] in {"GlobalVariable", "Field"}}
edges = set()
for edge_type, source, target in report["added_edges"]:
    if edge_type == "REFERENCES" and ":python:" in source and target.split(":")[3] in {"globalvariable", "field"}:
        _, s_path, s_qn = split_id(source)
        edges.add((s_path, s_qn.removesuffix(".setter").removesuffix(".deleter"), split_id(target)[2]))

expected = {}
all_paths = sorted({p.relative_to(repo).as_posix() for p in repo.rglob("*.py")})
modules = {module_name(p) for p in all_paths}
for path in all_paths:
    try:
        tree = ast.parse((repo / path).read_bytes())
    except (SyntaxError, ValueError):
        continue
    mod = module_name(path)
    froms, plain = module_imports(tree, path)
    for qn, func, cls in defs_in(tree, mod):
        for name, kinds in global_uses(func).items():
            if name in froms and kinds & {"read"}:
                target = ".".join(froms[name])
                kind = "imported"
            else:
                target, kind = f"{mod}.{name}", "global"
            if target in variables and variables[target]["type"] == "GlobalVariable":
                if kind == "imported" or "read" in kinds or "write" in kinds:
                    expected[(path, qn, target)] = kind
        if cls:
            for attr in field_uses(func):
                if f"{cls}.{attr}" in variables:
                    expected[(path, qn, f"{cls}.{attr}")] = "field"
        binds = {**plain, **{local: f"{source}.{name}" if source else name for local, (source, name) in froms.items()}}
        for target, _ in module_attr_targets(func, binds, set(global_uses(func)), modules):
            if target in variables and variables[target]["type"] == "GlobalVariable":
                expected.setdefault((path, qn, target), "module")


def where(key):
    return "cross-file" if variables[key[2]]["path"] != key[0] else "same-file"


wrong = edges - expected.keys()
missed = expected.keys() - edges
print(f"REFERENCES to GlobalVariable/Field: {len(edges)} edges, {len(expected)} expected by the ast rules")
for scope in ("same-file", "cross-file"):
    e = [k for k in edges if where(k) == scope]
    w = [k for k in wrong if where(k) == scope]
    m = [k for k in missed if where(k) == scope]
    x = [k for k in expected if where(k) == scope]
    print(f"  {scope:10s} edges {len(e):6d}  not confirmed {len(w):5d} (precision {1 - len(w) / max(len(e), 1):.3f})"
          f"  expected {len(x):6d}  missed {len(m):5d} (recall {1 - len(m) / max(len(x), 1):.3f})")
print(f"  by kind, missed: {Counter(expected[k] for k in missed)}")


def miss_cause(key):
    """Why the builder has no edge: a relative import, or an import not at the top of the module body."""
    path, _, target = key
    if expected[key] != "imported":
        return expected[key]
    tree = ast.parse((repo / path).read_bytes())
    name = target.rsplit(".", 1)[1]
    for stmt in own_scope(tree.body):
        if isinstance(stmt, ast.ImportFrom) and any(a.name == name for a in stmt.names):
            return ("relative import" if stmt.level else "absolute import") + \
                   ("" if stmt in tree.body else " inside if/try at module level")
    return "unknown"


print(f"  missed by cause: {Counter(map(miss_cause, missed))}")
print(f"  expected by kind: {Counter(expected.values())}")
random.seed(7)
for title, items in (("not confirmed", wrong), ("missed", missed)):
    print(f"\n{title}, 8 random:")
    for k in random.sample(sorted(items), min(8, len(items))):
        print(f"  [{where(k)}] {k[1]} -> {k[2]}  ({k[0]})")
