"""Read selected source through handles that refuse links before reading bytes."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import stat


@contextmanager
def _windows_open(path: Path, directory: bool):
    from ctypes import wintypes as w

    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.CreateFileW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    api.CreateFileW.restype = w.HANDLE
    api.CloseHandle.argtypes = (w.HANDLE,)
    api.GetFileInformationByHandleEx.argtypes = (w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD)
    api.GetFinalPathNameByHandleW.argtypes = (w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD)
    api.GetFinalPathNameByHandleW.restype = w.DWORD
    api.GetFileType.argtypes = (w.HANDLE,)
    handles = []
    path = Path(os.path.abspath(path))
    components = [*reversed(path.parents), path]
    try:
        for index, item in enumerate(components):
            is_directory = index < len(components)-1 or directory
            # Open the link object itself, then reject it. Hold all ancestors
            # without WRITE/DELETE sharing until enumeration/read finishes.
            handle = api.CreateFileW(str(item), 0x81 if is_directory else 0x80000000,
                                     1, None, 3, 0x00200000 | 0x02000000, None)
            if handle == w.HANDLE(-1).value:
                raise OSError(ctypes.get_last_error(), 'Source handle open refused: ' + str(item))
            handles.append(handle)
            attributes = (w.DWORD * 2)()
            if not api.GetFileInformationByHandleEx(handle, 9, attributes, ctypes.sizeof(attributes)):
                raise ctypes.WinError(ctypes.get_last_error())
            if attributes[0] & 0x400:
                raise ValueError('Linked source path refused: ' + str(item))
            if bool(attributes[0] & 0x10) != is_directory or api.GetFileType(handle) != 1:
                raise ValueError('Special source path refused: ' + str(item))
            final = ctypes.create_unicode_buffer(32768)
            length = api.GetFinalPathNameByHandleW(handle, final, len(final), 0)
            if not length or length >= len(final):
                raise ValueError('Source handle path could not be verified')
            actual = final.value
            if actual.startswith('\\\\?\\UNC\\'):
                actual = '\\\\' + actual[8:]
            elif actual.startswith('\\\\?\\'):
                actual = actual[4:]
            if os.path.normcase(actual) != os.path.normcase(str(item)):
                raise ValueError('Source path changed while opening: ' + str(item))
        yield api, handles[-1]
    finally:
        for handle in reversed(handles):
            api.CloseHandle(handle)


@contextmanager
def _posix_open(path: Path, directory: bool):
    path = Path(os.path.abspath(path))
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    descriptors = []
    try:
        descriptors.append(os.open(path.anchor, flags | os.O_DIRECTORY))
        for index, part in enumerate(path.parts[1:]):
            is_directory = index < len(path.parts)-2 or directory
            descriptor = os.open(part, flags | (os.O_DIRECTORY if is_directory else 0), dir_fd=descriptors[-1])
            descriptors.append(descriptor)
            mode = os.fstat(descriptor).st_mode
            if not (stat.S_ISDIR(mode) if is_directory else stat.S_ISREG(mode)):
                raise ValueError('Special source path refused: ' + str(path))
        yield descriptors[-1]
    except OSError as error:
        raise ValueError('Source path open refused: ' + str(path)) from error
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def read_file(path: Path, limit: int) -> bytes:
    if os.name == 'nt':
        from ctypes import wintypes as w

        with _windows_open(path, False) as (api, handle):
            api.ReadFile.argtypes = (w.HANDLE, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD), w.LPVOID)
            data = bytearray()
            while len(data) < limit:
                buffer = ctypes.create_string_buffer(min(65536, limit-len(data)))
                count = w.DWORD()
                if not api.ReadFile(handle, buffer, len(buffer), ctypes.byref(count), None):
                    raise ctypes.WinError(ctypes.get_last_error())
                if not count.value:
                    break
                data.extend(buffer.raw[:count.value])
            return bytes(data)
    with _posix_open(path, False) as descriptor:
        chunks = bytearray()
        while len(chunks) < limit:
            block = os.read(descriptor, min(65536, limit-len(chunks)))
            if not block:
                break
            chunks.extend(block)
        return bytes(chunks)


@contextmanager
def directory_entries(path: Path):
    if os.name == 'nt':
        with _windows_open(path, True), os.scandir(path) as listing:
            yield listing
    else:
        with _posix_open(path, True) as descriptor, os.scandir(descriptor) as listing:
            yield listing
