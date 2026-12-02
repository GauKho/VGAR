"""THROWAWAY SPIKE (02/12): can SCIP be updated per file with an interface-based early cutoff?

For each edit (applied to a fresh copy of the base), compare the full SCIP index before and after:
- D = documents NOT edited whose occurrences changed (what a partial update would have to re-index);
- iface = did the definitions (symbol + documentation/signature) of the edited files change?
- closure = documents that reference any symbol defined in the edited files (re-index set when iface changed).
Sound early cutoff: iface unchanged -> D empty; iface changed -> D within closure.
Also: scip-python --target-only on each edited file: time, and whether its documents equal the full index's.

Usage: python spike_scip_partial.py OUT_JSON NAME=ROOT [--real-diff BASE_REPO:COMMIT]
"""
from __future__ import annotations

import argparse
import ast
import importlib.metadata
import json
import posixpath
import shutil
import subprocess
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

from vgar.graph.layer_config import SCIP_RUNTIME, layer_configs
from vgar.graph.scip_wire import _fields, _occurrence, _text

NODE = r"C:\Program Files\nodejs\node.exe"


def read_full(data: bytes) -> dict[str, dict]:
    """path -> {"occ": [(symbol, roles, range)], "defs": {symbol: documentation tuple}}."""
    docs = {}
    for number, value in _fields(data):
        if number != 2:
            continue
        path, occ, defs = "", [], {}
        for key, field in _fields(value):
            if key == 1:
                path = _text(field).replace("\\", "/")
            elif key == 2:
                o = _occurrence(field)
                occ.append((o["symbol"], o["roles"], tuple(o["range"])))
            elif key == 3:
                symbol, documentation = "", []
                for k, f in _fields(field):
                    if k == 1:
                        symbol = _text(f)
                    elif k == 3:
                        documentation.append(_text(f))
                    elif k == 4:
                        documentation.append("rel:" + bytes(f).hex())   # relationships, compared raw
                    elif k == 7:
                        documentation.append(bytes(f).hex())   # signature_documentation, compared raw
                defs[symbol] = tuple(documentation)
        docs[path] = {"occ": occ, "defs": defs}
    return docs


class Scip:
    def __init__(self, work: Path):
        config = layer_configs({"VGAR_SCIP_ENTRY": str(SCIP_RUNTIME.resolve()), "VGAR_NODE": NODE}).scip
        self.command = list(config.command)
        self.work = work
        self.environment = work / "environment.json"
        packages = [{"name": d.metadata["Name"], "version": d.version,
                     "files": [str(p).replace("\\", "/") for p in d.files or []]}
                    for d in importlib.metadata.distributions()]
        self.environment.write_text(json.dumps(packages), encoding="utf-8")

    def index(self, root: Path, target: str | None = None) -> tuple[dict[str, dict], float]:
        out = self.work / "index.scip"
        command = [*self.command, "index", "--cwd", str(root), "--project-name", root.name, "--project-version",
                   "snapshot", "--output", str(out), "--environment", str(self.environment), "--quiet"]
        if target:
            command += ["--target-only", str(root / target)]
        started = time.perf_counter()
        done = subprocess.run(command, cwd=root, capture_output=True, timeout=3600)
        seconds = time.perf_counter() - started
        if done.returncode:
            raise RuntimeError(done.stderr.decode("utf-8", "replace")[-2000:])
        docs = read_full(out.read_bytes())
        if target:   # target-only paths are relative to the target (a file target is its own root: path "")
            docs = {(target if not p else posixpath.normpath(f"{target}/{p}" if (root / target).is_dir()
                                                              else f"{posixpath.dirname(target)}/{p}")): d
                    for p, d in docs.items()}
        return docs, seconds


def pick(docs: dict[str, dict]) -> dict:
    """Module A, a module-level function F and a class C defined in A with the most referencing documents."""
    defined_in = {s: p for p, d in docs.items() for s, r, _ in d["occ"] if r & 1}
    refs = defaultdict(set)
    for p, d in docs.items():
        for s, r, _ in d["occ"]:
            if not r & 1 and s in defined_in and defined_in[s] != p:
                refs[s].add(p)
    def best(kind_ok):
        ranked = sorted(((len(v), s) for s, v in refs.items() if kind_ok(s)
                         and "test" not in defined_in[s].lower() and not defined_in[s].endswith("__init__.py")), reverse=True)
        return ranked[0][1] if ranked else None
    function = best(lambda s: s.endswith("().") and "#" not in s.split("/")[-1])
    module = defined_in[function]
    klass = best(lambda s: s.endswith("#") and defined_in[s] == module) or best(lambda s: s.endswith("#"))
    return {"module": module, "function": function.split("/")[-1][:-3].strip("`"), "function_refs": len(refs[function]),
            "class_module": defined_in[klass], "class": klass.split("/")[-1][:-1].strip("`"), "class_refs": len(refs[klass])}


def edit_steps(root: Path, target: dict):
    a, f, cm, c = root / target["module"], target["function"], root / target["class_module"], target["class"]

    def node(path: Path, name: str, cls):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        return next(n for n in tree.body if isinstance(n, cls) and n.name == name)

    def insert_in_body(path: Path, name: str, cls, line_text: str):
        def apply():
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            n = node(path, name, cls)
            first = n.body[0]
            indent = " " * first.col_offset
            lines.insert(first.lineno - 1, indent + line_text + "\n")
            path.write_text("".join(lines), encoding="utf-8")
        return apply

    def rename_function():
        text = a.read_text(encoding="utf-8")
        n = node(a, f, (ast.FunctionDef, ast.AsyncFunctionDef))
        lines = text.splitlines(keepends=True)
        lines[n.lineno - 1] = lines[n.lineno - 1].replace(f"def {f}(", f"def {f}_vgar(", 1)
        a.write_text("".join(lines), encoding="utf-8")

    fn = (ast.FunctionDef, ast.AsyncFunctionDef)
    yield "shift_lines (comment at top of A)", [target["module"]], lambda: a.write_text("# vgar\n" + a.read_text(encoding="utf-8"), encoding="utf-8")
    yield "body_only (local in F)", [target["module"]], insert_in_body(a, f, fn, "_vgar_local = 1")
    yield "add_function (end of A)", [target["module"]], lambda: a.write_text(a.read_text(encoding="utf-8") + "\n\ndef _vgar_added():\n    return 1\n", encoding="utf-8")
    yield "return_type (F returns None first)", [target["module"]], insert_in_body(a, f, fn, "return None")
    yield "rename_F (callers dangling)", [target["module"]], rename_function
    yield "class_attribute (C gets _vgar_attr)", [target["class_module"]], insert_in_body(cm, c, ast.ClassDef, "_vgar_attr = 1")


def compare(base: dict, after: dict, edited: list[str]) -> dict:
    edited_set = set(edited)
    changed_docs = sorted(p for p in set(base) | set(after)
                          if p not in edited_set and base.get(p, {}).get("occ") != after.get(p, {}).get("occ"))
    defs_before = {s: v for p in edited for s, v in base.get(p, {}).get("defs", {}).items() if not s.startswith("local ")}
    defs_after = {s: v for p in edited for s, v in after.get(p, {}).get("defs", {}).items() if not s.startswith("local ")}
    iface = defs_before != defs_after
    symbols = set(defs_before) | set(defs_after) | {s for p in edited for d in (base.get(p), after.get(p)) if d
                                                     for s, r, _ in d["occ"] if r & 1}
    closure = sorted(p for p, d in base.items() if p not in edited_set and any(s in symbols for s, _, _ in d["occ"]))
    missed = sorted(set(changed_docs) - set(closure)) if iface else changed_docs
    iface_diff = sorted(set(defs_before) ^ set(defs_after)) + sorted(s for s in set(defs_before) & set(defs_after)
                                                                     if defs_before[s] != defs_after[s])
    return {"iface_changed": iface, "iface_diff_sample": iface_diff[:6], "dependents_changed": len(changed_docs),
            "dependents_changed_sample": changed_docs[:8], "closure": len(closure), "missed": missed[:10],
            "sound": not missed}


def run(name: str, source: Path, out: dict, real: list[tuple[str, list[str], callable]] | None) -> None:
    tmp = Path(tempfile.mkdtemp(prefix=f"scip-spike-{name}-"))
    try:
        scip = Scip(tmp)
        base_root = tmp / "base" / source.name
        shutil.copytree(source, base_root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        base, base_seconds = scip.index(base_root)
        target = pick(base)
        result = {"python_docs": len(base), "full_index_seconds": round(base_seconds, 1), "target": target, "steps": []}
        print(name, "base", round(base_seconds, 1), target, flush=True)
        steps = list(edit_steps(base_root, target)) + (real or [])
        for label, edited, _ in steps:
            work = tmp / "step" / source.name
            shutil.rmtree(work.parent, ignore_errors=True)
            shutil.copytree(base_root, work)
            apply = next(fn for l, e, fn in (list(edit_steps(work, target)) + (real_for(work, real) if real else []))
                         if l == label)
            apply()
            after, seconds = scip.index(work)
            row = {"step": label, "edited": edited, "full_seconds": round(seconds, 1), **compare(base, after, edited)}
            partial = {}
            for path in edited:
                docs, t = scip.index(work, path)
                partial[path] = {"seconds": round(t, 1), "docs": len(docs),
                                 "equal_to_full": docs.get(path, {}).get("occ") == after.get(path, {}).get("occ")}
            row["target_only"] = partial
            result["steps"].append(row)
            print(name, json.dumps(row)[:600], flush=True)
        out[name] = result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def real_for(root: Path, real):
    return [(label, edited, (lambda r=root, files=files: [(r / p).write_bytes(b) for p, b in files.items()]))
            for label, edited, files in real]


def real_diff(repo: Path, commit: str) -> list[tuple[str, list[str], dict[str, bytes]]]:
    names = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", commit, "--", "*.py"],
                           capture_output=True, text=True, check=True).stdout.split()
    files = {n: (repo / n).read_bytes() for n in names}
    steps = [(f"real_fix {n}", [n], {n: files[n]}) for n in names]
    steps.append(("real_fix all files", names, files))
    return steps


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("repos", nargs="+")
    parser.add_argument("--real-diff", help="REPO:COMMIT whose working-tree .py diff becomes extra steps (first repo only)")
    args = parser.parse_args()
    report = {}
    for i, spec in enumerate(args.repos):
        name, root = spec.split("=", 1)
        real = None
        if args.real_diff and i == 0:
            repo, commit = args.real_diff.rsplit(":", 1)
            real = real_diff(Path(repo), commit)
        run(name, Path(root).resolve(), report, real)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    steps = [s for r in report.values() for s in r["steps"]]
    print("sound:", Counter(s["sound"] for s in steps), "iface_changed:", Counter(s["iface_changed"] for s in steps))


if __name__ == "__main__":
    main()
