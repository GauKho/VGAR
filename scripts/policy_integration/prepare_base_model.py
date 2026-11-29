"""Download/verify the pinned public Qwen snapshot; no torch or inference."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[2]
INVENTORY = ROOT / 'configs/policy/base-model-files.json'


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def invalid_files(output, inventory):
    invalid = []
    for name, expected in inventory['files'].items():
        path = output / name
        if not path.resolve().is_relative_to(output.resolve()):
            raise ValueError('Model inventory path escapes the output directory')
        if not path.is_file() or path.stat().st_size != expected['bytes'] or sha256(path) != expected['sha256']:
            invalid.append(name)
    return invalid


def prepare(output, *, verify_only=False, inventory_path=INVENTORY, downloader=None):
    output = Path(output).resolve()
    if output.is_relative_to(ROOT) or ROOT.is_relative_to(output):
        raise ValueError('Choose a model directory outside the VGAR checkout')
    inventory = json.loads(Path(inventory_path).read_text(encoding='utf-8-sig'))
    receipt = output / 'verified_weights.json'
    if receipt.exists():
        previous = json.loads(receipt.read_text(encoding='utf-8-sig'))
        if (previous.get('model_id'), previous.get('revision')) != (inventory['model_id'], inventory['revision']):
            raise ValueError('The output already belongs to another model/revision')
    invalid = invalid_files(output, inventory)
    if invalid and verify_only:
        raise ValueError('Missing or mismatched model files: ' + ', '.join(invalid))
    downloaded = False
    if invalid:
        if downloader is None:
            from huggingface_hub import snapshot_download
            downloader = snapshot_download
        output.mkdir(parents=True, exist_ok=True)
        print(f"Preparing {inventory['model_id']} at {inventory['revision']}; "
              f'{len(invalid)} missing/mismatched files', flush=True)
        downloader(repo_id=inventory['model_id'], revision=inventory['revision'],
                   local_dir=str(output), allow_patterns=invalid, token=False,
                   force_download=any((output / name).exists() for name in invalid))
        downloaded = True
        invalid = invalid_files(output, inventory)
        if invalid:
            raise ValueError('Downloaded model checksum mismatch: ' + ', '.join(invalid))
    if not verify_only:
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', prefix='vgar-verified-',
                                         suffix='.json', dir=output, delete=False) as handle:
            json.dump(inventory, handle, indent=2)
            temporary = Path(handle.name)
        try:
            os.replace(temporary, receipt)
        finally:
            temporary.unlink(missing_ok=True)  # This exact file was created above.
    return {'status': 'VERIFIED', 'model_id': inventory['model_id'],
            'revision': inventory['revision'], 'model_directory': str(output),
            'verified_files': len(inventory['files']), 'downloaded': downloaded,
            'receipt_written': not verify_only, 'gpu_inference_run': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--verify-only', action='store_true', help='Read/hash existing files only; no download or writes')
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.output, verify_only=args.verify_only), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(2, str(error) + '\n')


if __name__ == '__main__':
    main()
