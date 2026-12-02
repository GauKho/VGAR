"""THROWAWAY PROBE (02/12, builder-check Q1): under the server's local_profile, does `--target-only <file>` give the
same document AND the same symbol information (documentation, relationships, signature) as a full index?

Usage: python probe_target_only_interfaces.py OUT_JSON MAX_FILES NAME=ROOT [NAME=ROOT ...]
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spike_scip_partial import Scip  # noqa: E402
from vgar.graph.scip_profile import local_profile  # noqa: E402


def iface(doc: dict) -> dict:
    """Symbol information of symbols DEFINED in this document (a target-only run also records infos of other
    files' symbols in the target's document)."""
    defined = {s for s, roles, _ in doc["occ"] if roles & 1}
    return {s: v for s, v in doc["defs"].items() if not s.startswith("local ") and s in defined}


def main() -> None:
    out, limit, report = Path(sys.argv[1]), int(sys.argv[2]), {}
    for spec in sys.argv[3:]:
        name, source = spec.split("=", 1)
        tmp = Path(tempfile.mkdtemp(prefix=f"probe-{name}-"))
        root = tmp / Path(source).name
        shutil.copytree(source, root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        scip = Scip(tmp)
        with local_profile(root, enabled=True, roots=("src", "lib")) as profile:
            full, full_seconds = scip.index(root)
            candidates = sorted(p for p in full if p.endswith(".py") and not p.endswith("__init__.py"))
            step = max(1, len(candidates) // limit)
            rows = []
            for path in candidates[::step][:limit]:
                part, seconds = scip.index(root, path)
                doc = part.get(path)
                rows.append({"path": path, "seconds": round(seconds, 1), "found": doc is not None,
                             "occ_equal": bool(doc) and doc["occ"] == full[path]["occ"],
                             "iface_equal": bool(doc) and iface(doc) == iface(full[path]),
                             "defs_equal": bool(doc) and doc["defs"] == full[path]["defs"]})
                print(name, rows[-1], flush=True)
        report[name] = {"profile_mode": profile.get("mode"), "full_seconds": round(full_seconds, 1), "files": rows}
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        shutil.rmtree(tmp, ignore_errors=True)
    rows = [r for v in report.values() for r in v["files"]]
    print("occ", sum(r["occ_equal"] for r in rows), "iface", sum(r["iface_equal"] for r in rows), "of", len(rows))


if __name__ == "__main__":
    main()
