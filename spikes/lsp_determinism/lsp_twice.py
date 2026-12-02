"""THROWAWAY PROBE (02/12): is the LSP resolver's graph output reproducible? Full build with LSP on (SCIP off, the
server's hard-coded limits: 30 s total, 5 s per request, 200 requests) run twice per repository; compare the LSP
report and the canonical documents.  Usage: python lsp_twice.py OUT_JSON NAME=ROOT [NAME=ROOT ...]"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.layer_config import LSP_RUNTIME, layer_configs

RUN_KEYS = {"build_time_ms", "duration_ms", "log_directory", "bundle"}


def strip(value):
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k not in RUN_KEYS}
    if isinstance(value, list):
        return [strip(v) for v in value]
    return value


def main() -> None:
    out, report = Path(sys.argv[1]), {}
    for spec in sys.argv[2:]:
        name, source = spec.split("=", 1)
        tmp = Path(tempfile.mkdtemp(prefix=f"lsp-{name}-"))
        root = tmp / Path(source).name
        shutil.copytree(source, root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        lsp = layer_configs({"VGAR_LSP_ENTRY": str(LSP_RUNTIME.resolve()), "VGAR_NODE": r"C:\Program Files\nodejs\node.exe",
                             "VGAR_GRAPH_DATABASE": str(tmp / "g.db")}).lsp
        runs, docs = [], []
        for _ in range(2):
            document = PythonGraphBuilder(repo_key=root.name, repository_revision="probe", lsp=lsp).build(root)
            info = document["statistics"]["resolver"]["lsp"]
            runs.append({k: info.get(k) for k in ("status", "reason", "eligible_call_count", "request_count",
                                                  "resolved_count", "unqueried_call_count", "duration_ms",
                                                  "call_binding_statuses", "semantic_sha256")})
            docs.append(json.dumps(strip(document), sort_keys=True))
            print(name, runs[-1], flush=True)
        report[name] = {"runs": runs, "documents_equal": docs[0] == docs[1],
                        "graph_version_equal": runs[0]["semantic_sha256"] == runs[1]["semantic_sha256"]}
        print(name, "documents_equal", report[name]["documents_equal"], flush=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
