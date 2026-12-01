"""Check cross-file REFERENCES edges (added by tree-sitter-graph) with Python's ast, independent of tree-sitter.

An edge  function F in file A  ->  GlobalVariable m.X in file B  is counted correct when:
  1. B assigns X at module level (or imports it there, a re-export),
  2. A imports X from module m (``from m import X [as Y]``, relative imports resolved),
  3. F's body uses that name (Y), and
  4. the name is not a local in F (a parameter, or assigned in F without ``global``).
Usage: python verify_references.py <repo> <compare json with added_edges>
"""
import ast
import json
import sys
from collections import Counter
from pathlib import Path

repo, report = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))


def split_id(node_id):
    """'vgar:repo:python:kind:path:qualified' -> (kind, path, qualified)."""
    _, _, _, kind, rest = node_id.split(":", 4)
    path, qualified = rest.split(":", 1)
    return kind, path, qualified


def module_name(path):
    parts = Path(path).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


trees = {}


def tree(path):
    if path not in trees:
        trees[path] = ast.parse((repo / path).read_bytes())
    return trees[path]


def find_def(path, qualified):
    """The def whose module.Class.func name is ``qualified``."""
    rest = qualified[len(module_name(path)) + 1:].split(".")
    body = tree(path).body
    node = None
    for name in rest:
        node = next((n for n in body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                     and n.name == name), None)
        if node is None:
            return None
        body = node.body
    return node


def defines_at_module_level(path, name):
    for stmt in tree(path).body:
        targets = []
        if isinstance(stmt, ast.Assign):
            targets = [n for t in stmt.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
        elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)) and isinstance(stmt.target, ast.Name):
            targets = [stmt.target]
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            if any((a.asname or a.name.split(".")[0]) == name for a in stmt.names):
                return "re-export"
        if any(t.id == name for t in targets):
            return "assigned"
    return None


def module_scope(path):
    """Statements that bind module globals: the module body, into if/try/with, not into defs or classes."""
    stack = list(tree(path).body)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(node))


def local_names_bound_to(path, target_module, name):
    """Global names under which ``path`` imports ``name`` from ``target_module`` (module scope only)."""
    package = module_name(path).split(".")
    if not path.endswith("__init__.py"):
        package = package[:-1]
    found = set()
    for stmt in module_scope(path):
        if isinstance(stmt, ast.ImportFrom):
            base = package[:len(package) - stmt.level + 1] if stmt.level else []
            source = ".".join(base + ([stmt.module] if stmt.module else []))
            found |= {a.asname or a.name for a in stmt.names if source == target_module and a.name == name}
    return found


def own_scope(func):
    """Nodes in func's own scope: nested defs/classes/lambdas have their own locals."""
    stack = list(func.body)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(node))


def is_local(func, alias):
    args = func.args
    params = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs} | \
             {a.arg for a in (args.vararg, args.kwarg) if a}
    if alias in params:
        return True
    declared_global = {n for s in own_scope(func) if isinstance(s, ast.Global) for n in s.names}
    stores = any(isinstance(n, ast.Name) and n.id == alias and isinstance(n.ctx, ast.Store) for n in own_scope(func))
    return stores and alias not in declared_global


cross = []
for edge_type, source, target in report["added_edges"]:
    if edge_type != "REFERENCES" or ":python:" not in source or ":python:" not in target:
        continue
    (s_kind, s_path, s_qn), (t_kind, t_path, t_qn) = split_id(source), split_id(target)
    if s_path != t_path:
        cross.append((s_path, s_qn, t_path, t_qn))

verdicts, examples = Counter(), {}
for s_path, s_qn, t_path, t_qn in cross:
    target_module, name = t_qn.rsplit(".", 1)
    func = find_def(s_path, s_qn)
    aliases = local_names_bound_to(s_path, target_module, name)
    # Reads (Load) anywhere in the def, nested scopes included: variable_refs gives nested scopes to the outer def.
    used = func is not None and {n.id for n in ast.walk(func) if isinstance(n, ast.Name)
                                 and isinstance(n.ctx, ast.Load)} & aliases
    if not defines_at_module_level(t_path, name):
        verdict = "WRONG: target not defined at module level"
    elif func is None:
        verdict = "UNCHECKED: source def not found"
    elif not aliases:
        verdict = "WRONG: source file does not import the name from that module"
    elif not used:
        verdict = "WRONG: function does not use the name"
    elif all(is_local(func, a) for a in used):
        verdict = "WRONG: name is a local in the function"
    else:
        verdict = f"OK ({defines_at_module_level(t_path, name)})"
    verdicts[verdict] += 1
    examples.setdefault(verdict, []).append(f"{s_qn} -> {t_qn}")

print(f"{len(cross)} cross-file REFERENCES edges")
for verdict, count in verdicts.most_common():
    print(f"  {count:5d}  {verdict}")
for verdict, items in examples.items():
    if not verdict.startswith("OK"):
        print(f"\n{verdict} (first 5):")
        print("\n".join(f"  {x}" for x in items[:5]))
