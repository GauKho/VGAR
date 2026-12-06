"""SWE-bench-Live runner (spec 2026-12-06 §5, §6): one graph per task, child process, timeout, resume."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_swelive_eval as run

from vgar.evaluation.retrieval.evidence import sha256
from vgar.evaluation.swelive import LIVE_DATASET_ID, write_live_manifest

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "m1_w10_impact"
SHA = "c" * 40
REPO = "demo/impact"
GOLD = ("diff --git a/pkg/core.py b/pkg/core.py\n--- a/pkg/core.py\n+++ b/pkg/core.py\n"
        "@@ -11 +11 @@\n-    return x + 1\n+    return x + 2\n"
        "diff --git a/pkg/new.py b/pkg/new.py\nnew file mode 100644\n--- /dev/null\n+++ b/pkg/new.py\n"
        "@@ -0,0 +1 @@\n+X = 1\n")
TEST_PATCH = ("diff --git a/tests/test_core.py b/tests/test_core.py\n--- a/tests/test_core.py\n+++ b/tests/test_core.py\n"
              "@@ -5,0 +6,2 @@\n+def test_added():\n+    assert True\n")
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="os.wait4 / process groups: Linux (WSL) only")


def _row(instance_id: str) -> dict:
    return {"instance_id": instance_id, "repo": REPO, "base_commit": SHA, "problem_statement": "helper returns wrong value",
            "patch": GOLD, "test_patch": TEST_PATCH, "FAIL_TO_PASS": ["tests/test_core.py::test_helper"]}


def _manifest(root: Path, ids: tuple[str, ...] = ("a",)) -> Path:
    prov = {"dataset_id": LIVE_DATASET_ID, "dataset_revision": "d" * 40, "downloads": []}
    return write_live_manifest(root, [_row(i) for i in ids], provenance=prov, stage=1, dev_repos=set())


def _archive(root: Path) -> None:
    """Offline codeload archive of the fixture repo, with the provenance sidecar read_repository_sources checks."""
    archive = root / "data" / "repositories" / "archives" / f"{REPO.replace('/', '__')}-{SHA}.tar.gz"
    archive.parent.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for path in sorted(FIXTURE.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                bundle.add(path, arcname=f"impact-{SHA}/{path.relative_to(FIXTURE).as_posix()}")
        data = b"[tool.pyright]\n"
        info = tarfile.TarInfo(f"impact-{SHA}/pyproject.toml")
        info.size = len(data)
        bundle.addfile(info, io.BytesIO(data))
    archive.write_bytes(buffer.getvalue())
    sidecar = {"url": f"https://codeload.github.com/{REPO}/tar.gz/{SHA}",
               "archive_hash": sha256(archive.read_bytes()), "base_commit": SHA}
    archive.with_suffix(".json").write_text(json.dumps(sidecar), encoding="utf-8")


def test_parse_defaults():
    args = run.parse_args(["root", "m.json", "--out", "o"])
    assert args.budgets == (4000, 12000) and args.task_timeout == 3600 and args.scip_timeout == 600
    assert args.lsp_timeout == 30 and args.lsp_max_requests == 200 and args.task is None


def test_manifest_must_be_live(tmp_path, monkeypatch):
    path = _manifest(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(data | {"dataset_id": "SWE-bench/SWE-bench_Verified"}), encoding="utf-8")
    monkeypatch.setattr(run, "run_child", lambda *a, **k: pytest.fail("no child may start"))
    with pytest.raises(ValueError, match="SWE-bench-Live"):
        run.main([str(tmp_path), str(path), "--out", str(tmp_path / "out")])


def test_child_error_becomes_failed_task(tmp_path, monkeypatch):
    path = _manifest(tmp_path)

    def boom(*_args, **_kwargs):
        raise RuntimeError("404 archive")

    monkeypatch.setattr(run, "evaluate_live_task", boom)
    assert run.main([str(tmp_path), str(path), "--out", str(tmp_path / "out"), "--task", "a"]) == 0
    record = json.loads((tmp_path / "out" / "tasks" / "a.json").read_text(encoding="utf-8"))
    assert record["status"] == "FAILED" and record["error_class"] == "RuntimeError" and "404" in record["error"]
    assert record["is_multi_file"] and record["stage"] == 1 and record["builder_hash"]


def test_one_graph_build_per_task(tmp_path, monkeypatch):
    path = _manifest(tmp_path)
    _archive(tmp_path)
    row = json.loads(path.read_text(encoding="utf-8"))["tasks"][0]
    builds = []
    real = run.runner.load_or_build_graph
    monkeypatch.setattr(run.runner, "load_or_build_graph", lambda *a, **k: builds.append(1) or real(*a, **k))
    args = run.parse_args([str(tmp_path), str(path), "--out", str(tmp_path / "out"), "--offline"])
    result = run.evaluate_live_task(tmp_path, row, args)
    assert len(builds) == 1 and result["status"] == "SUCCEEDED"
    assert set(result["metrics"]) == {"4000", "12000"}
    assert "file_recall@1" in result["metrics"]["4000"] and result["ranked"] and result["gold"]["gold_files"]
    assert result["trace"]["task_id"] == "a" and result["i1"]["status"] in {"OK", "NO_SOURCE_CHANGE"}
    assert result["source_file_count"] > 0
    assert {"anchor_count", "retrieve_seconds"} <= set(result["metrics"]["4000"])   # latency and anchors come from R1

    def broken(*_args, **_kwargs):
        raise ValueError("trace broke")

    monkeypatch.setattr(run, "score_task", broken)
    again = run.evaluate_live_task(tmp_path, row, args)
    assert again["status"] == "SUCCEEDED" and "trace" not in again and "trace broke" in again["trace_error"]
    def timeless(metrics):
        return {b: {k: v for k, v in m.items() if k != "retrieve_seconds"} for b, m in metrics.items()}

    assert timeless(again["metrics"]) == timeless(result["metrics"]) and again["i1"] == result["i1"]


def test_resume_skips_done_and_ignores_tmp(tmp_path, monkeypatch):
    path = _manifest(tmp_path, ("a", "b"))
    out = tmp_path / "out" / "tasks"
    out.mkdir(parents=True)
    (out / "a.json").write_text(json.dumps({"instance_id": "a", "status": "SUCCEEDED"}), encoding="utf-8")
    (out / "b.json.1234.tmp").write_text("{", encoding="utf-8")
    spawned = []

    def fake_child(argv, timeout):
        spawned.append(argv[-1])
        (out / f"{argv[-1]}.json").write_text(json.dumps({"instance_id": argv[-1], "status": "SUCCEEDED"}),
                                              encoding="utf-8")
        return 0, None, 1.0, 10.0

    monkeypatch.setattr(run, "run_child", fake_child)
    base = [str(tmp_path), str(path), "--out", str(tmp_path / "out")]
    with pytest.raises(SystemExit, match="--resume"):
        run.main(base)
    assert spawned == []
    run.main(base + ["--resume"])
    assert spawned == ["b"]
    record = json.loads((out / "b.json").read_text(encoding="utf-8"))
    assert record["wall_seconds"] == 1.0 and record["peak_rss_mb"] == 10.0


@POSIX
def test_run_child_timeout_kills_the_whole_group():
    tag = "vgar-swelive-orphan-probe"
    child = f"import subprocess,sys; subprocess.run([sys.executable,'-c','import time; time.sleep(60)  # {tag}'])"
    code, reason, wall, peak = run.run_child([sys.executable, "-c", child], timeout=1)
    assert code == -9 and reason == "TimeoutExpired" and wall < 10 and peak > 0
    left = subprocess.run(["pgrep", "-f", tag], capture_output=True, text=True).stdout.split()
    assert left == []


@POSIX
def test_parent_records_timeout_and_continues(tmp_path, monkeypatch):
    path = _manifest(tmp_path, ("a", "b"))
    out = tmp_path / "out" / "tasks"

    def argv_for(argv, instance_id):
        if instance_id == "a":
            return [sys.executable, "-c", "import time; time.sleep(30)"]
        record = json.dumps({"instance_id": "b", "status": "SUCCEEDED"})
        return [sys.executable, "-c", f"import pathlib; pathlib.Path({str(out / 'b.json')!r}).write_text({record!r})"]

    monkeypatch.setattr(run, "child_argv", argv_for)
    run.main([str(tmp_path), str(path), "--out", str(tmp_path / "out"), "--task-timeout", "1"])
    first = json.loads((out / "a.json").read_text(encoding="utf-8"))
    assert first["status"] == "FAILED" and first["error_class"] == "TimeoutExpired" and first["peak_rss_mb"] > 0
    assert json.loads((out / "b.json").read_text(encoding="utf-8"))["status"] == "SUCCEEDED"


def test_served_inputs_kept_layer_runs_pruned_and_tools_recorded(tmp_path, monkeypatch):
    path = _manifest(tmp_path)
    _archive(tmp_path)
    row = json.loads(path.read_text(encoding="utf-8"))["tasks"][0]
    pruned = []
    monkeypatch.setattr(run, "prune_layer_runs", lambda layers: pruned.append(layers))
    args = run.parse_args([str(tmp_path), str(path), "--out", str(tmp_path / "out"), "--offline"])
    result = run.evaluate_live_task(tmp_path, row, args)
    tree = tmp_path / "data" / "repositories" / "trees" / (run.runner.key_of(row) + "-scip-inputs-v1")
    assert (tree / "pyproject.toml").exists()                       # SCIP reads repo config, as the server does
    assert len(pruned) == 1                                          # SCIP/LSP run folders do not pile up
    assert "resolver_report" in result["tools"] and "tsg" in result["tools"]
    run.prune_task(tmp_path, row)
    assert not tree.exists()


def test_lsp_is_only_scips_fallback_as_served(tmp_path):
    # Server (layer_configs): with SCIP and LSP both given, LSP runs only when SCIP is not ready.
    path = _manifest(tmp_path)
    (tmp_path / "s.js").write_text("", encoding="utf-8")
    (tmp_path / "l.js").write_text("", encoding="utf-8")
    args = run.parse_args([str(tmp_path), str(path), "--out", str(tmp_path / "out"),
                           "--scip-entry", str(tmp_path / "s.js"), "--lsp-entry", str(tmp_path / "l.js")])
    assert run.served_layers(args).lsp.fallback_only is True
    lsp_only = run.parse_args([str(tmp_path), str(path), "--out", str(tmp_path / "out"), "--lsp-entry", str(tmp_path / "l.js")])
    assert run.served_layers(lsp_only).lsp.fallback_only is False


def test_code_hash_covers_the_runner_folder(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "ablation_matrix").mkdir()
    (tmp_path / "ablation_matrix" / "b.py").write_text("y = 1\n", encoding="utf-8")
    first = run.code_hash(tmp_path)
    (tmp_path / "ablation_matrix" / "b.py").write_text("y = 2\n", encoding="utf-8")
    assert run.code_hash(tmp_path) != first


def test_stale_tree_pruned_before_spawn_and_run_file_per_manifest(tmp_path, monkeypatch):
    path = _manifest(tmp_path, ("a",))
    events = []
    monkeypatch.setattr(run, "prune_task", lambda root, row: events.append(("prune", row["instance_id"])))

    def fake_child(argv, timeout):
        events.append(("spawn", argv[-1]))
        out = tmp_path / "out" / "tasks" / f"{argv[-1]}.json"
        out.write_text(json.dumps({"instance_id": argv[-1], "status": "SUCCEEDED"}), encoding="utf-8")
        return 0, None, 1.0, 1.0

    monkeypatch.setattr(run, "run_child", fake_child)
    handlers = {}
    monkeypatch.setattr(run.signal, "signal", lambda number, handler: handlers.setdefault(number, handler))
    run.main([str(tmp_path), str(path), "--out", str(tmp_path / "out")])
    assert events[:2] == [("prune", "a"), ("spawn", "a")]
    assert (tmp_path / "out" / f"summary_run_{path.stem}.json").exists()
    assert handlers.get(run.signal.SIGTERM) is run._terminate
    with pytest.raises(SystemExit):
        run._terminate(run.signal.SIGTERM, None)


@POSIX
def test_interrupt_kills_the_child():
    tag = "vgar-swelive-interrupt-probe"
    real_sleep = run.time.sleep
    calls = []

    def interrupted(seconds):
        calls.append(seconds)
        if len(calls) == 2:
            raise KeyboardInterrupt
        real_sleep(seconds)

    run.time.sleep = interrupted
    try:
        with pytest.raises(KeyboardInterrupt):
            run.run_child([sys.executable, "-c", f"import time; time.sleep(60)  # {tag}"], timeout=60)
    finally:
        run.time.sleep = real_sleep
    assert subprocess.run(["pgrep", "-f", tag], capture_output=True, text=True).stdout.split() == []


@POSIX
def test_timeout_kills_a_grandchild_in_its_own_session():
    tag = "vgar-swelive-session-probe"
    child = ("import subprocess,sys; subprocess.run([sys.executable,'-c','import time; time.sleep(60)  # "
             f"{tag}'], start_new_session=True)")                   # like scip_resolver / lsp_resolver
    code, reason, _, _ = run.run_child([sys.executable, "-c", child], timeout=1)
    assert reason == "TimeoutExpired"
    real_sleep = run.time.sleep
    real_sleep(0.5)
    assert subprocess.run(["pgrep", "-f", tag], capture_output=True, text=True).stdout.split() == []
