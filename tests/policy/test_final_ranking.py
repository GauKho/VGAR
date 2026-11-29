"""Final scoring policy contracts, no weights or GPU."""
import json
import pytest

from vgar_policy.final_ranking import final_pool, select_scored, rank_final, INSTRUCTION


def choice(*functions):
    return {'kind': 'final', 'text': json.dumps({'files': ['sample.py'], 'functions': list(functions)})}


def test_only_single_function_answers_compete_not_long_union_lists():
    a, b = choice('sample.py::getter'), choice('sample.py::save')
    values = final_pool([a, choice('sample.py::getter', 'sample.py::save'), b, a,
        {'kind': 'tool', 'name': 'search_symbols', 'text': 'tool'}])
    assert len(values) == 2 and {x['text'] for x in values} == {a['text'], b['text']}


def test_full_model_score_can_override_first_greedy_candidate():
    a, b = choice('sample.py::getter'), choice('sample.py::save')
    selected, scores = select_scored([a,b], [0.8,0.2])
    assert selected == b and scores[0]['text'] == b['text']
    assert scores[0]['rank'] == 1


def test_ties_are_independent_of_graph_insertion_order():
    a, b = choice('sample.py::getter'), choice('sample.py::save')
    first, _ = select_scored([a,b], [0.5,0.5])
    reverse, _ = select_scored([b,a], [0.5,0.5])
    assert first == reverse


@pytest.mark.parametrize('scores', [[float('nan'),0.2],[float('inf'),0.2],[0.2]])
def test_invalid_scores_cannot_silently_select_a_function(scores):
    with pytest.raises(ValueError): select_scored([choice('a'),choice('b')], scores)


def test_single_function_does_not_load_a_model_or_add_forward_passes():
    selected, receipt = rank_final(object(), [], [], [choice('a')])
    assert selected is None and receipt['forward_passes'] == 0


def test_instruction_is_generic_not_a_case_specific_gold_hint():
    assert 'save_session' not in INSTRUCTION and 'get' not in INSTRUCTION
    assert 'source already observed' in INSTRUCTION
