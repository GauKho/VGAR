"""Live metrics must be read-only, scoped and use the provider ledger."""
import json
from pathlib import Path
import sqlite3
import time

import pytest

from vgar_policy.telemetry import latest_snapshot,merged_seconds,snapshot


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding='utf-8')


@pytest.fixture
def run(tmp_path):
    run=tmp_path/'runtime/mcp-sessions/client';run.mkdir(parents=True)
    save(run/'policy-config.json',{'runtime_root':str(tmp_path/'runtime')})
    save(run/'opencode-config.json',{'mcp':{'servers':{'vgar-policy':{},'vgar-graph':{}}}})
    con=sqlite3.connect(run/'opencode.db')
    con.executescript('''CREATE TABLE session_v2(id,directory,model,tokens_input,tokens_output,tokens_reasoning,tokens_cache_read,tokens_cache_write,time_busy,time_idle,parent_id,time_created);
      CREATE TABLE session_message(session_id,type,time_created,data);
      CREATE TABLE session_part(session_id,type,data);''')
    for session in ('selected','other'):
        con.execute('INSERT INTO session_v2 VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
            (session,'repo',json.dumps({'id':'big-pickle','providerID':'opencode'}),120,30,9,1000,0,1000,7000,None,1000))
        con.execute('INSERT INTO session_message VALUES(?,?,?,?)',(session,'user',1000,'{}'))
    for start,end in ((1000,3000),(2000,4000),(6000,7000)):
        con.execute('INSERT INTO session_message VALUES(?,?,?,?)',('selected','assistant',start,json.dumps({'time':{'created':start,'completed':end},'tokens':{'input':1}})))
    con.commit();con.close();return run


def add_tool(run,session,identity,cached=False):
    part={'name':'vgar-policy_retrieve_code','state':{'status':'completed','content':[{'type':'text','text':json.dumps({'run_id':identity,'cached':cached,'fallback_required':False})}]}}
    c=sqlite3.connect(run/'opencode.db');c.execute('INSERT INTO session_part VALUES(?,?,?)',(session,'tool',json.dumps(part)));c.commit();c.close()


def worker(run,identity,client='client'):
    folder=run.parents[1]/'runs'/identity
    save(folder/'request.json',{'client_session':client,'issue':'issue'})
    save(folder/'result.json',{'status':'HANDOFF_READY_FOR_REVIEW','total_seconds':25,
        'metrics':{'prompt_tokens':400,'completion_tokens':50,'generation_seconds':10,'tool_call_attempts':2,'tool_errors':0}})


def test_provider_totals_and_processing_intervals_exclude_idle_and_overlap(run):
    before=(run/'opencode.db').read_bytes();data=snapshot(run,'selected',now=100)
    assert data['coding']['tokens']['input']==120  # not the three message token values
    assert data['coding']['processing_seconds']==4 and data['coding']['span_seconds']==6
    assert data['coding']['busy'] is False and data['read_only']
    assert (run/'opencode.db').read_bytes()==before


def test_policy_counts_only_selected_session_and_deduplicates_cached_response(run):
    identity='20261129T010000-1234abcd';worker(run,identity)
    add_tool(run,'selected',identity);add_tool(run,'selected',identity,True)
    other='20261129T010001-2234abcd';worker(run,other);add_tool(run,'other',other)
    p=snapshot(run,'selected')['policy']
    assert p['requests']==2 and p['model_runs']==1 and p['cached_responses']==1
    assert p['prompt_tokens']==400 and p['wall_seconds']==25


def test_cached_handoff_from_another_session_is_not_charged_again(run):
    identity='20261129T010000-1234abcd';worker(run,identity);add_tool(run,'selected',identity,True)
    p=snapshot(run,'selected')['policy'];assert p['model_runs']==0 and p['prompt_tokens']==0


def test_worker_from_other_client_is_never_included(run):
    identity='20261129T010000-1234abcd';worker(run,identity,client='unrelated-client');add_tool(run,'selected',identity)
    assert snapshot(run,'selected')['policy']['model_runs']==0


def test_off_preserves_vgar_but_no_policy_is_read(run):
    save(run/'opencode-config.json',{'mcp':{'servers':{'vgar-graph':{}}}})
    report=snapshot(run,'selected');assert report['vgar_enabled'] and not report['policy']['enabled']


def test_pending_trace_uses_same_issue_client_and_call_time(run):
    now=time.time();identity='20261129T010000-1234abcd';folder=run.parents[1]/'runs'/identity
    save(folder/'request.json',{'client_session':run.name,'issue':'pending issue'})
    (folder/'trace.jsonl').write_text(json.dumps({'phase':'model_output','usage':{'prompt_tokens':42,'completion_tokens':7,'seconds':1.5}})+'\n{partial',encoding='utf-8')
    part={'name':'vgar-policy_retrieve_code','time':{'ran':now*1000},'state':{'status':'running','input':{'issue':'pending issue'}}}
    c=sqlite3.connect(run/'opencode.db');c.execute('INSERT INTO session_part VALUES(?,?,?)',('selected','tool',json.dumps(part)));c.commit();c.close()
    p=snapshot(run,'selected',now+2)['policy'];assert p['pending_runs']==1 and p['prompt_tokens']==42


def test_missing_db_does_not_create_files_and_invalid_session_is_rejected(tmp_path,run):
    target=tmp_path/'missing';assert latest_snapshot(target)['status']=='NO_SESSION_YET'
    assert not target.exists()
    with pytest.raises(ValueError):snapshot(run,"selected' OR 1=1")
    assert snapshot(run,'not_found')['status']=='NO_SESSION_YET'


def test_merge_intervals():
    assert merged_seconds([(1000,3000),(2500,4000),(10000,11000)])==4


def test_running_clock_advances_but_idle_clock_stops(run):
    c=sqlite3.connect(run/'opencode.db')
    c.execute('UPDATE session_v2 SET time_busy=8000,time_idle=7000 WHERE id=?',('selected',))
    c.execute('INSERT INTO session_message VALUES(?,?,?,?)',('selected','assistant',8000,json.dumps({'time':{'created':8000}})))
    c.commit();c.close()
    first=snapshot(run,'selected',now=10);second=snapshot(run,'selected',now=12)
    assert second['coding']['processing_seconds']-first['coding']['processing_seconds']==2
    assert second['coding']['span_seconds']-first['coding']['span_seconds']==2
    c=sqlite3.connect(run/'opencode.db')
    c.execute('UPDATE session_v2 SET time_idle=12000 WHERE id=?',('selected',))
    c.execute('UPDATE session_message SET data=? WHERE session_id=? AND time_created=?',
              (json.dumps({'time':{'created':8000,'completed':12000}}),'selected',8000))
    c.commit();c.close()
    assert snapshot(run,'selected',now=20)['coding']==snapshot(run,'selected',now=200)['coding']
