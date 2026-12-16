"""Bounded read-only inventory and copy of a selected repository folder."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import stat

from archive_input import IGNORED, reject_links
from source_handles import directory_entries, read_file


def _digest(inventory: dict) -> str:
    raw = json.dumps(inventory, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _content(path: Path, expected_size: int) -> bytes:
    reject_links(path)
    content = read_file(path, 2_000_001)
    if len(content) > 2_000_000 or len(content) != expected_size:
        raise ValueError('Source folder changed or file limit exceeded: ' + str(path))
    return content


def _scan(source: Path, *, max_entries: int, max_python_files: int, max_expanded: int) -> tuple[list, dict]:
    reject_links(source)
    if not source.is_dir():
        raise ValueError('Input folder must be an existing directory')
    if source.name.casefold() in IGNORED:
        raise ValueError('No supported Python source: selected folder is excluded')
    pending = [source]
    files = []
    names = set()
    skipped_directories = []
    skipped_files = scanned = total = python_files = 0
    while pending:
        directory = pending.pop()
        reject_links(directory)
        with directory_entries(directory) as listing:
            for entry in listing:
                scanned += 1
                if scanned > max_entries:
                    raise ValueError(f'Folder entry limit exceeded: {scanned}; limit {max_entries}')
                path = directory / entry.name
                reject_links(path)
                info = entry.stat(follow_symlinks=False)
                relative = path.relative_to(source).as_posix()
                if entry.name.casefold() in IGNORED:
                    if stat.S_ISDIR(info.st_mode):
                        skipped_directories.append(relative)
                    else:
                        skipped_files += 1
                    continue
                if len(Path(relative).parts) > 30 or len(relative) > 220:
                    raise ValueError('Folder path limit exceeded: ' + relative)
                folded = relative.casefold()
                if folded in names:
                    raise ValueError('Duplicate/colliding folder paths: ' + relative)
                names.add(folded)
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode):
                    if info.st_size > 2_000_000:
                        raise ValueError('Folder file limit exceeded (2 MB): ' + relative)
                    total += info.st_size
                    if total > max_expanded:
                        raise ValueError(f'Folder source size limit exceeded: {total}; limit {max_expanded}')
                    python_files += relative.endswith('.py')
                    if python_files > max_python_files:
                        raise ValueError(f'Python file limit exceeded: {python_files}; limit {max_python_files}')
                    files.append((relative, info.st_size))
                else:
                    raise ValueError('Special source file refused: ' + relative)
    if not python_files:
        raise ValueError('No supported Python source files in folder')
    return sorted(files), dict(python_files=python_files, non_python_files=len(files)-python_files,
                               skipped_files=skipped_files, skipped_directories=sorted(skipped_directories),
                               scanned_entries=scanned, copied_bytes=total)


def verify_source(source: Path, identity: dict) -> None:
    """Check included content and membership; ignored dependencies do not affect identity."""
    source = Path(source)
    try:
        files, _ = _scan(source, **identity['source_limits'])
        inventory = {relative: hashlib.sha256(_content(source / relative, size)).hexdigest() for relative, size in files}
    except (OSError, ValueError) as error:
        raise ValueError('Source folder changed or is no longer readable: ' + str(error)) from error
    if inventory != identity['source_files']:
        raise ValueError('Source folder changed during snapshot/build')


def copy_source(source: Path, destination: Path, *, max_entries: int = 5000,
                max_python_files: int = 1000, max_expanded: int = 250_000_000) -> dict:
    source, destination = Path(source).absolute(), Path(destination).absolute()
    reject_links(source)
    reject_links(destination)
    if destination.resolve().is_relative_to(source.resolve()) or source.resolve().is_relative_to(destination.resolve()):
        raise ValueError('Input/output folder overlap')
    if destination.exists():
        raise FileExistsError('Source destination already exists')
    limits = dict(max_entries=max_entries, max_python_files=max_python_files, max_expanded=max_expanded)
    files, metadata = _scan(source, **limits)
    destination.mkdir(parents=True, exist_ok=False)
    inventory = {}
    for relative, size in files:
        content = _content(source / relative, size)
        target = destination / relative
        if not target.resolve().is_relative_to(destination.resolve()):
            raise ValueError('Folder copy path escape')
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(content)
        inventory[relative] = hashlib.sha256(content).hexdigest()
    identity = dict(source_files=inventory, source_inventory_sha256=_digest(inventory),
                    source_limits=limits, source_folder=str(source.resolve()), stripped_wrapper=None, **metadata)
    verify_source(source, identity)
    return identity
