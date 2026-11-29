"""Resume prepares UI config only, preserves OFF and never submits a prompt."""
from pathlib import Path
import json
import sqlite3

from vgar_policy.stats_open import prepare


def test_resume_existing_off_session_keeps_database_and_has_no_prompt(tmp_path):
    profile=tmp_path/'profile';run=profile/'runtime/mcp-sessions/20261129T010000-1234abcd';run.mkdir(parents=True)
    repo=tmp_path/'repo';repo.mkdir()
    def save(p,v):p.write_text(json.dumps(v),encoding='utf-8')
    policy={'source_root':str(tmp_path),'repo_root':str(repo),'runtime_root':str(profile/'runtime'),
            'worker_python':str(tmp_path/'python.exe'),'mcp_python':str(tmp_path/'cpu.exe'),
            'model_path':str(tmp_path/'model'),'adapter_path':str(tmp_path/'adapter'),
            'model_revision':'fixture','adapter_sha256':'0'*64}
    save(profile/'policy.json',policy);save(run/'policy-config.json',policy)
    save(profile/'workflow.json',{'policy_config':str(profile/'policy.json'),'opencode_binary':str(tmp_path/'opencode.exe'),
         'opencode_config':str(profile/'opencode.json'),'coding_model':'opencode/fixed',
         'xdg_data_home':str(tmp_path/'data'),'xdg_cache_home':str(tmp_path/'cache')})
    original={'model':'opencode/fixed','mcp':{'servers':{'vgar-graph':{},'vgar-repository':{},'vgar-execution':{}}},
              'plugins':[str(tmp_path/'old/opencode_plugin')],'instructions':['original']}
    save(run/'opencode-config.json',original)
    c=sqlite3.connect(run/'opencode.db');c.execute('create table session_v2(id,parent_id,time_created)');c.execute("insert into session_v2 values('saved',null,10)");c.commit();c.close()
    db=(run/'opencode.db').read_bytes();old=(run/'opencode-config.json').read_bytes()
    command,env,receipt,_=prepare(profile)
    assert command[-2:]==['--session','saved'] and '--prompt' not in command and '--auto' not in command
    assert env['OPENCODE_DB']==str(run/'opencode.db') and env['VGAR_STATS_RUN']==str(run)
    updated=json.loads(Path(env['OPENCODE_CONFIG']).read_text(encoding='utf-8'))
    assert updated['mcp']==original['mcp'] and updated['instructions']==original['instructions']
    assert 'vgar-policy' not in updated['mcp']['servers'] and receipt['no_prompt_submitted']
    assert (run/'opencode.db').read_bytes()==db and (run/'opencode-config.json').read_bytes()==old
