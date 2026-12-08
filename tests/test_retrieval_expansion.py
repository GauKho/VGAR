"""Second-round graph expansion: opt-in config fields, off by default (spec 2026-12-08)."""
from __future__ import annotations

import pytest

from vgar.contracts.error import InvalidLimitError, InvalidQueryError
from vgar.graph.retrieval import RetrievalConfig, ranking_config_hash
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
