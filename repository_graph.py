"""Create independent offline visualizations from ZIP source or VGAR SQLite."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# Isolated (-I) CLI startup requires this trusted-directory bootstrap.
from archive_input import extract_source, reject_links, sha  # noqa: E402
from folder_input import copy_source, verify_source  # noqa: E402
from graph_data import backup_database, read_snapshot, render_html, versions  # noqa: E402

DEFAULT_BUILDER = ROOT / 'runtimes/vgar-874b6f80'
BUILDER_PIN = '874b6f8071fa6a75f767049696068e7bf0dfdd87'
DEFAULT_PYTHON = Path('C:/Users/pc/AppData/Local/VGAR-ShopFlow-demo-20261204/venv-policy/Scripts/python.exe')
ZIP_PROFILES = {
    'standard': dict(max_entries=5000, max_python_files=1000, timeout_seconds=180, max_nodes=100_000, max_edges=200_000),
    'large': dict(max_entries=20_000, max_python_files=3000, timeout_seconds=300, max_nodes=250_000, max_edges=500_000),
}


def write_json(path: Path, value) -> None:
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def new_output(output: Path, input_path: Path) -> Path:
    output = Path(output).absolute()
    reject_links(output)
    if output.exists():
        raise FileExistsError('Output already exists; choose a NEW directory: ' + str(output))
    for parent in (output, *output.parents):
        if (parent / '.git').exists():
            raise ValueError('Output cannot be inside a Git working tree')
    for protected in (ROOT.parent / 'VGAR-ShopFlow-handoff-20261204',
                      ROOT.parent / 'ShopFlow-demo-runtime-20261204/graph-viewer'):
        if output.resolve().is_relative_to(protected.resolve()):
            raise ValueError('Output cannot be inside protected demo/viewer folders')
    if Path(input_path).resolve().is_relative_to(output.resolve()):
        raise ValueError('Input/output overlap')
    if Path(input_path).is_dir() and output.resolve().is_relative_to(Path(input_path).resolve()):
        raise ValueError('Output cannot be inside the input folder')
    output.mkdir(parents=True, exist_ok=False)
    return output


def validate_builder(builder: Path) -> str:
    builder = Path(builder).resolve(strict=True)
    reject_links(builder)
    args = ['git', '-c', 'safe.directory='+builder.as_posix(), '-C', str(builder)]
    revision = subprocess.check_output([*args, 'rev-parse', 'HEAD'], text=True).strip()
    dirty = subprocess.check_output([*args, 'status', '--porcelain', '--untracked-files=no'], text=True).strip()
    extra = subprocess.check_output([*args, 'ls-files', '--others', '--exclude-standard', 'src/vgar'], text=True).strip()
    if revision != BUILDER_PIN or dirty or extra:
        raise ValueError('Source builder must be the clean pinned VGAR checkout ' + BUILDER_PIN)
    return revision


def finish(output: Path, payload: dict, metadata: dict) -> dict:
    payload['metadata'].update(metadata)
    write_json(output / 'graph.json', payload)
    with (output / 'index.html').open('x', encoding='utf-8') as stream:
        stream.write(render_html(payload))
    manifest = dict(status='READY', graph_version=payload['metadata']['graph_version'],
                    nodes=len(payload['nodes']), edges=len(payload['edges']),
                    html=str(output / 'index.html'), database=str(output / 'graph.db'),
                    model_calls=0, docker_calls=0, **metadata)
    write_json(output / 'manifest.json', manifest)
    # Root files only: source inventories live in source-identity.json.
    write_json(output / 'checksums.json', {p.name: sha(p) for p in sorted(output.iterdir()) if p.is_file()})
    return manifest


def export_database(database: Path, graph_version: str, output: Path, *, name: str | None = None) -> dict:
    database = Path(database).resolve(strict=True)
    if not graph_version or not graph_version.strip():
        raise ValueError('Explicit graph version is required')
    listed = versions(database)
    if not any(r['graph_version'] == graph_version and r['status'] == 'ready' for r in listed):
        raise ValueError('Selected graph version is missing or not ready')
    output = new_output(output, database)
    try:
        backup_database(database, output / 'graph.db')
        payload = read_snapshot(output / 'graph.db', graph_version)
        return finish(output, payload, dict(display_name=name or payload['metadata']['repo_key'],
                      origin='VGAR_DATABASE_SNAPSHOT', source_database=str(database),
                      created_utc=datetime.now(timezone.utc).isoformat(),
                      scope='Consistent backup of selected VGAR database version; agent use requires matching session/audit evidence. Not live.'))
    except Exception as error:
        write_json(output / 'failure.json', dict(status='ERROR', error=str(error)))
        raise


def build_zip(archive: Path, output: Path, *, name: str | None = None,
              builder: Path = DEFAULT_BUILDER, python: Path = DEFAULT_PYTHON,
              profile: str = 'standard') -> dict:
    return _build_source(archive, output, kind='zip', name=name, builder=builder, python=python, profile=profile)


def build_folder(source: Path, output: Path, *, name: str | None = None,
                 builder: Path = DEFAULT_BUILDER, python: Path = DEFAULT_PYTHON,
                 profile: str = 'standard') -> dict:
    return _build_source(source, output, kind='folder', name=name, builder=builder, python=python, profile=profile)


def _build_source(input_path: Path, output: Path, *, kind: str, name: str | None,
                  builder: Path, python: Path, profile: str) -> dict:
    if profile not in ZIP_PROFILES:
        raise ValueError('Unknown source profile: ' + profile)
    limits = ZIP_PROFILES[profile]
    reject_links(Path(input_path).absolute())
    input_path = Path(input_path).resolve(strict=True)
    if kind == 'folder' and not input_path.is_dir():
        raise ValueError('Folder input must be a directory')
    revision = validate_builder(builder)
    if not Path(python).is_file():
        raise FileNotFoundError('Builder Python not found; pass --python for an existing VGAR environment')
    output = new_output(output, input_path)
    try:
        prepare = extract_source if kind == 'zip' else copy_source
        identity = prepare(input_path, output / 'source', max_entries=limits['max_entries'],
                           max_python_files=limits['max_python_files'])
        write_json(output / 'source-identity.json', identity)
        display = name or (input_path.stem if kind == 'zip' else input_path.name)
        source_revision = ('archive-sha256:' + identity['archive_sha256'] if kind == 'zip'
                           else 'folder-sha256:' + identity['source_inventory_sha256'])
        command = [str(python), '-I', '-B', str(ROOT / 'build_worker.py'), '--builder', str(Path(builder).resolve()),
                   '--source', str(output / 'source'), '--output', str(output), '--name', display, '--revision', source_revision,
                   '--max-nodes', str(limits['max_nodes']), '--max-edges', str(limits['max_edges'])]
        with (output / 'build.stdout.log').open('xb') as stdout, (output / 'build.stderr.log').open('xb') as stderr:
            result = subprocess.run(command, cwd=ROOT, env=dict(os.environ, PYTHONUTF8='1', PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1'),
                                    stdout=stdout, stderr=stderr, timeout=limits['timeout_seconds'])
        if result.returncode:
            raise RuntimeError('VGAR build failed; inspect build.stderr.log in ' + str(output))
        if kind == 'zip':
            if sha(input_path) != identity['archive_sha256']:
                raise ValueError('Input ZIP changed during build')
            provenance = dict(source_archive=str(input_path), archive_sha256=identity['archive_sha256'])
        else:
            verify_source(input_path, identity)
            provenance = dict(source_folder=str(input_path), source_inventory_sha256=identity['source_inventory_sha256'],
                              skipped_directories=identity['skipped_directories'], scanned_entries=identity['scanned_entries'])
        report = json.loads((output / 'build-report.json').read_text(encoding='utf-8'))
        validate_builder(builder)
        module_path = (Path(builder).resolve() / 'src/vgar/graph/builder.py').resolve(strict=True)
        if (Path(report['builder_module']) != module_path
                or report['builder_module_sha256'] != sha(module_path)):
            raise ValueError('Imported VGAR builder provenance mismatch')
        payload = read_snapshot(output / 'graph.db', report['graph_version'],
                                max_nodes=limits['max_nodes'], max_edges=limits['max_edges'])
        return finish(output, payload, dict(display_name=display, origin='INDEPENDENT_ZIP_BUILD' if kind == 'zip' else 'INDEPENDENT_FOLDER_BUILD',
                      **provenance, builder_commit=revision, builder_module=str(module_path),
                      builder_module_sha256=report['builder_module_sha256'],
                      created_utc=datetime.now(timezone.utc).isoformat(),
                      python_files=identity['python_files'], analyzed_files=len(report['analyzed_files']),
                      partial_files=report['partial_files'], non_python_files=identity['non_python_files'],
                      skipped_files=identity['skipped_files'], layers=dict(resolver='static', scip='off', lsp='off', tsg='off', joern='off', jarvis='off'),
                      input_profile=profile, source_limits=limits, **({'zip_limits': limits} if kind == 'zip' else {}),
                      scope=f'Independent static Python build from {kind} copy; not proof of agent use. No target code executed. Not full Arch-CPG.'))
    except Exception as error:
        location = {'source_archive' if kind == 'zip' else 'source_folder': str(input_path)}
        write_json(output / 'failure.json', dict(status='ERROR', error=str(error), **location, input_profile=profile))
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    z = sub.add_parser('zip', help='Build an independent graph from Python ZIP source')
    z.add_argument('--zip', type=Path, required=True, dest='archive')
    z.add_argument('--builder', type=Path, default=DEFAULT_BUILDER)
    z.add_argument('--python', type=Path, default=DEFAULT_PYTHON)
    z.add_argument('--profile', choices=tuple(ZIP_PROFILES), default='standard',
                   help='Bounded ZIP input profile; large permits 20000 entries / 3000 Python files')
    f = sub.add_parser('folder', help='Build an independent graph from a copy of a Python source folder')
    f.add_argument('--folder', type=Path, required=True, dest='source')
    f.add_argument('--builder', type=Path, default=DEFAULT_BUILDER)
    f.add_argument('--python', type=Path, default=DEFAULT_PYTHON)
    f.add_argument('--profile', choices=tuple(ZIP_PROFILES), default='standard')
    d = sub.add_parser('database', help='Back up and export an explicit ready graph version')
    d.add_argument('--database', type=Path, required=True)
    d.add_argument('--graph-version', required=True)
    v = sub.add_parser('versions', help='Read graph identities/statuses; no output graph created')
    v.add_argument('--database', type=Path, required=True)
    for p in (z, f, d):
        p.add_argument('--output', type=Path, required=True, help='NEW directory; never overwritten')
        p.add_argument('--name')
    args = parser.parse_args()
    try:
        if args.command == 'versions':
            result = versions(args.database)
        elif args.command == 'database':
            result = export_database(args.database, args.graph_version, args.output, name=args.name)
        elif args.command == 'folder':
            result = build_folder(args.source, args.output, name=args.name, builder=args.builder,
                                  python=args.python, profile=args.profile)
        else:
            result = build_zip(args.archive, args.output, name=args.name, builder=args.builder,
                               python=args.python, profile=args.profile)
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps(dict(status='ERROR', error=str(error)), ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
