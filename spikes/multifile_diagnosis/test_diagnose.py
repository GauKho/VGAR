"""Tests of the pure parts of the multi-file diagnosis spike (Task 1)."""
from __future__ import annotations

from diagnose import _summary, rows_for, shortest_hops


def test_shortest_hops_finds_two_step_path():
    adj = {"a": [("b", 1.0, "CALLS")], "b": [("a", 1.0, "CALLERS"), ("c", 0.9, "IMPORTS")],
           "c": [("b", 0.9, "IMPORTED_BY")]}
    assert shortest_hops(adj, {"a"}, {"c"}) == (2, ("CALLS", "IMPORTS"))
    assert shortest_hops(adj, {"a"}, {"c"}, max_hops=1) is None
    assert shortest_hops(adj, {"a"}, {"a"}) == (0, ())


def test_task_without_found_gold_uses_anchors_only():
    adjacency = {"x.py::f": [("y.py::g", 1.0, "CALLS")], "y.py::g": [("x.py::f", 1.0, "CALLERS")]}
    rows = rows_for(gold=["x.py", "y.py"], file_rank={}, adjacency=adjacency,
                    node_path={"x.py::f": "x.py", "y.py::g": "y.py"}, anchors={"x.py::f"})
    assert all(row["g1_file"] is None and row["hops_from_g1"] is None for row in rows)
    assert {row["gold_file"] for row in rows} == {"x.py", "y.py"}
    assert {row["gold_file"]: row["hops_from_anchors"] for row in rows} == {"x.py": 0, "y.py": 1}


def test_summary_does_not_count_missing_g1_as_unreached():
    rows = [
        {"instance_id": "with-g1", "gold_file": "y.py", "g1_file": "x.py", "candidate_file_rank": 3,
         "top100": True, "hops_from_g1": 1, "relations_from_g1": ["CALLS"], "hops_from_anchors": 1,
         "relations_from_anchors": ["CALLS"], "same_component": False, "same_dir": False},
        {"instance_id": "no-g1", "gold_file": "z.py", "g1_file": None, "candidate_file_rank": None,
         "top100": False, "hops_from_g1": None, "relations_from_g1": [], "hops_from_anchors": None,
         "relations_from_anchors": [], "same_component": False, "same_dir": False},
    ]
    summary = _summary(rows)
    assert summary["hops_from_g1"]["unreached"] == 0
    assert summary["hops_from_g1"]["no_g1"] == 1
    assert summary["hops_from_g1"]["1"] == 1
    assert summary["hops_from_anchors"]["unreached"] == 1
