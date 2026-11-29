"""Configure the optional retrieval MCP from explicit local paths; no inference."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

from .config import PolicyConfig, write_json
from .mcp_install import install_mcp
from .paths import default_source_root

MODEL_ID='Qwen/Qwen3-1.7B'
MODEL_REVISION='70d244cc86ccca08cf5af4e1e306ecf908b1ad5e'
ADAPTER_SHA256='59172f917d199c74e9f5d064b8224dd1d2d141435615bed0deaa96540ab6a229'


def configure(*, repo, output, opencode, model_path, adapter_path, worker_python,
              coding_model, mcp_python=None, source_root=None, selectors=('tests',),
              adapter_sha256=ADAPTER_SHA256, opencode_data_home=None, opencode_cache_home=None):
    output=Path(output).resolve();model_path=Path(model_path).resolve();adapter_path=Path(adapter_path).resolve()
    if output.exists():raise FileExistsError('Choose a new external profile directory.')
    receipt=json.loads((model_path/'verified_weights.json').read_text(encoding='utf-8-sig'))
    if receipt.get('model_id')!=MODEL_ID or receipt.get('revision')!=MODEL_REVISION:
        raise ValueError('The local base-model receipt does not match the pinned Qwen3-1.7B revision.')
    weights=adapter_path/'adapter_model.safetensors'
    if hashlib.sha256(weights.read_bytes()).hexdigest()!=adapter_sha256:
        raise ValueError('Adapter SHA256 does not match its configured pin.')
    config=PolicyConfig(source_root=str(Path(source_root or default_source_root()).resolve()),
        repo_root=str(Path(repo).resolve()),runtime_root=str(output/'runtime'),
        worker_python=str(Path(worker_python).resolve()),mcp_python=str(Path(mcp_python or sys.executable).resolve()),
        model_path=str(model_path),adapter_path=str(adapter_path),model_id=MODEL_ID,model_revision=MODEL_REVISION,
        adapter_sha256=adapter_sha256,use_adapter=True,policy_profile='xlam-tools-v1',
        adapter_label='xlam_namefirst_20261124',choice_candidates=16,handoff_required_level='function',
        max_calls=6,max_turns=8,context_tokens=3072,max_new_tokens=192,max_seconds=240,
        tool_timeout=45,observation_bytes=4000,seed=41)
    config.check_runtime()
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',suffix='.policy.json',prefix='vgar-setup-',
                                     dir=output.parent,delete=False) as handle:
        json.dump(config.model_dump(),handle);template=Path(handle.name)
    try:
        workflow=install_mcp(template,Path(repo),output,Path(opencode),coding_model=coding_model,selectors=selectors,
                             xdg_data=opencode_data_home,xdg_cache=opencode_cache_home)
    finally:
        template.unlink(missing_ok=True)  # This exact temporary file was created above.
    write_json(output/'setup-receipt.json',{'model_id':MODEL_ID,'model_revision':MODEL_REVISION,
        'adapter_sha256':adapter_sha256,'policy_profile':config.policy_profile,
        'profile':str(output),'coding_model':coding_model,'model_inference_run':False,
        'weights_downloaded':False,'weights_copied':False})
    return workflow


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('repo','output','opencode','model-path','adapter-path','worker-python'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--coding-model',required=True)
    parser.add_argument('--mcp-python',type=Path)
    parser.add_argument('--source-root',type=Path)
    parser.add_argument('--opencode-data-home',type=Path,
                        help='Writable OpenCode data home; use the existing provider login directory when available')
    parser.add_argument('--opencode-cache-home',type=Path,help='Writable OpenCode cache directory outside the target repo')
    parser.add_argument('--selector',action='append')
    parser.add_argument('--adapter-sha256',default=ADAPTER_SHA256)
    args=parser.parse_args()
    configure(repo=args.repo,output=args.output,opencode=args.opencode,model_path=args.model_path,
              adapter_path=args.adapter_path,worker_python=args.worker_python,coding_model=args.coding_model,
              mcp_python=args.mcp_python,source_root=args.source_root,selectors=args.selector or ('tests',),
              adapter_sha256=args.adapter_sha256,opencode_data_home=args.opencode_data_home,
              opencode_cache_home=args.opencode_cache_home)
    print('Created optional policy profile:',args.output)


if __name__=='__main__':main()
