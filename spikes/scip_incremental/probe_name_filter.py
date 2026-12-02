"""THROWAWAY PROBE (02/12): if occurrences right after '.' whose symbol name differs from the source token are
dropped (scip-python 0.6.6 caches one symbol for `module.Attr` accesses through star re-exports), do target-only
documents equal the full index's?  Usage: python probe_name_filter.py OUT_JSON ROOT PATH [PATH ...]"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spike_scip_partial import Scip  # noqa: E402
from vgar.graph.scip_profile import local_profile  # noqa: E402

NAME = re.compile(r"`?([^`/#.()\[\]:]+)`?(?:\(\)\.|#|\.|:)$")   # last descriptor: Name#, name()., name., name:


def keep(occ, lines) -> bool:
    symbol, _, (a, b, c, d) = occ
    if a != c or symbol.startswith("local ") or a >= len(lines):
        return True
    line = lines[a].encode("utf-16-le")             # scip-python 0.6.6 columns are UTF-16 units
    token = line[2 * b:2 * d].decode("utf-16-le")
    before = line[:2 * b].decode("utf-16-le").rstrip()
    match = NAME.search(symbol)
    return not (before.endswith(".") and match and match.group(1) != token)


def main() -> None:
    out, source, paths = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    tmp = Path(tempfile.mkdtemp()); root = tmp / source.name
    shutil.copytree(source, root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    scip, rows = Scip(tmp), []
    with local_profile(root, enabled=True, roots=("src", "lib")):
        full, _ = scip.index(root)
        dropped_total = sum(1 for p, d in full.items() if p.endswith(".py")
                            for o in d["occ"] if not keep(o, (root / p).read_text(encoding="utf-8", errors="replace").split("\n")))
        for path in paths:
            part, _ = scip.index(root, path)
            lines = (root / path).read_text(encoding="utf-8").split("\n")
            a = [o for o in full[path]["occ"] if keep(o, lines)]
            b = [o for o in part[path]["occ"] if keep(o, lines)]
            rows.append({"path": path, "raw_equal": full[path]["occ"] == part[path]["occ"], "filtered_equal": a == b,
                         "dropped_full": len(full[path]["occ"]) - len(a), "dropped_part": len(part[path]["occ"]) - len(b)})
            print(rows[-1], flush=True)
    result = {"dropped_in_full_index": dropped_total, "files": rows}
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print("filtered equal", sum(r["filtered_equal"] for r in rows), "of", len(rows), "| dropped in full index:", dropped_total)


if __name__ == "__main__":
    main()
