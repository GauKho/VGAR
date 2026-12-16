import importlib
import json
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def module(name):
    assert (ROOT / (name + '.py')).exists(), name + ' not implemented'
    return importlib.import_module(name)


def archive(path, entries):
    with zipfile.ZipFile(path, 'w') as z:
        for name, body in entries:
            info = zipfile.ZipInfo(name)
            # ZipInfo normalizes backslashes on Windows; retain the actual unsafe
            # archive name so the extraction test exercises hostile input.
            info.filename = name
            z.writestr(info, body)
    return path


def database(path, status='ready'):
    with sqlite3.connect(path) as db:
        db.executescript('''
CREATE TABLE graph_metadata(graph_version TEXT PRIMARY KEY, repo_key TEXT, repository_revision TEXT, status TEXT, metadata_json TEXT);
CREATE TABLE nodes(graph_version TEXT,id TEXT,type TEXT,repo_key TEXT,name TEXT,qualified_name TEXT,path TEXT,start_line INTEGER,start_col INTEGER,end_line INTEGER,end_col INTEGER,content_hash TEXT,properties_json TEXT);
CREATE TABLE edges(graph_version TEXT,id TEXT,type TEXT,source_id TEXT,target_id TEXT,confidence REAL,resolution TEXT,provenance_json TEXT,properties_json TEXT);
''')
        for version in ('v1', 'v2'):
            db.execute('INSERT INTO graph_metadata VALUES(?,?,?,?,?)', (version, 'other-repo', 'rev', status, '{}'))
            for key in ('a', 'b'):
                db.execute('INSERT INTO nodes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (version, key, 'Function', 'other-repo', key, key, 'module.py', 1, 0, 2, 0, 'hash', '{}'))
            for i, kind in enumerate(('CALLS', 'MAY_CALL', 'CFG_NEXT', 'IMPLEMENTS')):
                db.execute('INSERT INTO edges VALUES(?,?,?,?,?,?,?,?,?)', (version, str(i), kind, 'a', 'b', .8, 'heuristic', '{}', '{}'))
    return path


def test_zip_common_wrapper_and_exclusions_keep_input_bytes(tmp_path):
    m = module('archive_input')
    z = archive(tmp_path / 'sample.zip', [('project/app.py', 'def hello(): pass\n'), ('project/.git/HEAD', 'no'), ('project/node_modules/lib/a.py', 'no')])
    before = z.read_bytes()
    result = m.extract_source(z, tmp_path / 'source')
    assert (tmp_path / 'source/app.py').is_file()
    assert not (tmp_path / 'source/.git').exists()
    assert result['python_files'] == 1 and result['skipped_files'] == 2
    assert z.read_bytes() == before


@pytest.mark.parametrize('name', ['../escape.py', '/absolute.py', 'C:/escape.py', 'a\\evil.py', 'a:stream.py', 'CON.py', 'dir/file.py.', 'a/../evil.py'])
def test_reject_unsafe_zip_before_output(tmp_path, name):
    m = module('archive_input')
    z = archive(tmp_path / 'unsafe.zip', [('ok.py', 'pass'), (name, 'pass')])
    with pytest.raises(ValueError):
        m.extract_source(z, tmp_path / 'source')
    assert not (tmp_path / 'source').exists()


def test_reject_case_collisions_links_and_expansion_limit(tmp_path):
    m = module('archive_input')
    z = archive(tmp_path / 'collision.zip', [('a.py', 'pass'), ('A.py', 'pass')])
    with pytest.raises(ValueError):
        m.extract_source(z, tmp_path / 'source')
    with zipfile.ZipFile(tmp_path / 'link.zip', 'w') as out:
        link = zipfile.ZipInfo('link.py')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        out.writestr(link, 'outside')
    with pytest.raises(ValueError):
        m.extract_source(tmp_path / 'link.zip', tmp_path / 'source')
    z = archive(tmp_path / 'large.zip', [('a.py', 'x' * 40)])
    with pytest.raises(ValueError):
        m.extract_source(z, tmp_path / 'source', max_expanded=20)
    assert not (tmp_path / 'source').exists()


def test_large_profile_extracts_more_python_files_without_extracting_git(tmp_path):
    m = module('archive_input')
    files = [('repo/module' + str(i) + '.py', 'VALUE = 1\n') for i in range(1001)]
    files.append(('repo/.git/HEAD', 'ref: refs/heads/main'))
    zipped = archive(tmp_path / 'large-repo.zip', files)
    with pytest.raises(ValueError, match='1001.*1000'):
        m.extract_source(zipped, tmp_path / 'standard')
    result = m.extract_source(zipped, tmp_path / 'large', max_entries=20_000, max_python_files=3000)
    assert result['python_files'] == 1001
    assert result['skipped_files'] == 1
    assert not (tmp_path / 'large/.git').exists()


def test_entry_error_reports_actual_count_and_limit_before_extraction(tmp_path):
    m = module('archive_input')
    zipped = archive(tmp_path / 'entries.zip', [('repo/a.py', 'pass'), ('repo/b.py', 'pass')])
    with pytest.raises(ValueError, match='2.*1'):
        m.extract_source(zipped, tmp_path / 'source', max_entries=1)
    assert not (tmp_path / 'source').exists()


def test_large_profile_still_rejects_unsafe_input_and_source_budget(tmp_path):
    m = module('archive_input')
    zipped = archive(tmp_path / 'escape-large.zip', [('repo/a.py', 'pass'), ('../escape.py', 'pass')])
    with pytest.raises(ValueError, match='Unsafe'):
        m.extract_source(zipped, tmp_path / 'unsafe', max_entries=20_000, max_python_files=3000)
    zipped = archive(tmp_path / 'expanded-large.zip', [('repo/a.py', 'x' * 40)])
    with pytest.raises(ValueError, match='40.*20'):
        m.extract_source(zipped, tmp_path / 'expanded', max_entries=20_000, max_python_files=3000, max_expanded=20)
    assert not (tmp_path / 'unsafe').exists()
    assert not (tmp_path / 'expanded').exists()


def test_large_profile_is_explicit_and_standard_limits_stay_fixed():
    m = module('repository_graph')
    assert m.ZIP_PROFILES['standard'] == {'max_entries': 5000, 'max_python_files': 1000, 'timeout_seconds': 180,
                                          'max_nodes': 100_000, 'max_edges': 200_000}
    assert m.ZIP_PROFILES['large'] == {'max_entries': 20_000, 'max_python_files': 3000, 'timeout_seconds': 300,
                                       'max_nodes': 250_000, 'max_edges': 500_000}


def test_graph_export_preserves_explicit_node_and_edge_caps(tmp_path):
    m = module('graph_data')
    path = database(tmp_path / 'input.db')
    with pytest.raises(ValueError, match='2.*1'):
        m.read_snapshot(path, 'v1', max_nodes=1)
    with pytest.raises(ValueError, match='4.*3'):
        m.read_snapshot(path, 'v1', max_edges=3)
    data = m.read_snapshot(path, 'v1', max_nodes=2, max_edges=4)
    assert len(data['nodes']) == 2 and len(data['edges']) == 4


def test_database_exports_exact_version_all_relations_without_writes(tmp_path):
    m = module('repository_graph')
    path = database(tmp_path / 'input.db')
    before = path.read_bytes()
    report = m.export_database(path, 'v1', tmp_path / 'output', name='Other project')
    data = json.loads((tmp_path / 'output/graph.json').read_text(encoding='utf-8'))
    assert report['status'] == 'READY' and data['metadata']['graph_version'] == 'v1'
    assert len(data['nodes']) == 2 and len(data['edges']) == 4
    assert {e['type'] for e in data['edges']} == {'CALLS', 'MAY_CALL', 'CFG_NEXT', 'IMPLEMENTS'}
    assert data['metadata']['origin'] == 'VGAR_DATABASE_SNAPSHOT'
    assert data['metadata']['display_name'] == 'Other project'
    assert path.read_bytes() == before
    assert not Path(str(path) + '-journal').exists()
    with pytest.raises(FileExistsError):
        m.export_database(path, 'v1', tmp_path / 'output')


def test_wal_backup_sees_committed_data_without_checkpointing_input(tmp_path):
    m = module('repository_graph')
    path = database(tmp_path / 'input.db')
    conn = sqlite3.connect(path)
    try:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute("UPDATE nodes SET name='committed-in-WAL' WHERE graph_version='v1'")
        conn.commit()
        before = path.read_bytes(), Path(str(path) + '-wal').read_bytes()
        m.export_database(path, 'v1', tmp_path / 'output')
        payload = json.loads((tmp_path / 'output/graph.json').read_text(encoding='utf-8'))
        assert payload['nodes'][0]['name'] == 'committed-in-WAL'
        assert (path.read_bytes(), Path(str(path) + '-wal').read_bytes()) == before
        assert not Path(str(tmp_path / 'output/graph.db') + '-wal').exists()
    finally:
        conn.close()


@pytest.mark.parametrize('version,status', [('', 'ready'), ('missing', 'ready'), ('v1', 'building')])
def test_database_missing_or_unready_version_is_rejected(tmp_path, version, status):
    m = module('repository_graph')
    with pytest.raises(ValueError):
        m.export_database(database(tmp_path / 'input.db', status), version, tmp_path / 'output')
    assert not (tmp_path / 'output/index.html').exists()


def test_dangling_edge_and_incompatible_schema_are_errors(tmp_path):
    m = module('repository_graph')
    path = database(tmp_path / 'input.db')
    with sqlite3.connect(path) as db:
        db.execute("UPDATE edges SET target_id='gone'")
    with pytest.raises(ValueError, match='endpoint'):
        m.export_database(path, 'v1', tmp_path / 'output')
    bad = tmp_path / 'other.db'
    with sqlite3.connect(bad) as db:
        db.execute('CREATE TABLE unrelated(id)')
    with pytest.raises(ValueError, match='schema'):
        m.export_database(bad, 'v1', tmp_path / 'bad-output')


def test_generic_html_escapes_input_and_has_no_shopflow_presets_or_network(tmp_path):
    m = module('repository_graph')
    m.export_database(database(tmp_path / 'input.db'), 'v1', tmp_path / 'output', name='</script><script>BAD()</script>')
    html = (tmp_path / 'output/index.html').read_text(encoding='utf-8')
    assert '</script><script>BAD()' not in html
    assert r'\u003c/script\u003e' in html
    assert 'ShopFlow' not in html and 'quote_order' not in html
    assert '<script src=' not in html and "connect-src 'none'" in html
    assert 'VGAR_DATABASE_SNAPSHOT' in html


def test_two_real_python_archives_build_without_executing_target_code(tmp_path, monkeypatch):
    m = module('repository_graph')
    marker = tmp_path / 'EXECUTED'
    external_trace = tmp_path / 'outside-output-trace.jsonl'
    monkeypatch.setenv('VGAR_GRAPH_DEBUG_LOG', str(external_trace))
    first = archive(tmp_path / 'calculator.zip', [('calculator/main.py', f'from util import double\nfrom pathlib import Path\nPath({str(marker)!r}).touch()\ndef calculate(x):\n    return double(x)\n'), ('calculator/util.py', 'def double(x):\n    return x * 2\n')])
    second = archive(tmp_path / 'library.zip', [('lib/books.py', 'class Book:\n    def title(self):\n        return "A"\n')])
    a = m.build_zip(first, tmp_path / 'calculator', name='Calculator')
    b = m.build_zip(second, tmp_path / 'library', name='Library')
    assert not marker.exists()
    assert not external_trace.exists(), 'Caller graph trace settings must not leak into isolated build'
    assert a['status'] == b['status'] == 'READY'
    assert a['graph_version'] != b['graph_version']
    pa = json.loads((tmp_path / 'calculator/graph.json').read_text(encoding='utf-8'))
    pb = json.loads((tmp_path / 'library/graph.json').read_text(encoding='utf-8'))
    assert {'calculate', 'double'} <= {n['name'] for n in pa['nodes']}
    assert 'CALLS' in {e['type'] for e in pa['edges']}
    assert 'Book' in {n['name'] for n in pb['nodes']}
    assert pa['metadata']['origin'] == 'INDEPENDENT_ZIP_BUILD'
    assert a['model_calls'] == a['docker_calls'] == 0


def test_non_python_zip_is_not_reported_as_supported_graph(tmp_path):
    m = module('repository_graph')
    z = archive(tmp_path / 'js.zip', [('app.js', 'console.log(1)')])
    with pytest.raises(ValueError, match='Python'):
        m.build_zip(z, tmp_path / 'output')
    assert not (tmp_path / 'output/index.html').exists()


def test_cli_works_with_isolated_python_and_lists_explicit_versions(tmp_path):
    path = database(tmp_path / 'input.db')
    result = subprocess.run([sys.executable, '-I', '-B', str(ROOT / 'repository_graph.py'), 'versions', '--database', str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert [r['graph_version'] for r in json.loads(result.stdout)] == ['v1', 'v2']


def test_output_cannot_be_inside_a_git_working_tree(tmp_path):
    m = module('repository_graph')
    repo = tmp_path / 'repo'
    (repo / '.git').mkdir(parents=True)
    path = database(tmp_path / 'input.db')
    with pytest.raises(ValueError, match='working tree'):
        m.export_database(path, 'v1', repo / 'new-graph')
    assert not (repo / 'new-graph').exists()


@pytest.mark.parametrize('directory', ['.venv', 'node_modules', '.git'])
def test_ignored_root_cannot_be_promoted_to_source_by_wrapper_stripping(tmp_path, directory):
    m = module('archive_input')
    z = archive(tmp_path / 'dependencies-only.zip', [(directory + '/pkg.py', 'def dependency(): pass\n')])
    with pytest.raises(ValueError, match='Python'):
        m.extract_source(z, tmp_path / 'source')
    assert not (tmp_path / 'source').exists()
