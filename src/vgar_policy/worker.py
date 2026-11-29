"""One local GPU episode; all stdout is reserved for its final JSON result."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
import traceback

from .bridge import NativeBridge
from .config import PolicyConfig, write_json
from .engine import run_episode
from .reporting import failure


async def work(cfg, run_dir, issue):
    database=Path(cfg.graph_cache_database) if cfg.graph_cache_database else None
    async with NativeBridge(cfg, run_dir, issue, run_dir.name, graph_database=database) as bridge:
        from .model import LocalQwen
        print(f"Graph ready; loading pinned local model; adapter_enabled={cfg.use_adapter}; profile={cfg.policy_profile}",
              file=sys.stderr, flush=True)
        model = LocalQwen(cfg, run_dir)
        if cfg.policy_profile == "xlam-tools-v1":
            from .sft_v2_view import RangeBridge
            from .xlam_tools import XlamToolModel
            return await run_episode(cfg, RangeBridge(bridge), XlamToolModel(model, run_dir), issue, run_dir)
        if cfg.policy_profile in {"bounded-tools-v1", "bounded-tools-v2"}:
            from .bounded import BoundedToolModel
            model = BoundedToolModel(model)
        if cfg.policy_profile == "humanpatch-selection-v1":
            from .selection import episode
            return await episode(cfg, bridge, model, issue, run_dir)
        return await run_episode(cfg, bridge, model, issue, run_dir)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--run-dir", required=True)
    args = parser.parse_args()
    cfg = PolicyConfig.load(args.config)
    run_dir = Path(args.run_dir).resolve()
    if run_dir.parent != Path(cfg.runtime_root).resolve() / "runs" or not run_dir.is_dir():
        raise ValueError("Run directory is outside host runtime")
    request = json.loads(sys.stdin.read(64000))
    issue = request["issue"]
    if not isinstance(issue, str) or not 1 <= len(issue.strip()) <= 12000:
        raise ValueError("Issue must be 1..12000 characters")
    try:
        with redirect_stdout(sys.stderr):
            result = asyncio.run(work(cfg, run_dir, issue))
    except Exception as exc:
        write_json(run_dir / "worker-error.json", {"error": repr(exc), "traceback": traceback.format_exc()})
        result = failure(type(exc).__name__, str(exc)[:500])
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
