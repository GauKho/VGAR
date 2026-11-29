"""Follow worker progress in the manual CLI, without mixing it into MCP stdout."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from pathlib import Path
import sys
import time


async def follow_worker(operation, *, runs_root: Path, stream=None, interval=0.5, heartbeat=15):
    """Show only runs created during this invocation; propagate cancellation."""
    stream = stream or sys.stderr
    existing = set(runs_root.iterdir()) if runs_root.is_dir() else set()
    offsets = {}
    started = last_update = time.monotonic()
    task = asyncio.create_task(operation)

    def drain():
        nonlocal last_update
        runs = sorted(set(runs_root.iterdir()) - existing) if runs_root.is_dir() else []
        for run in runs:
            if not run.is_dir():
                continue
            log = run / "worker.log"
            if run not in offsets:
                offsets[run] = 0
                print(f"Logs: {run}", file=stream, flush=True)
            if not log.is_file():
                continue
            with log.open("rb") as handle:
                handle.seek(offsets[run])
                chunk = handle.read()
                offsets[run] = handle.tell()
            if chunk:
                print(chunk.decode("utf-8", errors="replace"), end="", file=stream, flush=True)
                last_update = time.monotonic()

    print("Retrieval starting; GPU load/generation may take time. Progress will appear below.", file=stream, flush=True)
    try:
        while not task.done():
            drain()
            if time.monotonic() - last_update >= heartbeat:
                print(f"[waiting {time.monotonic() - started:.0f}s] Worker is running; no new log yet.", file=stream, flush=True)
                last_update = time.monotonic()
            await asyncio.sleep(interval)
        drain()
        return await task
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
