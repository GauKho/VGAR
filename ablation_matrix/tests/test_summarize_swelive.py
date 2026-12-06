"""SWE-bench-Live summary tables (spec 2026-12-06 §5.3, §5.4)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import summarize_swelive as summary_module


def _task(directory: Path, instance_id: str, *, status: str = "SUCCEEDED", files: int = 1, seen: bool = False,
          recall: float = 1.0, packed: float = 1.0, ranked: tuple[str, ...] = ("a.py",), gold: tuple[str, ...] = ("a.py",),
          builder_hash: str = "h1", repo: str = "o/r") -> None:
    record = {"instance_id": instance_id, "repo": repo, "stage": 1, "is_multi_file": files >= 2, "n_source_files": files,
              "seen_in_dev": seen, "status": status, "builder_hash": builder_hash, "wall_seconds": 5.0,
              "peak_rss_mb": 100.0}
    if status == "SUCCEEDED":
        metrics = {"file_recall@5": recall, "packed_gold_file_in_context": packed, "anchor_count": 2,
                   "retrieve_seconds": 0.1, "context_tokens": 3900}
        record |= {"metrics": {"4000": metrics, "12000": metrics}, "ranked": [{"path": p} for p in ranked],
                   "gold": {"gold_files": list(gold)}, "graph": {"build_seconds": 2.0, "nodes": 10, "edges": 20},
                   "source_file_count": 50, "layer_status": {"scip": {"status": "ready"}, "lsp": {"status": "off"}},
                   "i1": {"task_id": instance_id, "status": "NO_SOURCE_CHANGE", "f2p_total": 0, "f2p_measurable": 0,
                          "test_patch_files": 0}}
    else:
        record |= {"error_class": "RuntimeError", "error": "404"}
    (directory / "tasks").mkdir(parents=True, exist_ok=True)
    (directory / "tasks" / f"{instance_id}.json").write_text(json.dumps(record), encoding="utf-8")


def test_failed_task_is_zero_in_main_table(tmp_path):
    _task(tmp_path, "a")
    _task(tmp_path, "b", status="FAILED")
    result = summary_module.summarize(tmp_path)
    main = result["r1"]["4000"]["main"]["all"]["file_recall@5"]
    succeeded = result["r1"]["4000"]["succeeded"]["all"]["file_recall@5"]
    assert (main["mean"], main["n"]) == (0.5, 2) and (succeeded["mean"], succeeded["n"]) == (1.0, 1)
    assert "context_tokens" not in result["r1"]["4000"]["main"]["all"]          # cost metrics: succeeded table only
    assert result["robustness"]["failed_by_error"] == {"RuntimeError": 1}


def test_no_source_task_is_counted_not_averaged(tmp_path):
    _task(tmp_path, "a")
    _task(tmp_path, "c", files=0, recall=0.0)
    result = summary_module.summarize(tmp_path)
    assert result["n_no_source"] == 1 and result["r1"]["4000"]["main"]["all"]["file_recall@5"]["n"] == 1


def test_mixed_builder_hash_is_refused(tmp_path):
    _task(tmp_path, "a", builder_hash="h1")
    _task(tmp_path, "b", builder_hash="h2")
    with pytest.raises(ValueError, match="h1.*h2"):
        summary_module.summarize(tmp_path)


def test_all_gold_metrics_are_quality_and_none_stays_out(tmp_path):
    # R1 gives None for all-gold metrics when a task has no gold file (only new files): excluded, not 0
    _task(tmp_path, "a")
    _task(tmp_path, "n")
    for name, value in (("a", 1.0), ("n", None)):
        record_path = tmp_path / "tasks" / f"{name}.json"
        record = json.loads(record_path.read_text(encoding="utf-8"))
        for metrics in record["metrics"].values():
            metrics.update({"file_all_gold@5": value, "packed_all_gold_files_in_context": value})
        record_path.write_text(json.dumps(record), encoding="utf-8")
    main = summary_module.summarize(tmp_path)["r1"]["4000"]["main"]["all"]
    assert main["file_all_gold@5"]["n"] == 1 and main["packed_all_gold_files_in_context"]["mean"] == 1.0
    assert summary_module.is_quality("file_all_gold@5")


def test_strata_split_multi_single_seen_new(tmp_path):
    _task(tmp_path, "m", files=2, seen=True, recall=0.0)
    _task(tmp_path, "s1", files=1)
    _task(tmp_path, "s2", files=1, seen=True)
    r1 = summary_module.summarize(tmp_path)["r1"]["4000"]
    counts = {name: r1["main"][name]["file_recall@5"]["n"] for name in ("all", "multi", "single", "seen", "new")}
    assert counts == {"all": 3, "multi": 1, "single": 2, "seen": 2, "new": 1}
    diff = r1["multi_minus_single"]["file_recall@5"]
    assert diff["mean_delta"] == -1.0 and len(diff["ci95"]) == 2


def test_cli_writes_summary_files(tmp_path):
    _task(tmp_path, "a")
    assert summary_module.main([str(tmp_path)]) == 0
    assert (tmp_path / "summary.json").exists() and (tmp_path / "build_time.csv").read_text(encoding="utf-8").count("\n") == 2
    assert "file_recall@5" in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_summarize_reads_a_real_runner_record(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import run_swelive_eval as run
    import test_run_swelive_eval as fixtures

    path = fixtures._manifest(tmp_path)
    fixtures._archive(tmp_path)
    row = json.loads(path.read_text(encoding="utf-8"))["tasks"][0]
    args = run.parse_args([str(tmp_path), str(path), "--out", str(tmp_path / "out"), "--offline"])
    record = run.evaluate_live_task(tmp_path, row, args) | {"wall_seconds": 3.0, "peak_rss_mb": 50.0}
    (tmp_path / "out" / "tasks").mkdir(parents=True)
    (tmp_path / "out" / "tasks" / "a.json").write_text(json.dumps(record), encoding="utf-8")
    result = summary_module.summarize(tmp_path / "out")
    assert result["r1"]["4000"]["main"]["multi"]["file_recall@5"]["n"] == 1
    assert result["trace"]["multi"] is not None and result["i1"]["multi"]["n_tasks"] == 1
    assert result["robustness"]["resolver"] == {"no_resolver": 1}         # fixture run: no SCIP/LSP entry
    assert summary_module.main([str(tmp_path / "out")]) == 0
