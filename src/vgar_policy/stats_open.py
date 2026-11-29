"""Reopen the same private session with live stats; never submit a prompt."""
from pathlib import Path
from datetime import datetime, timezone
import argparse
import json
import os
import sqlite3
import subprocess

from filelock import FileLock
from .config import PolicyConfig, write_json
from .workflow import WorkflowConfig, opencode_environment


def prepare(profile, session_id=None):
    profile=Path(profile).resolve()
    cfg=WorkflowConfig.load(profile/'workflow.json')
    policy=PolicyConfig.load(cfg.policy_config)
    runs=sorted(p for p in (Path(policy.runtime_root)/'mcp-sessions').glob('*') if p.is_dir() and (p/'opencode.db').is_file())
    if not runs:raise ValueError('No saved OpenCode session in this profile.')
    run=runs[-1]
    con=sqlite3.connect((run/'opencode.db').as_uri()+'?mode=ro',uri=True)
    try:
        if session_id is None:
            row=con.execute('SELECT id FROM session_v2 WHERE parent_id IS NULL ORDER BY time_created DESC LIMIT 1').fetchone()
        else:
            row=con.execute('SELECT id FROM session_v2 WHERE id=?',(session_id,)).fetchone()
    finally:con.close()
    if row is None:raise ValueError('Session is not present in the selected database.')
    session_id=row[0]
    value=json.loads((run/'opencode-config.json').read_text(encoding='utf-8-sig'))
    plugin=str(Path(__file__).parent/'opencode_plugin')
    old_plugins=value.get('plugins',[])
    value['plugins']=[plugin if isinstance(p,str) and Path(p).name=='opencode_plugin' else p for p in old_plugins]
    if plugin not in value['plugins']:value['plugins'].append(plugin)
    folder=Path(policy.runtime_root)/'stats-reopen'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder.mkdir(parents=True,exist_ok=False)
    override=folder/'opencode-config.json';write_json(override,value)
    env=opencode_environment(cfg,run)
    env['OPENCODE_CONFIG']=str(override)
    command=[cfg.opencode_binary,policy.repo_root,'--standalone','--session',session_id]
    receipt={'session_id':session_id,'original_run':str(run),'same_database':str(run/'opencode.db'),
             'ui_config':str(override),'mode_preserved':sorted(value.get('mcp',{}).get('servers',{})),
             'no_prompt_submitted':True,'command':command}
    write_json(folder/'receipt.json',receipt)
    return command,env,receipt,policy


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',type=Path,required=True)
    parser.add_argument('--session-id')
    parser.add_argument('--prepare-only',action='store_true')
    args=parser.parse_args()
    cfg=WorkflowConfig.load(args.profile/'workflow.json');policy=PolicyConfig.load(cfg.policy_config)
    with FileLock(Path(policy.runtime_root)/'workflow.lock',timeout=0):
        command,env,receipt,policy=prepare(args.profile,args.session_id)
        if args.prepare_only:
            print(json.dumps(receipt,ensure_ascii=False));return
        print('Reopening saved session; no prompt submitted. Use /vgarstat or Ctrl+G.',flush=True)
        result=subprocess.run(command,cwd=policy.repo_root,env=env)
        raise SystemExit(result.returncode)


if __name__=='__main__':main()
