"""Check GlobalVariable and Field nodes (tree-sitter-graph) against Python's ast, at two levels.

Rule level (what python.tsg promises):
  GlobalVariable: ``NAME = ...`` / ``NAME: T [= ...]`` at module scope, also inside module-level
         if/try/with/for (first target only)
  Field: ``name [: T] = ...`` / ``name: T`` directly in a class body (first target); ``self.name = ...`` or
         ``cls.name = ...`` (also as an element of a tuple target) in a method of the class, not inside a
         def nested in the method
  For each (owner, name): the node exists, starts at the first such line, and lists every such line.
Python level (what the code binds, reported as gaps with a cause):
  module names bound by assignment anywhere at module scope; class attributes with or without annotation;
  ``<receiver>.name`` assigned in a method for any receiver name, tuple targets and ``+=``.
Usage: python verify_symbols.py <repo> <tree-sitter-graph.exe> <tree-sitter dir>
"""
import ast
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.tsg_extractor import TsgConfig

repo, exe, tsdir = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), Path(sys.argv[3])
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
SCOPES = (*DEFS, ast.ClassDef, ast.Lambda)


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


def names_in(target):
    """Name targets inside a (possibly tuple/starred) assignment target."""
    if isinstance(target, ast.Name):
        yield target
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            yield from names_in(item)
    elif isinstance(target, ast.Starred):
        yield from names_in(target.value)


def attrs_in(target, receiver):
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == receiver:
        yield target
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            yield from attrs_in(item, receiver)
    elif isinstance(target, ast.Starred):
        yield from attrs_in(target.value, receiver)


rule, python = defaultdict(set), defaultdict(dict)  # key (kind, path, qualified) -> lines / {line: cause}


def classes(body, prefix):
    """(qualified name, ClassDef) for classes in a module, class or def body (if/try blocks included);
    a class inside a def is named under the def, as the builder does (``mod.func.Class``)."""
    for node in own_scope(body):
        if isinstance(node, ast.ClassDef):
            yield f"{prefix}.{node.name}", node
            yield from classes(node.body, f"{prefix}.{node.name}")
        elif isinstance(node, DEFS):
            yield from classes(node.body, f"{prefix}.{node.name}")


for path in sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*.py")):
    try:
        tree = ast.parse((repo / path).read_bytes())
    except (SyntaxError, ValueError):
        continue
    mod = module_name(path)
    for stmt in own_scope(tree.body):  # rule: module scope (if/try/with/for included), first target
        if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
            rule[("GlobalVariable", path, f"{mod}.{stmt.targets[0].id}")].add(stmt.lineno)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            rule[("GlobalVariable", path, f"{mod}.{stmt.target.id}")].add(stmt.lineno)
    for node in own_scope(tree.body):  # python level
        direct = node in tree.body
        if isinstance(node, ast.Assign):
            for index, target in enumerate(node.targets):
                for name in names_in(target):
                    cause = ("tuple target" if not isinstance(target, ast.Name) else "chained target" if index
                             else None if direct else "inside if/try/with/for")
                    python[("GlobalVariable", path, f"{mod}.{name.id}")].setdefault(node.lineno, cause)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            cause = "augmented (+=)" if isinstance(node, ast.AugAssign) else None if direct else "inside if/try/with/for"
            python[("GlobalVariable", path, f"{mod}.{node.target.id}")].setdefault(node.lineno, cause)
    for cls, cdef in classes(tree.body, mod):
        for stmt in cdef.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                rule[("Field", path, f"{cls}.{stmt.target.id}")].add(stmt.lineno)
            elif isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
                rule[("Field", path, f"{cls}.{stmt.targets[0].id}")].add(stmt.lineno)
        for stmt in own_scope(cdef.body):
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                python[("Field", path, f"{cls}.{stmt.target.id}")].setdefault(
                    stmt.lineno, None if stmt in cdef.body else "class body inside if/try")
            elif isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    for name in names_in(target):
                        python[("Field", path, f"{cls}.{name.id}")].setdefault(stmt.lineno, "class attribute without annotation")
        for meth in own_scope(cdef.body):
            if not isinstance(meth, DEFS) or not meth.args.args:
                continue
            static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in meth.decorator_list)
            receiver = meth.args.args[0].arg
            for node in own_scope(meth.body):
                targets = (node.targets if isinstance(node, ast.Assign) else [node.target]
                           if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else [])
                for target in targets:
                    if not isinstance(node, ast.AugAssign):  # rule: self/cls, direct or one tuple level
                        for word in ("self", "cls"):
                            direct = [target] if isinstance(target, ast.Attribute) else (
                                target.elts if isinstance(target, ast.Tuple) else [])
                            for attr in direct:
                                if (isinstance(attr, ast.Attribute) and isinstance(attr.value, ast.Name)
                                        and attr.value.id == word):
                                    rule[("Field", path, f"{cls}.{attr.attr}")].add(node.lineno)
                    if static:
                        continue
                    for attr in attrs_in(target, receiver):
                        cause = (None if receiver == "self" and attr is target and not isinstance(node, ast.AugAssign)
                                 else "augmented (+=)" if isinstance(node, ast.AugAssign)
                                 else "tuple target" if attr is not target else f"receiver named {receiver!r}")
                        python[("Field", path, f"{cls}.{attr.attr}")].setdefault(node.lineno, cause)
            for inner in own_scope(meth.body):  # self.x inside a def nested in the method
                if isinstance(inner, DEFS):
                    for node in ast.walk(inner):
                        if isinstance(node, ast.Assign):
                            for target in node.targets:
                                for attr in attrs_in(target, receiver):
                                    python[("Field", path, f"{cls}.{attr.attr}")].setdefault(node.lineno, "inside a nested def")

builder = PythonGraphBuilder(repo_key=repo.name, repository_revision="local", source_roots=(".",),
                             tsg=TsgConfig(executable=exe, tree_sitter_dir=tsdir))
document = builder.build(repo)
graph = {(n["type"], n["path"], n["qualified_name"]): n for n in document["nodes"] if n["type"] in {"GlobalVariable", "Field"}}

print(f"{repo.name}: {sum(1 for k in graph if k[0] == 'GlobalVariable')} GlobalVariable, "
      f"{sum(1 for k in graph if k[0] == 'Field')} Field nodes")
random.seed(3)
for kind in ("GlobalVariable", "Field"):
    g = {k for k in graph if k[0] == kind}
    r = {k for k in rule if k[0] == kind}
    wrong_line = [k for k in g & r if graph[k]["range"]["start_line"] != min(rule[k])
                  or set(graph[k]["properties"]["assignment_lines"]) != rule[k]]
    print(f"\n== {kind}: rule level")
    print(f"  nodes {len(g)}  expected {len(r)}  extra {len(g - r)}  missing {len(r - g)}  "
          f"wrong first line / lines {len(wrong_line)}  (precision {len(g & r) / max(len(g), 1):.3f}, "
          f"recall {len(g & r) / max(len(r), 1):.3f})")
    for title, items in (("extra", g - r), ("missing", r - g), ("wrong lines", wrong_line)):
        for k in random.sample(sorted(items), min(5, len(items))):
            got = graph[k]["properties"]["assignment_lines"] if k in graph else None
            print(f"    {title}: {k[2]} ({k[1]}) graph lines {got} rule lines {sorted(rule.get(k, []))}")
    p = {k for k in python if k[0] == kind}
    gaps = Counter()
    examples = defaultdict(list)
    for k in sorted(p - g):
        causes = {c for c in python[k].values() if c}
        cause = " / ".join(sorted(causes)) or "other"
        gaps[cause] += 1
        examples[cause].append(f"{k[2]} ({k[1]}:{min(python[k])})")
    print(f"  Python level: {len(p)} names bound, {len(p & g)} have a node, {len(p - g)} without a node, by cause:")
    for cause, count in gaps.most_common():
        print(f"    {count:6d}  {cause}   e.g. {', '.join(examples[cause][:2])}")
