"""Summary of the full R1 run: every pair of the spec is reported."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_r1_ablation as run


def _write(directory: Path, instance_id: str, values: dict[str, float], *,
           is_multi_file: bool | None = None,
           metrics: tuple[str, ...] = ("file_recall@5", "component_recall@5")) -> None:
    arms = {arm: {"metrics": {name: value for name in metrics}} for arm, value in values.items()}
    data = {"instance_id": instance_id, "status": "SUCCEEDED", "arms": arms}
    if is_multi_file is not None:
        data["is_multi_file"] = is_multi_file
    (directory / f"{instance_id}.json").write_text(json.dumps(data), encoding="utf-8")


def test_summary_reports_every_pair(tmp_path):
    (tmp_path / "tasks").mkdir()
    arms = run.ALL_ARMS
    _write(tmp_path / "tasks", "a", {arm: 0.0 for arm in arms} | {"task_trace": 1.0})
    _write(tmp_path / "tasks", "b", {arm: 1.0 for arm in arms})
    summary = run.summarize(tmp_path)
    assert set(summary["pairs"]) == {f"{c} - {b}" for c, b in run.PAIRS} and summary["pairs_missing"] == []
    pair = summary["pairs"]["task_trace - no_task_trace"]["file_recall@5"]
    assert pair["n"] == 2 and pair["mean_delta"] == 0.5 and pair["wins"] == 1
    assert summary["pairs"]["task_trace - no_task_trace"]["component_recall@5"]["mean_delta"] == 0.5
    assert summary["means"]["task_trace"]["file_recall@5"] == 1.0


def test_summary_lists_pairs_without_shared_tasks_as_missing(tmp_path):
    (tmp_path / "tasks").mkdir()
    arms = [arm for arm in run.ALL_ARMS if arm != "embedding"]   # a run without --embedding-model
    _write(tmp_path / "tasks", "a", {arm: 0.5 for arm in arms})
    summary = run.summarize(tmp_path)
    embedding = {f"{c} - {b}" for c, b in run.PAIRS if "embedding" in (c, b)}
    assert set(summary["pairs_missing"]) == embedding and not embedding & set(summary["pairs"])
    assert set(summary["pairs"]) | embedding == {f"{c} - {b}" for c, b in run.PAIRS}


def test_scip_and_lsp_options_turn_on_the_resolver_layers(tmp_path):
    scip, lsp = tmp_path / "index.js", tmp_path / "langserver.index.js"
    base = ["root", "m.json", "--out", "o", "--allow-fallback-counter"]
    layers = run.run_layers(run.parse_args(base + ["--scip-entry", str(scip), "--scip-timeout", "2700",
                                                   "--lsp-entry", str(lsp), "--lsp-max-requests", "2000"]))
    assert str(scip.resolve()) in layers.scip.command and layers.scip.timeout_seconds == 2700
    assert str(lsp.resolve()) in layers.lsp.command and layers.lsp.max_requests == 2000
    assert layers.lsp.fallback_only is True   # as the server's layer_configs: LSP only when SCIP is not ready
    assert run.run_layers(run.parse_args(base + ["--lsp-entry", str(lsp)])).lsp.fallback_only is False
    assert not run.run_layers(run.parse_args(base)).any_optional


def test_graph_build_receives_scip_and_lsp(tmp_path, monkeypatch):
    import vgar.graph.builder as builder_module
    from vgar.graph.layer_config import LayerConfigs

    seen = {}

    class Builder:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        def build(self, tree):
            return {"nodes": [], "edges": [], "graph_version": "v", "statistics": {"resolver": {}}}

    monkeypatch.setattr(builder_module, "PythonGraphBuilder", Builder)
    tree = tmp_path / "tree"
    tree.mkdir()
    row = {"repo": "o/r", "base_commit": "c" * 40}
    run.runner.load_or_build_graph(tmp_path, row, tree, rebuild=True, builder_hash="h",
                                   layers=LayerConfigs(scip="SCIP", lsp="LSP"))
    assert seen["scip"] == "SCIP" and seen["lsp"] == "LSP"


def test_arms_option_runs_only_those_graph_arms_and_no_text():
    base = ["root", "m.json", "--out", "o", "--allow-fallback-counter"]
    assert run.arms_for(run.parse_args(base + ["--arms", "task_trace_rt1,task_trace"])) == (("task_trace_rt1", "task_trace"), False)
    assert run.arms_for(run.parse_args(base)) == (run.GRAPH_ARMS, True)
    with pytest.raises(SystemExit):
        run.parse_args(base + ["--arms", "no_such_arm"])


def test_task_result_records_is_multi_file(tmp_path, monkeypatch):
    # Only the flag recording is under test: every heavy collaborator is replaced so no graph is built.
    patch = "--- a/pkg/mod.py\n+++ b/pkg/mod.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
    row = {"instance_id": "t", "repo": "o/r", "base_commit": "c" * 40, "problem_statement": "fix it",
           "gold_patch_path": "gold.patch", "patch_hash": run.runner.sha256(patch),
           "query_hash": run.runner.sha256("fix it"), "is_multi_file": True}
    (tmp_path / "gold.patch").write_text(patch, encoding="utf-8")
    monkeypatch.setattr(run, "read_repository_sources",
                        lambda row, root, network: ({}, {"cache_path": tmp_path / "archive.tgz"}))
    monkeypatch.setattr(run, "extract_python_tree", lambda *args, **kwargs: {})
    monkeypatch.setattr(run.runner, "load_or_build_graph",
                        lambda *args, **kwargs: ({"nodes": [], "edges": []},
                                                 {"build_seconds": 0.0, "nodes": 0, "edges": 0, "graph_version": "v"}))
    monkeypatch.setattr(run, "variant_outputs", lambda *args, **kwargs: {
        "task_trace": {"candidates": [], "anchors": [], "seconds": 0.0, "context": {}}})
    monkeypatch.setattr(run, "evaluate_graph_task", lambda *args, **kwargs: {
        "status": "SUCCEEDED", "gold": {"gold_files": []},
        "arms": {"task_trace": {"metrics": {}, "ranked": []}}})
    monkeypatch.setattr(run, "native_context_metrics", lambda *args, **kwargs: {})
    monkeypatch.setattr(run, "component_metrics", lambda *args, **kwargs: {})
    args = run.parse_args(["root", "m.json", "--out", "o", "--allow-fallback-counter",
                           "--arms", "task_trace", "--offline"])
    result = run.evaluate_task(tmp_path, row, args, "h", lambda text: len(text), "test")
    assert result["is_multi_file"] is True


def test_multifile_family_uses_only_multi_file_tasks(tmp_path):
    (tmp_path / "tasks").mkdir()
    metrics = run.MULTIFILE_METRICS
    better = {"task_trace": 0.0, "task_trace_expand": 1.0}   # expand wins by 1.0
    worse = {"task_trace": 1.0, "task_trace_expand": 0.0}    # expand loses by 1.0
    _write(tmp_path / "tasks", "mf_a", better, is_multi_file=True, metrics=metrics)
    _write(tmp_path / "tasks", "mf_b", better, is_multi_file=True, metrics=metrics)
    _write(tmp_path / "tasks", "single", worse, is_multi_file=False, metrics=metrics)
    summary = run.summarize(tmp_path)
    pair = summary["multifile"]["task_trace_expand - task_trace"]
    assert set(pair) == set(metrics)
    assert pair["file_all_gold@10"]["mean_delta"] == 1.0 and "p_holm" in pair["file_all_gold@10"]
    assert summary["multifile_family"]["size"] == 2 and summary["multifile_family"]["missing"] == []


def test_multifile_missing_cell_stays_in_family_with_p_one(tmp_path):
    (tmp_path / "tasks").mkdir()
    _write(tmp_path / "tasks", "mf", {"task_trace": 0.0, "task_trace_expand": 1.0},
           is_multi_file=True, metrics=("file_all_gold@10",))   # packed_all_gold_files_in_context absent for both arms
    _write(tmp_path / "tasks", "single", {"task_trace": 1.0, "task_trace_expand": 0.0},
           is_multi_file=False, metrics=("file_all_gold@10", "packed_all_gold_files_in_context"))   # single-file
    summary = run.summarize(tmp_path)
    pair = summary["multifile"]["task_trace_expand - task_trace"]
    cell = pair["packed_all_gold_files_in_context"]
    assert cell["p"] == 1.0 and cell["p_holm"] == 1.0
    assert "mean_delta" not in cell and "ci95" not in cell
    assert pair["file_all_gold@10"]["mean_delta"] == 1.0   # present cell unaffected; single-file task excluded
    assert summary["multifile_family"]["size"] == 2
    assert "task_trace_expand - task_trace|packed_all_gold_files_in_context" in summary["multifile_family"]["missing"]


def test_arm_flags_json_merges_into_arm_flags(tmp_path):
    path = tmp_path / "grid_1.json"
    path.write_text(json.dumps({"task_trace_expand": {"expansion_seeds": 3, "expansion_decay": 0.8},
                                "task_trace": {"max_hops": 3}}), encoding="utf-8")
    base = ["root", "m.json", "--out", "o", "--allow-fallback-counter", "--use-variable-references"]
    flags = run.arm_flags(run.parse_args(base + ["--arm-flags-json", str(path)]))
    assert flags["task_trace"] == {"use_variable_references": True, "max_hops": 3}
    assert flags["task_trace_expand"] == {"expansion_seeds": 3, "expansion_decay": 0.8}
    path.write_text(json.dumps({"task_trace": {"use_variable_references": False}}), encoding="utf-8")
    assert run.arm_flags(run.parse_args(base + ["--arm-flags-json", str(path)])) == {
        "task_trace": {"use_variable_references": False}}


def test_i1_multifile_summary_compares_graph_with_same_directory():
    import run_i1_multifile

    rows = [{"others": ["b.py", "c.py"], "reached": ["b.py"], "same_dir_reached": [], "region_files": 4,
             "same_dir_files": 2},
            {"others": ["a.py"], "reached": [], "same_dir_reached": ["a.py"], "region_files": 0, "same_dir_files": 6}]
    summary = run_i1_multifile.summarize(rows)
    assert summary["graph_reach"] == 0.25 and summary["same_dir_reach"] == 0.5
    assert summary["graph_any"] == 1 and summary["same_dir_any"] == 1 and summary["median_graph_region_files"] == 2
    assert run_i1_multifile.summarize([])["graph_reach"] is None
