"""Release identity and base preparation without real network/weights loading."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from vgar_policy.setup import ADAPTER_SHA256, MODEL_ID, MODEL_REVISION

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('prepare_base_model', ROOT / 'scripts/policy_integration/prepare_base_model.py')
assets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assets)


@pytest.fixture
def tiny(tmp_path):
    contents = {'config.json': b'{"test":true}\n', 'weights.safetensors': b'fixture bytes; not model weights'}
    inventory = {'model_id': 'public/test-model', 'revision': 'pinned-test-revision',
                 'files': {name: {'bytes': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
                           for name, value in contents.items()}}
    path = tmp_path / 'inventory.json';path.write_text(json.dumps(inventory))
    return tmp_path / 'model', path, contents


def test_committed_adapter_matches_runtime_pin_and_portable_config():
    folder = ROOT / 'artifacts/policy/xlam-namefirst'
    manifest = json.loads((folder / 'manifest.json').read_text())
    for name, expected in manifest['files'].items():
        data = (folder / name).read_bytes()
        assert len(data) == expected['bytes']
        assert hashlib.sha256(data).hexdigest() == expected['sha256']
    assert manifest['files']['adapter_model.safetensors']['sha256'] == ADAPTER_SHA256
    assert manifest['files']['adapter_model.safetensors']['bytes'] == 6437272
    config = json.loads((folder / 'adapter_config.json').read_text())
    assert config['base_model_name_or_path'] == MODEL_ID and config['revision'] == MODEL_REVISION
    assert (config['r'], config['lora_alpha'], config['lora_dropout']) == (8, 16, 0.05)
    assert set(config['target_modules']) == {'q_proj', 'v_proj'}
    inventory = json.loads(assets.INVENTORY.read_text(encoding='utf-8-sig'))
    assert inventory['model_id'] == MODEL_ID and inventory['revision'] == MODEL_REVISION
    assert len(inventory['files']) == 7


def test_missing_verify_only_never_downloads_or_creates_output(tiny):
    output, inventory, _ = tiny
    def forbidden(**_):raise AssertionError('unexpected network request')
    with pytest.raises(ValueError, match='Missing or mismatched'):
        assets.prepare(output, inventory_path=inventory, verify_only=True, downloader=forbidden)
    assert not output.exists()


def test_existing_verified_snapshot_needs_no_network(tiny):
    output, inventory, contents = tiny;output.mkdir()
    for name, data in contents.items():(output / name).write_bytes(data)
    def forbidden(**_):raise AssertionError('unexpected network request')
    result = assets.prepare(output, inventory_path=inventory, downloader=forbidden)
    assert not result['downloaded'] and result['receipt_written']
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    result = assets.prepare(output, inventory_path=inventory, verify_only=True, downloader=forbidden)
    assert not result['receipt_written']
    assert before == {p.name: p.read_bytes() for p in output.iterdir()}


@pytest.mark.parametrize('corrupt', [False, True])
def test_download_requests_only_missing_or_corrupt_files_and_verifies(tiny, corrupt):
    output, inventory, contents = tiny;output.mkdir()
    (output / 'config.json').write_bytes(contents['config.json'])
    if corrupt:(output / 'weights.safetensors').write_bytes(b'corrupt')
    calls = []
    def download(**kwargs):
        calls.append(kwargs)
        for name in kwargs['allow_patterns']:(output / name).write_bytes(contents[name])
    result = assets.prepare(output, inventory_path=inventory, downloader=download)
    assert result['downloaded'] and result['verified_files'] == 2
    assert calls == [dict(repo_id='public/test-model', revision='pinned-test-revision',
        local_dir=str(output.resolve()), allow_patterns=['weights.safetensors'], token=False, force_download=corrupt)]
    assert json.loads((output / 'verified_weights.json').read_text()) == json.loads(inventory.read_text())


def test_bad_download_cannot_create_verification_receipt(tiny):
    output, inventory, _ = tiny
    def bad_download(**_):pass
    with pytest.raises(ValueError, match='checksum mismatch'):
        assets.prepare(output, inventory_path=inventory, downloader=bad_download)
    assert not (output / 'verified_weights.json').exists()


def test_other_model_directory_is_not_reused(tiny):
    output, inventory, _ = tiny;output.mkdir()
    receipt = output / 'verified_weights.json';receipt.write_text('{"model_id":"other","revision":"other"}')
    before = receipt.read_bytes()
    with pytest.raises(ValueError, match='another model'):
        assets.prepare(output, inventory_path=inventory)
    assert receipt.read_bytes() == before


def test_refuses_base_weights_inside_checkout():
    with pytest.raises(ValueError, match='outside the VGAR checkout'):
        assets.prepare(ROOT / 'artifacts/policy/base-model')


def test_inventory_cannot_escape_output(tiny):
    output, inventory, _ = tiny
    value = json.loads(inventory.read_text())
    value['files']['../outside'] = {'bytes': 1, 'sha256': '0' * 64}
    inventory.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='escapes'):
        assets.prepare(output, inventory_path=inventory)
    assert not output.exists()
