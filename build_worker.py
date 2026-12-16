"""Pinned VGAR builder worker. Imports only the trusted builder, never target code."""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
# Do not inherit a live demo's trace destination, resolver switches or database
# settings. This process owns only its new output directory.
for key in list(os.environ):
    if key.upper().startswith('VGAR_'):
        os.environ.pop(key)
os.environ.update(PYTHON_DOTENV_DISABLED='1', PYTHONDONTWRITEBYTECODE='1')


def main():
    parser = argparse.ArgumentParser()
    for key in ('builder', 'source', 'output', 'name', 'revision'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--max-nodes', type=int, default=100_000, choices=(100_000, 250_000))
    parser.add_argument('--max-edges', type=int, default=200_000, choices=(200_000, 500_000))
    args = parser.parse_args()
    sys.path.insert(0, str(Path(args.builder) / 'src'))
    from vgar.graph.builder import PythonGraphBuilder
    from vgar.graph.sqlite_store import SQLiteGraphStore
    module_path = Path(inspect.getfile(PythonGraphBuilder)).resolve(strict=True)
    if module_path != (Path(args.builder).resolve() / 'src/vgar/graph/builder.py'):
        raise ValueError('Imported builder is outside the pinned VGAR source')
    module_hash = hashlib.sha256(module_path.read_bytes()).hexdigest()

    source = Path(args.source)
    # No environment-derived resolver configuration, no target imports/install.
    builder = PythonGraphBuilder(repo_key=args.name, repository_revision=args.revision)
    document = builder.build(source)
    output = Path(args.output)
    counts = dict(nodes=len(document['nodes']), edges=len(document['edges']),
                  max_nodes=args.max_nodes, max_edges=args.max_edges)
    (output / 'graph-size.json').write_text(json.dumps(counts, indent=2), encoding='utf-8')
    if counts['nodes'] > args.max_nodes or counts['edges'] > args.max_edges:
        raise ValueError('Built graph exceeds viewer limits: ' + json.dumps(counts))
    store = SQLiteGraphStore(output / 'graph.db', graph_version=document['graph_version'])
    store.ingest(document, sources={n['path']: (source/n['path']).read_bytes() for n in document['nodes'] if n['type'] == 'File'})
    if not store.is_ready(document['graph_version']):
        raise ValueError('Builder database not ready')
    report = dict(graph_version=document['graph_version'], statistics=document.get('statistics', {}),
                  builder_module=str(module_path), builder_module_sha256=module_hash,
                  analyzed_files=[n['path'] for n in document['nodes'] if n['type'] == 'File'],
                  partial_files=[n['path'] for n in document['nodes'] if n['type'] == 'File' and n.get('properties', {}).get('parse_status') != 'parsed'])
    (output / 'build-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
