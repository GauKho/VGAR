"""Reads and writes of module globals and ``self``/``cls`` attributes per function (spec 2026-11-15 §2).

Globals come from ``symtable`` (so a parameter or local of the same name shadows the global); names a
module imports with ``from m import X`` are marked ``imported`` for the builder to resolve. Fields are
``<first parameter>.<name>`` inside a method of a class. ``m.X`` / ``pkg.m.X`` where ``m`` / ``pkg`` is a
module-level import still global at that point is marked ``module`` (the builder keeps it only when the
prefix is a repo module). Nested functions, lambdas and comprehensions belong to their outer function.
Aliasing (``x = self; x.a``) and inherited fields are out of scope.
"""
from __future__ import annotations

import ast
import symtable
from dataclasses import dataclass
from typing import Literal

_ANONYMOUS = {"lambda", "listcomp", "setcomp", "dictcomp", "genexpr"}


@dataclass(frozen=True)
class VariableAccess:
    function: str  # qualified name inside the module ("Class.method"); nested scopes give the outer one
    kind: Literal["global", "field", "imported", "module"]
    # "" for globals and imported names; class qualified name for fields; for "module" the dotted
    # expression before the attribute, rooted at an imported name ("cfg" in cfg.X, "pkg.cfg" in pkg.cfg.X)
    owner: str
    name: str
    access: Literal["read", "write", "read_write"]


def _module_scope(body: list[ast.stmt]):
    """Nodes that run at module level: into if/try/with blocks, not into defs, classes or lambdas."""
    stack: list[ast.AST] = list(body)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            stack.extend(ast.iter_child_nodes(node))


def _merge(found: dict[tuple[str, str, str, str], set[str]], key: tuple[str, str, str, str], access: str) -> None:
    found.setdefault(key, set()).add(access)


def _kind(table: symtable.SymbolTable) -> str:
    return str(table.get_type()).lower()


def _globals_in(table: symtable.SymbolTable, function: str, imported: set[str],
                found: dict[tuple[str, str, str, str], set[str]]) -> None:
    for symbol in table.get_symbols():
        if not symbol.is_global():
            continue
        name = symbol.get_name()
        kind = "imported" if name in imported else "global"
        if symbol.is_referenced():
            _merge(found, (function, kind, "", name), "read")
        if symbol.is_declared_global() and symbol.is_assigned():
            _merge(found, (function, kind, "", name), "write")
    for child in table.get_children():
        _globals_in(child, function, imported, found)


def _walk_tables(table: symtable.SymbolTable, prefix: str, imported: set[str],
                 found: dict[tuple[str, str, str, str], set[str]]) -> None:
    for child in table.get_children():
        name, kind = child.get_name(), _kind(child)
        if "class" in kind:
            _walk_tables(child, f"{prefix}{name}.", imported, found)
        elif "function" in kind and name not in _ANONYMOUS:
            _globals_in(child, f"{prefix}{name}", imported, found)


_COMPREHENSIONS = {ast.ListComp: "listcomp", ast.SetComp: "setcomp", ast.DictComp: "dictcomp",
                   ast.GeneratorExp: "genexpr"}


def _scope_key(node: ast.AST) -> tuple[str, int] | None:
    """(symtable name, line) of a node that opens a scope, else None."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name, node.lineno
    if isinstance(node, ast.Lambda):
        return "lambda", node.lineno
    name = _COMPREHENSIONS.get(type(node))
    return (name, node.lineno) if name else None


def _split_scope(node: ast.AST) -> tuple[list[ast.AST], list[ast.AST]]:
    """(parts run in the enclosing scope, parts run in the node's own scope); annotations are left out."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return [*node.decorator_list, *node.args.defaults, *[d for d in node.args.kw_defaults if d]], list(node.body)
    if isinstance(node, ast.ClassDef):
        return [*node.decorator_list, *node.bases, *(k.value for k in node.keywords)], list(node.body)
    if isinstance(node, ast.Lambda):
        return [*node.args.defaults, *[d for d in node.args.kw_defaults if d]], [node.body]
    generators = node.generators  # type: ignore[attr-defined]
    own: list[ast.AST] = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]  # type: ignore[attr-defined]
    for index, generator in enumerate(generators):
        own += [generator.target, *generator.ifs] + ([generator.iter] if index else [])
    return [generators[0].iter], own


def _module_attrs_in(table: symtable.SymbolTable, nodes: list[ast.AST], function: str, imports: set[str],
                     found: dict[tuple[str, str, str, str], set[str]]) -> None:
    """``name.attr`` reads/writes in ``nodes`` (one symtable scope) where ``name`` resolves to a module-level
    import; nested scopes are matched to their symtable child by (name, line) and skipped when ambiguous."""
    children: dict[tuple[str, int], list[symtable.SymbolTable]] = {}
    for child in table.get_children():
        children.setdefault((child.get_name(), child.get_lineno()), []).append(child)
    augmented = {id(n.target) for top in nodes for n in ast.walk(top) if isinstance(n, ast.AugAssign)}
    stack = list(nodes)
    while stack:
        node = stack.pop()
        key = _scope_key(node)
        if key is not None:
            outer, own = _split_scope(node)
            stack.extend(outer)
            match = children.get(key, [])
            if len(match) == 1:
                _module_attrs_in(match[0], own, function, imports, found)
            continue
        if isinstance(node, ast.Attribute):
            chain, root = [node], node.value  # outermost attribute first: a.b.c -> [.c, .b]
            while isinstance(root, ast.Attribute):
                chain.append(root)
                root = root.value
            if isinstance(root, ast.Name) and root.id in imports:
                try:
                    is_global = table.lookup(root.id).is_global()
                except KeyError:
                    is_global = False
                if is_global:
                    # Every prefix is a candidate (cfg.X.get: cfg+X and cfg.X+get); the builder keeps the ones
                    # whose owner is a repo module. Only the outermost attribute is written; inner ones are read.
                    names = [a.attr for a in reversed(chain)]
                    for depth, attribute in enumerate(reversed(chain)):
                        access = ("read" if attribute is not node else "read_write" if id(node) in augmented
                                  else "read" if isinstance(node.ctx, ast.Load) else "write")
                        _merge(found, (function, "module", ".".join([root.id, *names[:depth]]), names[depth]), access)
                    continue
        stack.extend(ast.iter_child_nodes(node))


def _module_attrs(table: symtable.SymbolTable, body: list[ast.stmt], prefix: str, imports: set[str],
                  found: dict[tuple[str, str, str, str], set[str]]) -> None:
    """Walk the defs of a module or class body (as ``_walk_tables`` names them) for module attributes."""
    children: dict[tuple[str, int], list[symtable.SymbolTable]] = {}
    for child in table.get_children():
        children.setdefault((child.get_name(), child.get_lineno()), []).append(child)
    for node in _module_scope(body):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        match = children.get((node.name, node.lineno), [])
        if len(match) != 1:
            continue
        if isinstance(node, ast.ClassDef):
            _module_attrs(match[0], node.body, f"{prefix}{node.name}.", imports, found)
        else:
            _module_attrs_in(match[0], list(node.body), f"{prefix}{node.name}", imports, found)


def _fields(body: list[ast.stmt], prefix: str, found: dict[tuple[str, str, str, str], set[str]]) -> None:
    for node in body:
        if isinstance(node, ast.ClassDef):
            owner = f"{prefix}{node.name}"
            for item in node.body:
                static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in getattr(item, "decorator_list", []))
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.args.args and not static:
                    receiver = item.args.args[0].arg
                    function = f"{owner}.{item.name}"
                    augmented = {id(n.target) for n in ast.walk(item) if isinstance(n, ast.AugAssign)}
                    for sub in ast.walk(item):
                        if (isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name)
                                and sub.value.id == receiver):
                            if id(sub) in augmented:
                                access = "read_write"
                            elif isinstance(sub.ctx, (ast.Store, ast.Del)):
                                access = "write"
                            elif isinstance(sub.ctx, ast.Load):
                                access = "read"
                            else:
                                continue
                            _merge(found, (function, "field", owner, sub.attr), access)
            _fields(node.body, f"{owner}.", found)


def variable_accesses(source: bytes, filename: str = "<module>") -> list[VariableAccess]:
    """Every (function, variable) pair with its merged access; empty when the source does not parse.

    Args:
        source: Module source bytes.
        filename: Name used in parse errors.
    """
    try:
        text = source.decode("utf-8")
        tree = ast.parse(text, filename=filename)
        top = symtable.symtable(text, filename, "exec")
    except (SyntaxError, ValueError, UnicodeDecodeError):
        return []
    imported = {alias.asname or alias.name for node in _module_scope(tree.body) if isinstance(node, ast.ImportFrom)
                for alias in node.names if alias.name != "*"}
    imports = imported | {(alias.asname or alias.name.split(".", 1)[0]) for node in _module_scope(tree.body)
                          if isinstance(node, ast.Import) for alias in node.names}
    found: dict[tuple[str, str, str, str], set[str]] = {}
    _walk_tables(top, "", imported, found)
    _fields(tree.body, "", found)
    _module_attrs(top, tree.body, "", imports, found)
    out = []
    for (function, kind, owner, name), accesses in sorted(found.items()):
        access = "read_write" if "read_write" in accesses or accesses == {"read", "write"} else next(iter(accesses))
        out.append(VariableAccess(function, kind, owner, name, access))  # type: ignore[arg-type]
    return out
