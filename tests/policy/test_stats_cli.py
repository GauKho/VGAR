"""PowerShell and TUI consume the same read-only telemetry schema."""
import json

from vgar_policy.stats_cli import profile_run, render
from vgar_policy import stats_cli
from test_telemetry import run, snapshot


def test_console_uses_provider_totals_and_explicit_off(run):
    data=snapshot(run,'selected',now=100)
    data['policy']['enabled']=False
    text=render(data)
    assert '120 in | 30 out' in text and '0m 04s' in text
    assert 'Policy     Disabled' in text and 'Retrieval' not in text
    assert 'Reasoning' not in text
    assert 'Reasoning  9' in render(data,details=True)


def test_console_unknown_data_is_not_success(run):
    data=snapshot(run,'selected',now=100)
    data['policy']['unavailable']='AMBIGUOUS_PENDING_REQUEST'
    assert 'xLAM · Unavailable' in render(data)
    assert 'Retrieval' not in render(data)
    assert render({'status':'UNAVAILABLE'})=='Session data unavailable.'


def test_profile_selects_existing_run_without_writing_db(run,tmp_path):
    profile=tmp_path/'profile';profile.mkdir()
    (profile/'policy.json').write_text(json.dumps({'runtime_root':str(run.parents[1])}))
    before=(run/'opencode.db').read_bytes()
    assert profile_run(profile)==run
    assert (run/'opencode.db').read_bytes()==before


def test_watch_pins_first_session_and_stops_on_interrupt(run,monkeypatch,capsys):
    latest=[];selected=[];sleeps=[]
    value=snapshot(run,'selected',now=100)
    monkeypatch.setattr('sys.argv',['vgarstat','--run',str(run),'--watch'])
    monkeypatch.setattr(stats_cli,'latest_snapshot',lambda p:latest.append(p) or value)
    monkeypatch.setattr(stats_cli,'snapshot',lambda p,s:selected.append(s) or value)
    def sleep(_):
        sleeps.append(1)
        if len(sleeps)==2:raise KeyboardInterrupt
    monkeypatch.setattr(stats_cli.time,'sleep',sleep)
    stats_cli.main()
    assert len(latest)==1 and selected==['selected']
    assert capsys.readouterr().out.count('VGAR STATS')==2
