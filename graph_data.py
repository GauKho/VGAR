"""Read-only SQLite backup and exact-version export for the VGAR graph schema."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sqlite3
import time

from archive_input import reject_links, sha


def connect_readonly(path: Path, *, frozen: bool = False):
    path = Path(path).resolve(strict=True)
    reject_links(path)
    if Path(str(path) + '-wal').exists() and not Path(str(path) + '-shm').exists():
        raise ValueError('WAL without shared-memory sidecar: stop writer cleanly or supply a completed SQLite backup')
    # immutable applies only to an already completed, journal-free snapshot. Active
    # WAL inputs use SQLite's read-only WAL handling, never filesystem copying.
    suffix = '?mode=ro&immutable=1' if frozen else '?mode=ro'
    connection = sqlite3.connect(path.as_uri() + suffix, uri=True, timeout=3)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA query_only=ON')
    return connection


def versions(database: Path) -> list[dict]:
    conn = connect_readonly(database)
    try:
        return [dict(row) for row in conn.execute('SELECT graph_version,repo_key,repository_revision,status FROM graph_metadata ORDER BY graph_version')]
    except sqlite3.DatabaseError as error:
        raise ValueError('Unsupported VGAR database schema: ' + str(error)) from error
    finally:
        conn.close()


def backup_database(database: Path, output: Path) -> None:
    if output.exists():
        raise FileExistsError('Database snapshot already exists')
    source = connect_readonly(database)
    target = sqlite3.connect(output)
    started = time.monotonic()

    def progress(status, remaining, total):
        if time.monotonic() - started > 30:
            raise TimeoutError('SQLite backup exceeded 30 seconds; retry when writer is idle')

    try:
        source.backup(target, pages=256, progress=progress, sleep=.05)
        target.execute('PRAGMA journal_mode=DELETE')
        target.commit()
    finally:
        target.close()
        source.close()


def read_snapshot(database: Path, graph_version: str, *, max_nodes: int = 100_000, max_edges: int = 200_000) -> dict:
    if not graph_version or not graph_version.strip():
        raise ValueError('Explicit graph version is required')
    if any(Path(str(database)+s).exists() for s in ('-wal', '-shm', '-journal')):
        raise ValueError('Exporter requires a completed standalone snapshot')
    conn = connect_readonly(database, frozen=True)
    try:
        conn.execute('BEGIN')
        row = conn.execute('SELECT graph_version,repo_key,repository_revision,status,metadata_json FROM graph_metadata WHERE graph_version=?', (graph_version,)).fetchone()
        if row is None or row['status'] != 'ready':
            raise ValueError('Selected graph version is missing or not ready')
        metadata = {k: row[k] for k in ('graph_version', 'repo_key', 'repository_revision', 'status')}
        metadata['document_metadata'] = json.loads(row['metadata_json'])
        node_count = conn.execute('SELECT COUNT(*) FROM nodes WHERE graph_version=?', (graph_version,)).fetchone()[0]
        edge_count = conn.execute('SELECT COUNT(*) FROM edges WHERE graph_version=?', (graph_version,)).fetchone()[0]
        if node_count > max_nodes:
            raise ValueError(f'Graph node limit exceeded: {node_count} nodes; limit {max_nodes}')
        if edge_count > max_edges:
            raise ValueError(f'Graph edge limit exceeded: {edge_count} edges; limit {max_edges}')
        nodes = []
        for row in conn.execute('SELECT id,type,repo_key,name,qualified_name,path,start_line,start_col,end_line,end_col,content_hash,properties_json FROM nodes WHERE graph_version=? ORDER BY id', (graph_version,)):
            n = dict(row)
            n['properties'] = json.loads(n.pop('properties_json'))
            nodes.append(n)
        ids = {n['id'] for n in nodes}
        if len(ids) != len(nodes):
            raise ValueError('Duplicate node IDs')
        edges = []
        for row in conn.execute('SELECT id,type,source_id,target_id,confidence,resolution,provenance_json,properties_json FROM edges WHERE graph_version=? ORDER BY id', (graph_version,)):
            e = dict(row)
            if e['source_id'] not in ids or e['target_id'] not in ids:
                raise ValueError('Edge endpoint outside selected snapshot')
            e['properties'] = json.loads(e.pop('properties_json'))
            e['provenance'] = json.loads(e.pop('provenance_json'))
            edges.append(e)
        if len({e['id'] for e in edges}) != len(edges):
            raise ValueError('Duplicate edge IDs')
        conn.commit()
    except sqlite3.DatabaseError as error:
        raise ValueError('Unsupported VGAR database schema: ' + str(error)) from error
    finally:
        conn.close()
    metadata.update(node_count=len(nodes), edge_count=len(edges), database_sha256=sha(database),
                    node_types=dict(sorted(Counter(n['type'] for n in nodes).items())),
                    edge_types=dict(sorted(Counter(e['type'] for e in edges).items())))
    return dict(metadata=metadata, nodes=nodes, edges=edges)


def render_html(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    for character, escaped in (('&', r'\u0026'), ('<', r'\u003c'), ('>', r'\u003e'), ('\u2028', r'\u2028'), ('\u2029', r'\u2029')):
        encoded = encoded.replace(character, escaped)
    template = Path(__file__).with_name('viewer.html').read_text(encoding='utf-8')
    return template.replace('__VGAR_GRAPH_DATA__', encoded)
