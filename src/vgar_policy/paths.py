"""Resolve source-checkout and installed-wheel package layouts."""
from pathlib import Path


def package_directory(source_root, name):
    for base in (Path(source_root)/'src', Path(source_root)):
        directory=base/name
        if (directory/'__init__.py').is_file():return directory
    raise ValueError(f'Package {name} is missing from the configured source root')


def default_source_root():
    package=Path(__file__).resolve().parent
    checkout=package.parent.parent
    return checkout if (checkout/'src/vgar').is_dir() else package.parent
