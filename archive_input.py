"""Bounded ZIP extraction into a new source copy; never execute repository files."""
from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

IGNORED = {'.git', '.hg', '.svn', '.venv', 'venv', 'env', '__pycache__', '.pytest_cache',
           '.mypy_cache', '.tox', 'node_modules', 'build', 'dist', '.idea', '.vscode'}
RESERVED = re.compile(r'^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', re.I)


def sha(path: Path) -> str:
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def reject_links(path: Path) -> None:
    for item in (path, *path.parents):
        if item.exists():
            info = item.lstat()
            if item.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('Linked path refused: ' + str(item))


def member_parts(info: zipfile.ZipInfo) -> tuple[str, ...]:
    if info.orig_filename != info.filename:
        raise ValueError('ZIP member was normalized by platform: ' + info.orig_filename)
    name = info.filename.rstrip('/')
    parts = name.split('/')
    mode = info.external_attr >> 16
    if (not name or '\\' in name or name.startswith('/') or info.flag_bits & 1
            or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
        raise ValueError('Unsafe ZIP member: ' + info.filename)
    for part in parts:
        if (part in ('', '.', '..') or part.endswith(('.', ' ')) or RESERVED.match(part)
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)):
            raise ValueError('Unsafe ZIP member: ' + info.filename)
    if len(parts) > 30 or len(name) > 220:
        raise ValueError('ZIP path limit exceeded')
    return tuple(parts)


def extract_source(archive: Path, destination: Path, *, max_expanded: int = 250_000_000,
                   max_entries: int = 5000, max_python_files: int = 1000) -> dict:
    archive, destination = Path(archive), Path(destination)
    reject_links(archive)
    reject_links(destination)
    if destination.exists():
        raise FileExistsError('Source destination already exists')
    if archive.stat().st_size > 100_000_000:
        raise ValueError('ZIP exceeds 100 MB')
    before = sha(archive)
    with zipfile.ZipFile(archive) as zipped:
        entries = zipped.infolist()
        if len(entries) > max_entries:
            raise ValueError(f'ZIP entry limit exceeded: {len(entries)} entries; limit {max_entries}. '
                             'This count includes .git/dependency entries even though they are not extracted. '
                             'For a larger Python repo, select -Profile Large (CLI: --profile large) '
                             'or use a source-only ZIP.')
        expanded = sum(i.file_size for i in entries)
        if expanded > max_expanded:
            raise ValueError(f'ZIP expanded size limit exceeded: {expanded} bytes; limit {max_expanded}. '
                             'Use a smaller source-only ZIP.')
        names = {}
        files = []
        for info in entries:
            parts = member_parts(info)
            key = '/'.join(parts).casefold()
            if key in names:
                raise ValueError('Duplicate/colliding ZIP names')
            names[key] = info.is_dir()
            if info.file_size > 2_000_000:
                raise ValueError('ZIP member exceeds 2 MB: ' + info.filename)
            if not info.is_dir():
                files.append((info, parts))
        for key in names:
            for parent in PurePosixPath(key).parents:
                if str(parent) in names and not names[str(parent)]:
                    raise ValueError('ZIP file/directory collision')
        strip = bool(files) and len({parts[0] for _, parts in files}) == 1 and all(len(parts) > 1 for _, parts in files)
        planned = []
        skipped = 0
        for info, parts in files:
            relative = parts[1:] if strip else parts
            # Check original components: stripping a sole .venv/node_modules
            # wrapper must not promote dependencies into application source.
            if any(p.casefold() in IGNORED for p in parts[:-1]):
                skipped += 1
                continue
            planned.append((info, relative))
        python_count = sum(parts[-1].endswith('.py') for _, parts in planned)
        if not python_count:
            raise ValueError('No supported Python source files in ZIP')
        if python_count > max_python_files:
            raise ValueError(f'Python file limit exceeded: {python_count} files; limit {max_python_files}. '
                             'For a larger Python repo, select -Profile Large (CLI: --profile large) '
                             'or use a smaller source scope.')
        destination.mkdir(parents=True, exist_ok=False)
        inventory = {}
        for info, parts in planned:
            target = destination.joinpath(*parts)
            if not target.resolve().is_relative_to(destination.resolve()):
                raise ValueError('ZIP path escape')
            target.parent.mkdir(parents=True, exist_ok=True)
            content = zipped.read(info)
            if len(content) != info.file_size:
                raise ValueError('ZIP member size mismatch')
            with target.open('xb') as stream:
                stream.write(content)
            inventory['/'.join(parts)] = hashlib.sha256(content).hexdigest()
    if sha(archive) != before:
        raise ValueError('ZIP changed during extraction')
    return dict(archive_sha256=before, source_files=inventory, python_files=python_count,
                skipped_files=skipped, non_python_files=len(planned)-python_count,
                stripped_wrapper=files[0][1][0] if strip else None)
