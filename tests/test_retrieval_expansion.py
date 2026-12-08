"""Second-round graph expansion: opt-in config fields, off by default (spec 2026-12-08)."""
from __future__ import annotations

import pytest

from vgar.contracts.error import InvalidLimitError, InvalidQueryError
from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.retrieval import GraphContextRetriever, RetrievalConfig, ranking_config_hash
from test_graph_retrieval import FROZEN_RANKING_HASH


def test_expansion_fields_off_keep_frozen_hash():
    assert ranking_config_hash(RetrievalConfig()) == FROZEN_RANKING_HASH
    assert ranking_config_hash(RetrievalConfig(use_result_expansion=True, expansion_relations=("CALLS",))) != FROZEN_RANKING_HASH

@pytest.mark.parametrize("field,value", [("expansion_seeds", 0), ("expansion_decay", 1.5),
                                         ("expansion_relations", ("NOT_A_RELATION",)),
                                         ("expansion_relations", ("COMPONENT_DEPENDENT",)),
                                         ("use_result_expansion", 1)])
def test_expansion_fields_are_validated(field, value):
    with pytest.raises((InvalidLimitError, InvalidQueryError)):
        RetrievalConfig(**{field: value})


def test_expansion_relations_accepts_adjacency_relation_name():
    assert RetrievalConfig(expansion_relations=("CALLS",)).expansion_relations == ("CALLS",)


SIMPLE_FILES = {
    "a.py": "from b import checkout_items\n\n\ndef checkout():\n    return checkout_items()\n",
    "b.py": "from c import checkout_sum\n\n\ndef checkout_items():\n    return checkout_sum()\n",
    "c.py": "def checkout_sum():\n    return 1\n",
}
# a.py still calls b.py and b.py still calls c.py; checkout_helper gives the top result a
# second, stronger route to b.checkout_items than checkout's own weakened call.
BOOST_FILES = {
    **SIMPLE_FILES,
    "a.py": (
        "from b import checkout_items\n\n\n"
        "def checkout():\n    checkout_helper()\n    return checkout_items()\n\n\n"
        "def checkout_helper():\n    return checkout_items()\n"
    ),
}


def _repo(tmp_path, *, boost=False):
    root = tmp_path / "repo"
    root.mkdir(parents=True)
    for path, text in (BOOST_FILES if boost else SIMPLE_FILES).items():
        (root / path).write_text(text, encoding="utf-8")
    document = PythonGraphBuilder(repo_key="t/expansion", repository_revision="rev").build(root)
    return root, document


def _node_id(document, qualified_name):
    return next(node["id"] for node in document["nodes"] if node["qualified_name"] == qualified_name)


def _weaken_call(document, caller, callee, confidence):
    parents = {edge["target_id"]: edge for edge in document["edges"] if edge["type"] == "CONTAINS"}
    qualified = {node["id"]: node["qualified_name"] for node in document["nodes"]}
    for edge in document["edges"]:
        parent = parents.get(edge["source_id"])
        if (edge["type"] == "CALLS" and parent is not None
                and qualified[parent["source_id"]] == caller
                and qualified[edge["target_id"]] == callee):
            edge["confidence"] = confidence
            return
    raise AssertionError(f"no CALLS edge {caller} -> {callee}")


class _RecordingTrace:
    def __init__(self):
        self.events = []

    def emit(self, event, **fields):
        self.events.append((event, fields))


def _retrieve(root, document, *, anchor_ids=None, include=None, trace=None, **flags):
    retriever = GraphContextRetriever(
        document, root, count_tokens=lambda text: len(text) // 4, counter_label="test",
        config=RetrievalConfig(**flags), trace=trace,
    )
    anchors = [_node_id(document, "a.checkout")] if anchor_ids is None else anchor_ids
    return retriever.retrieve(anchors, 12000, issue_text="checkout fails", include=include)


def _candidate_paths(root, document, **flags):
    return [candidate["path"] for candidate in _retrieve(root, document, **flags).candidates]


def test_expansion_reaches_a_file_one_step_past_the_top_result(tmp_path):
    root, document = _repo(tmp_path)
    off = _candidate_paths(root, document, max_hops=1)
    on = _candidate_paths(root, document, max_hops=1, use_result_expansion=True, expansion_seeds=2,
                          expansion_relations=("CALLS",))
    assert "c.py" not in off and "c.py" in on


def test_expansion_never_lowers_existing_state(tmp_path):
    root, document = _repo(tmp_path, boost=True)
    _weaken_call(document, "a.checkout", "b.checkout_items", 0.7)
    flags = dict(max_hops=1, use_result_expansion=True, expansion_seeds=2, expansion_decay=1.0,
                 expansion_relations=("CALLS",), expansion_boost_existing=True)
    off = _retrieve(root, document, max_hops=1)
    on = _retrieve(root, document, **flags)
    off_by_id = {candidate["node_id"]: candidate for candidate in off.candidates}
    on_by_id = {candidate["node_id"]: candidate for candidate in on.candidates}
    common = set(off_by_id) & set(on_by_id)
    assert common
    for node_id in common:
        assert on_by_id[node_id]["graph_distance"] <= off_by_id[node_id]["graph_distance"]
        assert on_by_id[node_id]["confidence"] >= off_by_id[node_id]["confidence"]
    # The common node below is actually boosted, so the comparison covered the raise path too.
    boosted = _node_id(document, "b.checkout_items")
    assert on_by_id[boosted]["confidence"] > off_by_id[boosted]["confidence"]


def test_expansion_with_no_candidates_is_noop(tmp_path):
    root, document = _repo(tmp_path)
    flags = dict(max_hops=1, use_result_expansion=True, expansion_seeds=2, expansion_decay=1.0,
                 expansion_relations=("CALLS",), expansion_boost_existing=True)
    off = _retrieve(root, document, anchor_ids=[], max_hops=1)
    on = _retrieve(root, document, anchor_ids=[], **flags)
    assert off.candidates == on.candidates == []
    assert off.context.items == on.context.items == []
    assert off.context.anchor_ids == on.context.anchor_ids == []


def test_expansion_respects_include(tmp_path):
    root, document = _repo(tmp_path)
    flags = dict(max_hops=1, use_result_expansion=True, expansion_seeds=2,
                 expansion_relations=("CALLS",))
    without_include = _candidate_paths(root, document, **flags)
    with_include = _candidate_paths(root, document, include=lambda node: node["path"] != "c.py", **flags)
    assert "c.py" in without_include
    assert "c.py" not in with_include
    assert "b.py" in with_include


def test_expansion_respects_max_candidates(tmp_path):
    root, document = _repo(tmp_path)
    functions_only = lambda node: node["type"] == "Function"  # noqa: E731 - matches existing test style
    flags = dict(max_hops=1, use_result_expansion=True, expansion_seeds=2,
                 expansion_relations=("CALLS",), include=functions_only)
    at_cap = _retrieve(root, document, max_candidates=2, **flags)
    assert len(at_cap.candidates) <= 2
    assert all(candidate["path"] != "c.py" for candidate in at_cap.candidates)
    # The same run with room for one more candidate shows the cap, not the graph, blocked c.py.
    with_room = _retrieve(root, document, max_candidates=3, **flags)
    assert len(with_room.candidates) <= 3
    assert any(candidate["path"] == "c.py" for candidate in with_room.candidates)


def test_boost_existing_raises_a_neighbour_of_the_top_result(tmp_path):
    root, document = _repo(tmp_path, boost=True)
    _weaken_call(document, "a.checkout", "b.checkout_items", 0.7)
    boosted = _node_id(document, "b.checkout_items")
    trace = _RecordingTrace()
    off = _retrieve(root, document, max_hops=1)
    on = _retrieve(root, document, max_hops=1, use_result_expansion=True, expansion_seeds=2,
                   expansion_decay=1.0, expansion_relations=("CALLS",),
                   expansion_boost_existing=True, trace=trace)
    off_candidate = next(candidate for candidate in off.candidates if candidate["node_id"] == boosted)
    on_candidate = next(candidate for candidate in on.candidates if candidate["node_id"] == boosted)
    assert on_candidate["graph_distance"] == off_candidate["graph_distance"] == 1
    assert on_candidate["confidence"] > off_candidate["confidence"]
    assert any(step.startswith("RESULT_EXPANSION:CALLS:")
               and step.endswith(f"->{boosted}") for step in on_candidate["graph_rationale"])
    expansions = [fields for event, fields in trace.events if event == "retrieval_result_expansion"]
    assert len(expansions) == 1
    assert expansions[0]["node_id"] == boosted


def test_default_ranking_unchanged(tmp_path):
    root, document = _repo(tmp_path)
    default = _retrieve(root, document, max_hops=1)
    off = _retrieve(root, document, max_hops=1, use_result_expansion=False, expansion_seeds=2,
                    expansion_decay=0.8, expansion_relations=("CALLS",),
                    expansion_boost_existing=True)
    assert off.candidates == default.candidates


def test_expanded_node_inherits_issue_relevance_like_a_walk(tmp_path):
    # c.py shares no word with the issue, so only relevance inherited along CALLS can score it.
    files = {**SIMPLE_FILES, "b.py": "from c import compute_total\n\n\ndef checkout_items():\n    return compute_total()\n",
             "c.py": "def compute_total():\n    return 1\n"}
    root = tmp_path / "repo"
    root.mkdir()
    for path, text in files.items():
        (root / path).write_text(text, encoding="utf-8")
    document = PythonGraphBuilder(repo_key="t/expansion", repository_revision="rev").build(root)
    target = _node_id(document, "c.compute_total")
    walked = next(c for c in _retrieve(root, document, max_hops=2).candidates if c["node_id"] == target)
    expanded = next(c for c in _retrieve(root, document, max_hops=1, use_result_expansion=True, expansion_seeds=2,
                                         expansion_relations=("CALLS",)).candidates if c["node_id"] == target)
    assert walked["graph_distance"] == expanded["graph_distance"] == 2
    assert walked["features"]["task_similarity"] > 0
    assert expanded["features"]["task_similarity"] == pytest.approx(walked["features"]["task_similarity"])


def test_boost_never_lowers_inherited_relevance(tmp_path):
    root, document = _repo(tmp_path, boost=True)
    _weaken_call(document, "a.checkout", "b.checkout_items", 0.7)
    boosted = _node_id(document, "b.checkout_items")
    off = next(c for c in _retrieve(root, document, max_hops=1).candidates if c["node_id"] == boosted)
    on = next(c for c in _retrieve(root, document, max_hops=1, use_result_expansion=True, expansion_seeds=2,
                                   expansion_decay=1.0, expansion_relations=("CALLS",),
                                   expansion_boost_existing=True).candidates if c["node_id"] == boosted)
    assert on["features"]["task_similarity"] >= off["features"]["task_similarity"]
    assert on["relevance_score"] >= off["relevance_score"]
