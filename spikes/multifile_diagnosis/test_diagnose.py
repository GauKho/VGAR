"""Tests of the pure parts of the multi-file diagnosis spike (Task 1)."""
from __future__ import annotations

from diagnose import rows_for, shortest_hops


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
