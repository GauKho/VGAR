"""Write the two SWE-bench-Live stage manifests (spec 2026-12-06 §4, §5.2).

  python scripts/prepare_swelive_manifest.py <root> --sample D:/kltn/swe-live/meta/sample50.json \
      --revision babb27e45e072219195db7a744bbf0d3c1a36e56
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vgar.evaluation.swelive import fetch_live_rows, select_stage, write_live_manifest  # noqa: E402

DEV_MANIFEST = ROOT / "configs" / "m1" / "w10_dev_manifest.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path)
    parser.add_argument("--sample", type=Path, required=True, help="JSON list of the one-task-per-repo sample")
    parser.add_argument("--revision", help="dataset commit SHA (40 hex)")
    args = parser.parse_args(argv)
    rows, provenance = fetch_live_rows(args.root, args.revision)
    sample = {row["instance_id"] for row in json.loads(args.sample.read_text(encoding="utf-8"))}
    dev_repos = {task["repo"] for task in json.loads(DEV_MANIFEST.read_text(encoding="utf-8"))["tasks"]}
    for stage in (1, 2):
        chosen = select_stage(rows, sample, stage)
        path = write_live_manifest(args.root, chosen, provenance=provenance, stage=stage, dev_repos=dev_repos)
        tasks = json.loads(path.read_text(encoding="utf-8"))["tasks"]
        print(f"stage {stage}: {len(tasks)} tasks, {sum(t['is_multi_file'] for t in tasks)} multi-file, "
              f"{len({t['repo'] for t in tasks})} repos -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
