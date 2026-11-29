"""Upgrade future UI launches only; keep frozen run configs and ZIPs unchanged."""
from pathlib import Path
from datetime import datetime,timezone
import argparse
import hashlib
import json
import shutil
import os
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
from filelock import FileLock


def upgrade(profile):
    profile=Path(profile).resolve()
    plugin=ROOT/'src/vgar_policy/opencode_plugin'
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup=profile/'updates'/('stats-live-'+stamp)
    changed=[]
    with FileLock(profile/'runtime/workflow.lock',timeout=0):
        for name in ('opencode.json','opencode.off.json'):
            path=profile/name
            if not path.is_file():continue
            old=path.read_bytes();config=json.loads(old.decode('utf-8-sig'))
            plugins=config.get('plugins',[])
            selected=[p for p in plugins if isinstance(p,str) and Path(p).name=='opencode_plugin']
            if len(selected)!=1:raise ValueError('Expected one existing VGAR plugin: '+str(path))
            if selected[0]==str(plugin):continue
            config['plugins']=[str(plugin) if p==selected[0] else p for p in plugins]
            backup.mkdir(parents=True,exist_ok=True);shutil.copy2(path,backup/name)
            path.write_text(json.dumps(config,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            changed.append({'path':str(path),'previous_plugin':selected[0],
                            'before_sha256':hashlib.sha256(old).hexdigest(),'after_sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
        policy=json.loads((profile/'policy.json').read_text(encoding='utf-8-sig'))
        def ps(s):return "'"+str(s).replace("'","''")+"'"
        wrapper='\n'.join(["$ErrorActionPreference='Stop'",
            '$env:PYTHONPATH='+ps(os.pathsep.join([str(ROOT/'src'),str(ROOT)])),
            "$env:PYTHONUTF8='1'","$env:PYTHONDONTWRITEBYTECODE='1'",
            '& '+ps(policy['mcp_python'])+" -B -m vgar_policy.stats_open --profile (Join-Path $PSScriptRoot "+ps(profile.name)+")",
            'exit $LASTEXITCODE',''])
        launcher=profile.parent/'Resume-Stats.ps1'
        if launcher.exists() and launcher.read_text(encoding='utf-8')!=wrapper:
            backup.mkdir(parents=True,exist_ok=True);shutil.copy2(launcher,backup/'Resume-Stats.ps1')
        launcher.write_text(wrapper,encoding='utf-8')
        receipt={'profile':str(profile),'plugin':str(plugin),'version':json.loads((plugin/'package.json').read_text())['version'],'changed':changed,
                 'backup':str(backup) if changed else None,'resume_script':str(launcher),
                 'archived_run_configs_modified':False,'retrieval_algorithm_modified':False,'weights_loaded':False}
        (profile/'live-stats-upgrade.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(receipt,ensure_ascii=False),flush=True)
        return receipt


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',type=Path,action='append',required=True)
    args=parser.parse_args()
    for profile in args.profile:upgrade(profile)
