"""xLAM host contracts; CPU only, no model weights."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from vgar_policy.bridge import READ_SOURCE
from vgar_policy.xlam_tools import choices, XlamToolModel,issue_queries,lexical_score

NODE='vgar:repo:python:function:sample.py:sample.target'
CODE='def target(value):\n    total = value + 1\n    return total\n'
TOOLS=[{'type':'function','function':{'name':'search_symbols','description':'Search symbols',
    'parameters':{'type':'object','properties':{'query':{'type':'string'},'limit':{'type':'integer'}},'required':['query']}}},
    {'type':'function','function':{'name':'get_related_context','description':'Read related context',
    'parameters':{'type':'object','properties':{'anchor_ids':{'type':'array','items':{'type':'string'}},
        'budget_tokens':{'type':'integer'}},'required':['anchor_ids']}}},
    {'type':'function','function':{'name':'find_task_anchors','description':'Find issue anchors',
    'parameters':{'type':'object','properties':{}}}},READ_SOURCE]


@pytest.fixture
def repo(tmp_path):
    (tmp_path/'sample.py').write_text(CODE,encoding='utf-8');return tmp_path


def history():
    return [{'role':'system','content':'Original host rules'}, {'role':'user','content':'Fix `target` in sample.py'},
        {'role':'assistant','content':'','tool_calls':[{'function':{'name':'search_symbols','arguments':{'query':'target','limit':20}}}]},
        {'role':'tool','name':'search_symbols','content':json.dumps({'status':'PASS','data':{'symbols':[
            {'symbol_id':NODE,'path':'sample.py','kind':'function','name':'target','declaration_lines':[1,3]}]}})}]


def read(start,end):
    return {'role':'tool','name':'read_source','content':json.dumps({'status':'PASS','data':{
        'path':'sample.py','lines':[start,end],'snippet':'\n'.join(CODE.splitlines()[start-1:end])}})}


def test_issue_only_initial_actions_have_no_invented_id_or_finish(repo):
    result=choices(history()[:2],TOOLS,repo)
    assert result and all(c['kind']=='tool' for c in result)
    assert not any('anchor_ids' in c['arguments'] for c in result)


def test_duplicate_removed_and_public_declaration_read_offered(repo):
    result=choices(history(),TOOLS,repo)
    assert any(c['name']=='read_source' and c['arguments']=={'path':'sample.py','start_line':1,'end_line':3} for c in result)
    assert not any(c['name']=='search_symbols' and c['arguments']['query']=='target' for c in result)
    assert all(c['kind']!='final' for c in result)
    assert all(c['name']=='read_source' for c in result)


def test_issue_bootstrap_prioritizes_repository_names_over_exception_names():
    assert issue_queries('Require a non-empty name for Blueprints. A Blueprint with an empty name should raise ValueError.')[0]=='Blueprint'
    assert issue_queries('Config.from_prefixed_env raises TypeError')[0]=='Config.from_prefixed_env'


def test_class_query_does_not_prefer_unrelated_property_or_suffix_match():
    issue='Require a non-empty name for Blueprints. A Blueprint must have a name.'
    assert lexical_score('flask.blueprints.Blueprint.__init__',issue)>lexical_score('flask.wrappers.Request.blueprint',issue)
    assert lexical_score('flask.blueprints.Blueprint.__init__',issue)>lexical_score('flask.app.Flask.register_blueprint',issue)


def test_continuation_uses_actual_read_coverage_and_no_premature_finish(repo):
    result=choices(history()+[read(1,2)],TOOLS,repo)
    assert any(c['name']=='read_source' and c['arguments']['start_line']==3 for c in result)
    assert not any(c['kind']=='final' for c in result)


def test_finish_requires_source_validation_and_whole_body(repo):
    result=choices(history()+[read(1,3)],[],repo)
    assert len(result)==1 and result[0]['name']=='finish_retrieval'
    assert result[0]['answer']=={'files':['sample.py'],'functions':['sample.py::sample.target']}
    invalid=read(1,3);value=json.loads(invalid['content']);value['data']['snippet']='invented source'
    invalid['content']=json.dumps(value)
    assert choices(history()+[invalid],[],repo)[0]['answer']=={'files':[],'functions':[]}


def test_unknown_outside_path_never_becomes_read_candidate(repo):
    messages=history();value=json.loads(messages[-1]['content']);value['data']['symbols'][0]['path']='../secret.py'
    messages[-1]['content']=json.dumps(value)
    assert not any(c['name']=='read_source' for c in choices(messages,TOOLS,repo))


def test_xlam_view_is_two_messages_with_real_observation_and_finish_schema(repo):
    class Backend:
        cfg=SimpleNamespace(repo_root=str(repo),context_tokens=3072,max_new_tokens=192)
        def prompt_tokens(self,messages,tools):return len(json.dumps([messages,tools]).split())
    model=XlamToolModel(Backend(),repo)
    viewed,tools=model.view(history()+[read(1,3)],TOOLS)
    assert [m['role'] for m in viewed]==['system','user']
    assert 'Fix `target` in sample.py' in viewed[1]['content'] and CODE.splitlines()[1] in viewed[1]['content']
    assert tools[-1]['function']['name']=='finish_retrieval'
    assert len(TOOLS)==4
