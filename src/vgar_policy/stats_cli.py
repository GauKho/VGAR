"""Read the same session statistics from PowerShell, including during coding."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
import time

from .telemetry import latest_snapshot, snapshot


def profile_run(profile):
    policy=json.loads((Path(profile)/'policy.json').read_text(encoding='utf-8-sig'))
    runs=[p for p in (Path(policy['runtime_root'])/'mcp-sessions').glob('*')
          if p.is_dir() and (p/'opencode.db').is_file()]
    if not runs:raise ValueError('No saved OpenCode session in this profile.')
    return max(runs,key=lambda p:p.name)


def render(data, *, details=False):
    if data.get('status')!='OK':return 'Session data unavailable.'
    coding,policy=data['coding'],data['policy'];tokens=coding['tokens']
    def number(value):return f'{value:,}' if isinstance(value,(int,float)) else 'Unavailable'
    def duration(value):
        if not isinstance(value,(int,float)):return 'Unavailable'
        seconds=max(0,int(value));return f'{seconds//60}m {seconds%60:02d}s'
    state='Disabled'
    if policy['enabled']:
        if policy.get('unavailable'):state='Unavailable'
        elif policy.get('pending_runs'):state=policy.get('phase','Initializing')
        elif policy.get('fallbacks') or any(r['status'] not in {'HANDOFF_READY_FOR_REVIEW','READY_FOR_REVIEW','PASS'} for r in policy.get('runs',[])):state='Failed'
        elif policy.get('model_runs') or policy.get('cached_responses'):state='Completed'
        else:state='Waiting'
    lines=['VGAR STATS · '+data['session_id'],
           'Updated    '+data['generated_at'],
           f"Coding     {coding.get('model',{}).get('id','Unknown')} · {'Running' if coding['busy'] else 'Idle'}",
           f"Tokens     {number(tokens['input'])} in | {number(tokens['output'])} out",
           f"Cache      {number(tokens['cache_read'])} read",
           'Processing '+duration(coding['processing_seconds']),'',
           'Policy     '+('xLAM · ' if policy['enabled'] else '')+state]
    if policy['enabled'] and not policy.get('unavailable'):
        lines.extend([f"Tokens     {number(policy['prompt_tokens'])} in | {number(policy['completion_tokens'])} out",
                      f"Retrieval  {duration(policy['wall_seconds'])} | {number(policy['tool_calls'])} calls",
                      f"Errors     {number(policy['tool_errors'])} | Fallback: {'Yes' if policy['fallbacks'] else 'No'}"])
    if details:
        lines.extend(['','DETAILS','Provider   '+coding.get('model',{}).get('providerID','Unknown'),
            'Reasoning  '+number(tokens['reasoning']),'Cache write '+number(tokens['cache_write']),
            'Span       '+duration(coding['span_seconds']),
            'VGAR       '+('Enabled' if data['vgar_enabled'] else 'Disabled')])
        if policy['enabled'] and not policy.get('unavailable'):
            lines.extend(['Generation '+duration(policy['generate_seconds']),
                f"Requests   {number(policy['requests'])} | Completed {number(policy['model_runs'])}",
                f"Pending    {number(policy['pending_runs'])} | Cached {number(policy['cached_responses'])}"])
        lines.extend(['','Coding: provider ledger. Policy: Qwen tokenizer.',
            'Counts update when usage is recorded, not per streamed token.',
            'Processing includes tools; span includes between-turn idle.',
            'Retrieval overlaps coding time. Do not add them together.',
            'Selected session only; child sessions excluded.',
            'Completed means retrieval finished, not repair correctness.',
            'Viewing stats does not call a model.'])
    return '\n'.join(lines)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--profile',type=Path);group.add_argument('--run',type=Path)
    parser.add_argument('--session-id');parser.add_argument('--watch',action='store_true')
    parser.add_argument('--details',action='store_true');parser.add_argument('--json',action='store_true')
    args=parser.parse_args()
    if args.watch and args.json:parser.error('--json is a single snapshot; omit --watch')
    # Pin a single run for this invocation; never silently switch to another task.
    try:run=args.run or profile_run(args.profile)
    except (OSError,ValueError) as error:parser.exit(2,str(error)+'\n')
    selected=args.session_id
    try:
        while True:
            try:
                value=snapshot(run,selected) if selected else latest_snapshot(run)
                if value.get('status')=='OK':selected=value['session_id']
                output=json.dumps(value,ensure_ascii=False) if args.json else render(value,details=args.details)
            except (OSError,ValueError,sqlite3.Error) as error:
                output='Refresh unavailable: '+str(error)[:180]
            if args.watch and sys.stdout.isatty():print('\033[2J\033[H',end='')
            print(output,flush=True)
            if not args.watch:break
            time.sleep(1)
    except KeyboardInterrupt:pass


if __name__=='__main__':main()
