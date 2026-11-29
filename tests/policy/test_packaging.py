"""Installed layouts and explicit setup must work without a notebook checkout."""
import hashlib
import json
from pathlib import Path
import sys

import pytest

from vgar_policy.parsing import parse_tool_calls
from vgar_policy.paths import package_directory
from vgar_policy.setup import configure, MODEL_ID, MODEL_REVISION


def test_parser_preserves_multiple_calls_and_reports_bad_blocks():
    value=parse_tool_calls('prefix <tool_call>{"name":"read_source","arguments":{"path":"a.py","start_line":1}}</tool_call>'
        '<tool_call>{broken}</tool_call><tool_call>{"name":"finish"}</tool_call>')
    assert value[0]=={'name':'read_source','arguments':{'path':'a.py','start_line':1}}
    assert 'error' in value[1]
    assert value[2]=={'name':'finish','arguments':{}}
    assert parse_tool_calls('not a tool call')==[]


@pytest.mark.parametrize('prefix',['','src'])
def test_checkout_and_wheel_layout(tmp_path,prefix):
    package=tmp_path/prefix/'vgar_policy';package.mkdir(parents=True)
    (package/'__init__.py').write_text('')
    assert package_directory(tmp_path,'vgar_policy')==package
    with pytest.raises(ValueError):package_directory(tmp_path,'missing')


def test_setup_creates_four_server_on_three_server_off_without_inference(tmp_path):
    repo=tmp_path/'repo';repo.mkdir();(repo/'sample.py').write_text('def target(): pass\n')
    model=tmp_path/'model';model.mkdir()
    (model/'verified_weights.json').write_text(json.dumps({'model_id':MODEL_ID,'revision':MODEL_REVISION}))
    adapter=tmp_path/'adapter';adapter.mkdir();(adapter/'adapter_model.safetensors').write_bytes(b'not real weights')
    digest=hashlib.sha256(b'not real weights').hexdigest()
    output=tmp_path/'profile'
    configure(repo=repo,output=output,opencode=sys.executable,model_path=model,adapter_path=adapter,
        worker_python=sys.executable,coding_model='opencode/test-model',adapter_sha256=digest)
    on=json.loads((output/'opencode.json').read_text());off=json.loads((output/'opencode.off.json').read_text())
    assert len(on['mcp']['servers'])==4 and len(off['mcp']['servers'])==3
    assert on['model']==off['model']=='opencode/test-model'
    assert 'instructions' in on and 'instructions' not in off
    assert (output/'resume.ps1').is_file()
    assert 'vgar_policy.mcp_launch' in (output/'start.ps1').read_text()
    assert 'PrepareOnly' not in (output/'start.ps1').read_text()
    receipt=json.loads((output/'setup-receipt.json').read_text())
    assert not receipt['model_inference_run'] and not receipt['weights_copied']
    assert not list(tmp_path.glob('vgar-setup-*.policy.json'))
    assert 'torch' not in sys.modules
    with pytest.raises(FileExistsError):
        configure(repo=repo,output=output,opencode=sys.executable,model_path=model,adapter_path=adapter,
            worker_python=sys.executable,coding_model='opencode/test-model',adapter_sha256=digest)


def test_setup_refuses_wrong_model_receipt_before_writing_profile(tmp_path):
    model=tmp_path/'model';model.mkdir()
    (model/'verified_weights.json').write_text(json.dumps({'model_id':'wrong','revision':MODEL_REVISION}))
    with pytest.raises(ValueError,match='receipt'):
        configure(repo=tmp_path,output=tmp_path/'new-profile',opencode=sys.executable,model_path=model,
            adapter_path=tmp_path/'absent',worker_python=sys.executable,coding_model='opencode/test')
    assert not (tmp_path/'new-profile').exists()
