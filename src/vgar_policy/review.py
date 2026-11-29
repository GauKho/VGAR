"""Derive the new report from a saved raw result, without rerunning inference."""
import argparse
import hashlib
import json
from pathlib import Path

from .config import write_json
from .reporting import assess


def main():
    parser = argparse.ArgumentParser(description="Review a saved result with explicit handoff granularity; no semantic judge")
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--required-level", choices=["file", "function"], default="function")
    args = parser.parse_args()
    path = args.run / "result.json"
    data = path.read_bytes()
    raw = json.loads(data)
    report = {"raw_result_path": str(path), "raw_result_sha256": hashlib.sha256(data).hexdigest(),
        "original_status": raw.get("status"), "run_id": raw.get("run_id"), "variant": raw.get("variant"),
        "policy_profile": raw.get("policy_profile"), **assess(raw, args.required_level),
        "basis": "Derived from saved fields only; original result unchanged, no inference or semantic scoring.",
        "reporting_change": "Execution/handoff/localization separated. Function-level handoff is required for this pilot."}
    target = args.run / f"assessment.report-v2.{args.required_level}.json"
    if target.exists():
        if json.loads(target.read_text(encoding="utf-8")) != report:
            raise SystemExit("Assessment already exists and differs; refusing to overwrite")
    else:
        write_json(target, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
