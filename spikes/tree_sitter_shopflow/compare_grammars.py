"""Parse the same files with tree-sitter-python from pip (builder) and the TSG grammar, compare the trees, and
check whether any difference touches a node type or field that src/vgar/graph/tsg/python.tsg matches on.

Run it after changing either tree-sitter-python version (pip or TSG) and before building a new large repo.
Usage: python compare_grammars.py <dir containing the TSG grammar's tree_sitter_python package> <file or dir>...
Ends with "KEEP" (exit 0) when no difference touches python.tsg, else "REVIEW" (exit 1) with what to look at.
"""
import importlib.util
import re
import sys
from collections import Counter
from pathlib import Path

import tree_sitter_python
from tree_sitter import Language, Parser

TSG_RULES = Path(__file__).resolve().parents[2] / "src/vgar/graph/tsg/python.tsg"

pyd = next((Path(sys.argv[1]) / "tree_sitter_python").glob("_binding*"))
spec = importlib.util.spec_from_file_location("tsp_old._binding", pyd)
old_binding = importlib.util.module_from_spec(spec)
spec.loader.exec_module(old_binding)
new, old = Parser(Language(tree_sitter_python.language())), Parser(Language(old_binding.language()))


def tsg_names(text):
    """Node types and field names in the query part of each stanza (outside { } bodies, without comments)."""
    depth, query = 0, []
    for line in text.splitlines():
        line = line.split(";", 1)[0]
        for char in line:
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            elif depth == 0:
                query.append(char)
        query.append("\n")
    query = "".join(query)
    return set(re.findall(r"\((\w+)", query)), set(re.findall(r"(\w+):", query))


def shape(tree):
    """Named nodes as (parent type, field, type, start, end); this is what the builder and the .tsg rules match on."""
    out, cursor = [], tree.walk()
    while True:
        node = cursor.node
        if node.is_named:
            out.append((node.parent and node.parent.type, cursor.field_name, node.type, node.start_point, node.end_point))
        if cursor.goto_first_child():
            continue
        while not cursor.goto_next_sibling():
            if not cursor.goto_parent():
                return out


tsg_types, tsg_fields = tsg_names(TSG_RULES.read_text(encoding="utf-8"))
files = [p for arg in sys.argv[2:] for p in (Path(arg).rglob("*.py") if Path(arg).is_dir() else [Path(arg)])]
assert files, "no files"
differ, touched = 0, Counter()
for path in files:
    source = path.read_bytes()
    a, b = Counter(shape(new.parse(source))), Counter(shape(old.parse(source)))
    changed = (a - b) + (b - a)
    if not changed:
        continue
    differ += 1
    print(f"DIFF {path}")
    own_a, own_b = Counter(e[1:] for e in a.elements()), Counter(e[1:] for e in b.elements())
    for entry in sorted(changed, key=lambda n: (n[3], n[2])):
        parent, field, kind, start, end = entry
        side = "pip" if a[entry] > b[entry] else "tsg"
        own_changed = own_a[entry[1:]] != own_b[entry[1:]]  # False when only the parent's type changed
        # A field name only matters under a parent type the rules match (python.tsg's `value:` is `subscript value:`).
        hits = ([f"type {kind}"] if own_changed and kind in tsg_types else []) + (
            [f"field {parent}.{field}"] if field in tsg_fields and parent in tsg_types else [])
        touched.update(hits)
        print(f"    {side}: {parent} > {kind} field={field} {start.row + 1}:{start.column}-{end.row + 1}:{end.column}"
              + (f"  <- python.tsg uses {', '.join(hits)}" if hits else ""))

print(f"{len(files)} files, {differ} differ")
if touched:
    print("REVIEW: differences touch python.tsg: " + ", ".join(f"{k} ({n}x)" for k, n in touched.most_common()))
    sys.exit(1)
print("KEEP: no difference touches a node type or field used in python.tsg")
