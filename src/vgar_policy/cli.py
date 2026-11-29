"""Explicit manual retrieval run; does not start a coding model."""
import argparse
import asyncio
import json
from pathlib import Path
import sys

from .config import PolicyConfig
from .runner import retrieve
from .progress import follow_worker


def main():
    parser = argparse.ArgumentParser(description="Run pinned local fine-tuned retrieval through native VGAR MCP")
    parser.add_argument("--config", required=True)
    parser.add_argument("--issue-file", required=True)
    args = parser.parse_args()
    path = Path(args.config)
    cfg = PolicyConfig.load(path)
    print(f"Model: {cfg.model_id}; adapter={cfg.use_adapter}; profile={cfg.policy_profile}; "
          f"calls={cfg.max_calls}, turns={cfg.max_turns}, context={cfg.context_tokens}, observation_bytes={cfg.observation_bytes}",
          file=sys.stderr, flush=True)
    result = asyncio.run(follow_worker(
        retrieve(cfg, path, Path(args.issue_file).read_text(encoding="utf-8-sig")),
        runs_root=Path(cfg.runtime_root) / "runs"))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"Execution: {result.get('execution_status')} | Handoff: {result.get('handoff_status')} | "
          f"Localization: {result.get('localization_status')} | Fallback: {result.get('fallback_required')}",
          file=sys.stderr, flush=True)
    if result.get("fallback_required", True):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
