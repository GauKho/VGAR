"""Generated profiles follow caller paths rather than the development machine."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import pytest

from vgar_policy.setup import configure, MODEL_ID, MODEL_REVISION
from vgar_policy.workflow import opencode_environment

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def inputs(tmp_path):
    source = tmp_path / "another checkout's files"
    for name in ('vgar', 'vgar_policy'):
        package = source / 'src' / name;package.mkdir(parents=True)
        (package / '__init__.py').write_text('')
    plugin = source / 'src/vgar_policy/opencode_plugin';plugin.mkdir()
    (plugin / 'package.json').write_text('{}')
    repo = tmp_path / 'another target';repo.mkdir()
    model = tmp_path / 'model cache';model.mkdir()
    (model / 'verified_weights.json').write_text(json.dumps({'model_id': MODEL_ID, 'revision': MODEL_REVISION}))
    adapter = tmp_path / 'adapter';adapter.mkdir()
    (adapter / 'adapter_model.safetensors').write_bytes(b'fixture')
    executable = tmp_path / 'program files/python.exe';executable.parent.mkdir()
    executable.write_bytes(b'not executed')
    return dict(repo=repo, output=tmp_path / 'custom profile', opencode=executable,
                worker_python=executable, mcp_python=executable, source_root=source,
                model_path=model, adapter_path=adapter, coding_model='opencode/test',
                adapter_sha256=hashlib.sha256(b'fixture').hexdigest())


def test_setup_uses_custom_checkout_and_explicit_writable_opencode_homes(inputs, tmp_path):
    data = tmp_path / 'user data';cache = tmp_path / 'separate cache'
    workflow = configure(**inputs, opencode_data_home=data, opencode_cache_home=cache)
    assert workflow.xdg_data_home == str(data.resolve())
    assert workflow.xdg_cache_home == str(cache.resolve())
    policy = json.loads((inputs['output'] / 'policy.json').read_text())
    assert policy['source_root'] == str(inputs['source_root'].resolve())
    assert policy['worker_python'] == str(inputs['worker_python'].resolve())
    coding = json.loads((inputs['output'] / 'opencode.json').read_text())
    assert coding['plugins'] == [str(inputs['source_root'] / 'src/vgar_policy/opencode_plugin')]
    assert "checkout''s files" in (inputs['output'] / 'start.ps1').read_text()
    run = inputs['output'] / 'runtime/session';run.mkdir()
    environment = opencode_environment(workflow, run)
    assert environment['XDG_DATA_HOME'] == str(data.resolve())
    assert environment['XDG_CACHE_HOME'] == str(cache.resolve())


@pytest.mark.parametrize('argument', ['opencode_data_home', 'opencode_cache_home'])
def test_setup_rejects_opencode_state_inside_target_before_creating_profile(inputs, argument):
    with pytest.raises(ValueError, match='outside the target repository'):
        configure(**inputs, **{argument: inputs['repo'] / 'state'})
    assert not inputs['output'].exists()


def test_upgrade_resume_uses_actual_profile_name_and_preserves_frozen_config(tmp_path):
    spec = importlib.util.spec_from_file_location('upgrade_stats_paths', ROOT / 'scripts/policy_integration/upgrade_stats.py')
    upgrade = importlib.util.module_from_spec(spec);spec.loader.exec_module(upgrade)
    profile = tmp_path / "profile's custom name";profile.mkdir()
    (profile / 'runtime').mkdir()
    (profile / 'policy.json').write_text(json.dumps({'mcp_python': sys.executable}))
    for name in ('opencode.json', 'opencode.off.json'):
        (profile / name).write_text(json.dumps({'plugins': [str(tmp_path / 'legacy/opencode_plugin')]}))
    archive = profile / 'runtime/frozen-opencode-config.json';archive.write_bytes(b'keep original')
    result = upgrade.upgrade(profile)
    wrapper = Path(result['resume_script']).read_text()
    assert "Join-Path $PSScriptRoot 'profile''s custom name'" in wrapper
    assert archive.read_bytes() == b'keep original'
