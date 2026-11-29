"""Read-only live OpenCode/xLAM usage. Standalone: no MCP/torch imports."""
from __future__ import annotations

import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import re
import sqlite3
import time

RUN_ID=re.compile(r'^\d{8}T\d{6}-[0-9a-f]{8}$')


def read_json(path,default=None):
    try:
        path=Path(path)
        if path.stat().st_size>2_000_000:return default
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError,ValueError):return default


def merged_seconds(intervals):
    merged=[]
    for start,end in sorted(intervals):
        if end<start:continue
        if merged and start<=merged[-1][1]:merged[-1][1]=max(end,merged[-1][1])
        else:merged.append([start,end])
    return sum(b-a for a,b in merged)/1000


def tool_response(part):
    state=part.get('state',{});found=[]
    for block in state.get('content',[]):
        if isinstance(block,dict) and block.get('type')=='text':
            try:value=json.loads(block.get('text',''))
            except (ValueError,TypeError):continue
            if isinstance(value,dict):found.append(value)
    return next((x for x in found if 'run_id' in x or 'fallback_required' in x),{})


def _policy(run,config,tools,enabled,now):
    result={'enabled':enabled,'scope':'current OpenCode session only','requests':0,'cached_responses':0,
        'model_runs':0,'pending_runs':0,'fallbacks':0,'prompt_tokens':0,'completion_tokens':0,
        'wall_seconds':0.0,'generate_seconds':0.0,'tool_calls':0,'tool_errors':0,'runs':[],
        'token_source':'Local Qwen tokenizer; not added to coding-provider tokens'}
    if not enabled:return result
    runtime=Path(config.get('runtime_root',''))
    if not runtime.is_absolute():result['unavailable']='NO_PINNED_RUNTIME';return result
    selected={};pending=[]
    for part in tools:
        if not part.get('name','').startswith('vgar-policy'):continue
        result['requests']+=1;response=tool_response(part)
        result['fallbacks']+=response.get('fallback_required') is True
        if response.get('cached') is True:
            result['cached_responses']+=1;continue
        identity=response.get('run_id')
        if isinstance(identity,str) and RUN_ID.fullmatch(identity):selected[identity]=None
        elif part.get('state',{}).get('status') in {'running','pending'}:pending.append(part)
    # In-flight requests have no returned run ID yet. Correlate by client,
    # original issue and call time; never charge an ambiguous/historical worker.
    for part in pending:
        issue=part.get('state',{}).get('input',{}).get('issue')
        since=(part.get('time',{}).get('ran') or part.get('time',{}).get('created') or now*1000)/1000
        candidates=[]
        for request in sorted((runtime/'runs').glob('*/request.json'),reverse=True)[:64]:
            value=read_json(request,{})
            if value.get('client_session')==run.name and value.get('issue')==issue and request.stat().st_mtime>=since-2:
                candidates.append(request.parent.name)
        if len(candidates)==1:selected[candidates[0]]=None
        elif len(candidates)>1:result['unavailable']='AMBIGUOUS_PENDING_REQUEST'
    for identity in selected:
        worker=runtime/'runs'/identity
        request=read_json(worker/'request.json',{})
        if request.get('client_session')!=run.name:continue
        completed=read_json(worker/'result.json')
        metrics=(completed or {}).get('metrics') or {};status=(completed or {}).get('status','RUNNING')
        if completed is None:
            phase='Initializing'
            metrics={'prompt_tokens':0,'completion_tokens':0,'generation_seconds':0,'tool_call_attempts':0,'tool_errors':0}
            trace=worker/'trace.jsonl'
            if trace.is_file() and trace.stat().st_size<=20_000_000:
                for line in trace.read_text(encoding='utf-8',errors='replace').splitlines():
                    try:event=json.loads(line)
                    except ValueError:continue
                    phase={'model_input':'Generating','model_output':'Retrieving',
                           'tool':'Retrieving','handoff':'Retrieving'}.get(event.get('phase'),phase)
                    if event.get('phase')=='model_output':
                        usage=event.get('usage',{})
                        for key in ('prompt_tokens','completion_tokens'):metrics[key]+=usage.get(key,0)
                        metrics['generation_seconds']+=usage.get('seconds',0)
                    elif event.get('phase')=='tool':
                        metrics['tool_call_attempts']+=1
                        metrics['tool_errors']+=event.get('observation',{}).get('status')!='PASS'
            result['pending_runs']+=1
            result['phase']=phase
        else:result['model_runs']+=1
        wall=(completed or {}).get('total_seconds')
        if wall is None:
            try:wall=max(0,now-(worker/'request.json').stat().st_mtime)
            except OSError:wall=0
        result['wall_seconds']+=wall
        for key in ('prompt_tokens','completion_tokens'):result[key]+=metrics.get(key,0)
        result['generate_seconds']+=metrics.get('generation_seconds',0)
        result['tool_calls']+=metrics.get('tool_call_attempts',0)
        result['tool_errors']+=metrics.get('tool_errors',0)
        result['runs'].append({'id':identity,'status':status})
    return result


def snapshot(run,session_id,now=None):
    run=Path(run).resolve();now=time.time() if now is None else now
    if not isinstance(session_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,200}',session_id):
        raise ValueError('Invalid OpenCode session ID')
    database=run/'opencode.db'
    if not database.is_file():return {'status':'NO_SESSION_YET','message':'OpenCode database is not available yet.'}
    if database.is_symlink():raise ValueError('Session database must not be a symlink')
    config=read_json(run/'policy-config.json',{})
    coding_config=read_json(run/'opencode-config.json',{})
    enabled='vgar-policy' in coding_config.get('mcp',{}).get('servers',{})
    con=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True,timeout=1);con.row_factory=sqlite3.Row
    try:
        con.execute('PRAGMA query_only=ON');con.execute('BEGIN')
        row=con.execute('SELECT id,directory,model,tokens_input,tokens_output,tokens_reasoning,tokens_cache_read,tokens_cache_write,time_busy,time_idle FROM session_v2 WHERE id=?',(session_id,)).fetchone()
        if row is None:return {'status':'NO_SESSION_YET','message':'No data for the selected OpenCode session.'}
        session=dict(row)
        messages=[dict(x) for x in con.execute('SELECT type,time_created,data FROM session_message WHERE session_id=?',(session_id,))]
        tools=[json.loads(x[0]) for x in con.execute("SELECT data FROM session_part WHERE session_id=? AND type='tool'",(session_id,))]
    finally:con.close()
    busy=(session.get('time_busy') or 0)>(session.get('time_idle') or 0)
    intervals=[];ends=[];incomplete=0
    for message in messages:
        if message['type']!='assistant':continue
        try:payload=json.loads(message['data'])
        except ValueError:continue
        timing=payload.get('time',{});start=timing.get('created') or message['time_created'];end=timing.get('completed')
        if end is None:
            incomplete+=1
            if busy:end=now*1000
        if end is not None:intervals.append((start,min(end,now*1000)));ends.append(end)
    start=min((m['time_created'] for m in messages),default=None)
    end=now*1000 if busy else max(ends,default=None)
    try:model=json.loads(session['model']) if isinstance(session['model'],str) else session['model']
    except ValueError:model={}
    tokens={k:session.get('tokens_'+k) or 0 for k in ('input','output','reasoning','cache_read','cache_write')}
    coding={'model':model,'busy':busy,'tokens':tokens,'token_source':'OpenCode provider session ledger (includes recorded compaction/retry usage); no UTF8/4 estimate',
        'processing_seconds':merged_seconds(intervals),'span_seconds':(end-start)/1000 if start is not None and end is not None else None,
        'timing_note':'Processing merges assistant model+tool intervals; span also includes idle between user turns. Both exclude idle after final completion.',
        'incomplete_messages':incomplete,'scope':'selected session only; child sessions are not added','tool_calls':len(tools)}
    policy=_policy(run,config,tools,enabled,now)
    return {'schema_version':1,'status':'OK','session_id':session_id,
        'vgar_enabled':any(n in coding_config.get('mcp',{}).get('servers',{}) for n in ('vgar-graph','vgar-repository','vgar-execution')),
        'generated_at':datetime.fromtimestamp(now,timezone.utc).isoformat(),'coding':coding,'policy':policy,
        'no_model_request_sent':True,'read_only':True}


def latest_snapshot(run):
    """Final receipt for a launcher; absence never changes coding outcome."""
    run=Path(run).resolve();database=run/'opencode.db'
    if not database.is_file():return {'status':'NO_SESSION_YET','read_only':True}
    try:
        con=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True,timeout=1)
        try:row=con.execute('SELECT id FROM session_v2 WHERE parent_id IS NULL ORDER BY time_created DESC LIMIT 1').fetchone()
        finally:con.close()
        if row is None:return {'status':'NO_SESSION_YET','read_only':True}
        return snapshot(run,row[0])
    except (OSError,ValueError,sqlite3.Error) as exc:
        return {'status':'UNAVAILABLE','message':str(exc)[:300],'read_only':True}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);p.add_argument('--session-id',required=True)
    a=p.parse_args()
    try:result=snapshot(a.run,a.session_id)
    except (OSError,ValueError,sqlite3.Error) as exc:result={'status':'UNAVAILABLE','message':str(exc)[:300],'read_only':True}
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
