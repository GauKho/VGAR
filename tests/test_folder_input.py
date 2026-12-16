import importlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def reader():
    return importlib.import_module('folder_input')


def source(tmp_path):
    root = tmp_path / 'project'
    root.mkdir()
    (root / 'main.py').write_text('def hello():\n    return 1\n', encoding='utf-8')
    return root


def test_copies_selected_root_and_excludes_vcs_dependencies_without_source_writes(tmp_path):
    m = reader()
    root = source(tmp_path)
    for name in ('.git', '.venv', 'node_modules', '__pycache__'):
        (root / name).mkdir()
        (root / name / 'ignored.py').write_text('do not include', encoding='utf-8')
    (root / 'README.txt').write_text('hello', encoding='utf-8')
    before = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
    result = m.copy_source(root, tmp_path / 'snapshot')
    assert (tmp_path / 'snapshot/main.py').read_bytes() == before['main.py']
    assert result['python_files'] == 1 and result['non_python_files'] == 1
    assert set(result['skipped_directories']) == {'.git', '.venv', 'node_modules', '__pycache__'}
    assert not (tmp_path / 'snapshot/.git').exists()
    assert before == {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
    m.verify_source(root, result)


@pytest.mark.parametrize('change', ['edit', 'add', 'delete'])
def test_original_source_change_is_detected(tmp_path, change):
    m = reader()
    root = source(tmp_path)
    result = m.copy_source(root, tmp_path / 'snapshot')
    if change == 'edit':
        (root / 'main.py').write_text('changed', encoding='utf-8')
    elif change == 'add':
        (root / 'extra.py').write_text('new', encoding='utf-8')
    else:
        (root / 'main.py').unlink()
    with pytest.raises(ValueError, match='changed'):
        m.verify_source(root, result)


def test_folder_identity_is_content_based_and_snapshot_destination_is_new(tmp_path):
    m = reader()
    root = source(tmp_path)
    first = m.copy_source(root, tmp_path / 'one')
    second = m.copy_source(root, tmp_path / 'two')
    assert first['source_inventory_sha256'] == second['source_inventory_sha256']
    with pytest.raises(FileExistsError):
        m.copy_source(root, tmp_path / 'one')


def test_folder_limits_and_output_overlap_fail_before_copy(tmp_path):
    m = reader()
    root = source(tmp_path)
    (root / 'other.py').write_text('pass', encoding='utf-8')
    for options in ({'max_entries': 1}, {'max_python_files': 1}, {'max_expanded': 1}):
        with pytest.raises(ValueError, match='limit'):
            m.copy_source(root, tmp_path / 'out', **options)
        assert not (tmp_path / 'out').exists()
    with pytest.raises(ValueError, match='overlap'):
        m.copy_source(root, root / 'nested-output')
    assert not (root / 'nested-output').exists()


def test_reparse_or_symbolic_link_is_rejected_without_traversal(tmp_path, monkeypatch):
    m = reader()
    root = source(tmp_path)
    real = m.reject_links

    def linked(path):
        if Path(path).name == 'main.py':
            raise ValueError('Linked path refused')
        return real(path)

    monkeypatch.setattr(m, 'reject_links', linked)
    with pytest.raises(ValueError, match='Linked'):
        m.copy_source(root, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_real_folder_build_preserves_input_and_records_origin_without_execution(tmp_path):
    m = importlib.import_module('repository_graph')
    root = source(tmp_path)
    marker = tmp_path / 'EXECUTED'
    (root / 'main.py').write_text('from pathlib import Path\nPath('+repr(str(marker))+').touch()\ndef hello():\n    return 1\n', encoding='utf-8')
    before = (root / 'main.py').read_bytes()
    report = m.build_folder(root, tmp_path / 'output', name='Folder example', profile='large')
    assert report['status'] == 'READY' and report['origin'] == 'INDEPENDENT_FOLDER_BUILD'
    assert report['source_folder'] == str(root.resolve())
    assert report['input_profile'] == 'large'
    assert report['source_limits']['max_python_files'] == 3000 and 'zip_limits' not in report
    assert report['python_files'] == report['analyzed_files'] == 1
    assert not marker.exists() and (root / 'main.py').read_bytes() == before
    payload = json.loads((tmp_path / 'output/graph.json').read_bytes())
    assert 'hello' in {n['name'] for n in payload['nodes']}
    assert report['model_calls'] == report['docker_calls'] == 0
    worker = json.loads((tmp_path / 'output/build-report.json').read_text(encoding='utf-8'))
    module_path = (m.DEFAULT_BUILDER / 'src/vgar/graph/builder.py').resolve()
    expected_hash = hashlib.sha256(module_path.read_bytes()).hexdigest()
    assert Path(worker['builder_module']) == module_path
    assert worker['builder_module_sha256'] == expected_hash
    assert report['builder_module_sha256'] == expected_hash
    assert report['builder_commit'] == m.BUILDER_PIN


def test_common_output_guard_rejects_output_under_input_folder(tmp_path):
    m = importlib.import_module('repository_graph')
    root = source(tmp_path)
    with pytest.raises(ValueError, match='input folder'):
        m.new_output(root / 'output', root)
    assert not (root / 'output').exists()


def test_parent_replacement_between_check_and_read_cannot_copy_outside_bytes(tmp_path, monkeypatch):
    m = reader()
    root = source(tmp_path)
    outside = tmp_path / 'outside'
    outside.mkdir()
    private_body = ('OUTSIDE_PRIVATE_CONTENT' + '_' * 100)[:len((root / 'main.py').read_bytes())]
    (outside / 'main.py').write_text(private_body, encoding='utf-8')
    moved = tmp_path / 'original-moved'
    real_check, real_content = m.reject_links, m._content
    armed = False
    swapped = False

    def swap_after_check(path):
        nonlocal armed, swapped
        real_check(path)
        if armed and Path(path) == root / 'main.py' and not swapped:
            root.rename(moved)
            if os.name == 'nt':
                subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(root), str(outside)],
                               check=True, capture_output=True)
            else:
                root.symlink_to(outside, target_is_directory=True)
            swapped = True
            armed = False

    def reading(path, size):
        nonlocal armed
        armed = True
        return real_content(path, size)

    monkeypatch.setattr(m, 'reject_links', swap_after_check)
    monkeypatch.setattr(m, '_content', reading)
    try:
        with pytest.raises(ValueError, match='Linked|changed|refused'):
            m.copy_source(root, tmp_path / 'snapshot')
        assert swapped
        assert not (tmp_path / 'snapshot/main.py').exists(), 'Outside bytes must never be written'
        assert (outside / 'main.py').read_text(encoding='utf-8') == private_body
    finally:
        if swapped:
            if os.name == 'nt':
                os.rmdir(root)  # Remove only the fixture junction, never its target.
            else:
                root.unlink()
