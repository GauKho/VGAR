import asyncio
import io

import pytest

from vgar_policy.progress import follow_worker


def test_live_output_final_drain_and_heartbeat(tmp_path):
    async def check():
        stream = io.StringIO()
        runs = tmp_path / "runs"
        runs.mkdir()
        old = runs / "old"
        old.mkdir()
        (old / "worker.log").write_text("OLD LOG SHOULD NOT APPEAR\n")

        async def worker():
            active = runs / "new"
            active.mkdir()
            (active / "worker.log").write_text("model loading\n")
            await asyncio.sleep(0.05)
            with (active / "worker.log").open("a") as f:
                f.write("final tool result\n")
            return {"status": "NO_EVIDENCE"}

        result = await follow_worker(worker(), runs_root=runs, stream=stream, interval=0.005, heartbeat=0.01)
        output = stream.getvalue()
        assert "model loading" in output and "final tool result" in output
        assert "waiting" in output and "OLD LOG" not in output
        assert result["status"] == "NO_EVIDENCE"
    asyncio.run(check())


def test_cancelled_progress_cancels_owned_worker(tmp_path):
    async def check():
        stopped = asyncio.Event()

        async def worker():
            try:
                await asyncio.sleep(20)
            finally:
                stopped.set()

        task = asyncio.create_task(follow_worker(worker(), runs_root=tmp_path, stream=io.StringIO(), interval=0.005))
        await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stopped.is_set()
    asyncio.run(check())
