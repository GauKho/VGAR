# Repository Graph Viewer Implementation Plan

> Execute inline with superpowers:executing-plans and test-driven-development; no commits requested.

**Goal:** Visualize new Python ZIP repositories and existing VGAR graph snapshots without changing demo state.

**Architecture:** Python CLI and bounded ZIP ingestion, pinned VGAR builder subprocess, read-only SQLite backup/export, self-contained offline HTML. Thin PowerShell entry points offer file selection and open verified output.

**Tech Stack:** Python 3.11 stdlib; existing VGAR/policy venv; inline SVG/JavaScript; PowerShell 5.1.

**Spec:** design.md (user-approved direction).

## Global constraints

- All product changes under repository-graph-viewer; preserve ShopFlow fallback and demo.
- No model, Docker, package download, global config changes or uploaded source execution.
- New output directory only; explicit ready version for database exports.
- Static Python ZIP support; preserve all existing edge types for database mode.

## Review focus

- Windows path aliases, ZIP traversal, links, duplicate entries and oversized expansion.
- Live WAL consistency and missing/unsupported schema; no raw copying active databases.
- Cross-repository UI labels, empty graph, arbitrary metadata text and script injection.
- Invalid output paths/overwrites and source integrity during runs.
- Unsupported languages, partial parse and distinction between rebuild versus agent-used graph.

## Task 1: safe input and database export

Files: archive_input.py, graph_data.py; tests/test_viewer.py.
- [x] RED: extraction escape/collision/limits, explicit versions, WAL backup, integrity, HTML escaping and no overwrite.
- [x] GREEN: implement extraction planning before writes, consistent read-only backup and exact-version schema export.

## Task 2: ZIP builder, CLI and generic viewer

Files: build_worker.py, repository_graph.py, viewer.html; tests/test_viewer.py.
- [x] RED: two unrelated Python projects generate distinct real graphs; top-level Python is never executed; unsupported ZIP is rejected; generic HTML.
- [x] GREEN: pinned clean builder subprocess, explicit off layers, bounded graph outputs and manifest/checksums.
- [x] Run full standalone Python suite and CLI smoke on ShopFlow and a different fixture repository.

## Task 3: usability, preservation and review

Files: Build-From-Zip.ps1, Export-Database.ps1, Open-Viewer.ps1, README.md, evidence/*.
- [x] Add file picker ZIP launcher and explicit-version database launcher; no hidden model calls.
- [x] Parse PowerShell, run scoped Ruff/whitespace and actual offline browser interactions on unrelated repo plus database export.
- [x] Compare protected inventories, review completed implementation, resolve material findings and record limitations.

## Progress

Implementation complete. 24 Python tests, 7 original viewer regression tests and 16 real browser checks PASS. Preservation 178 files unchanged. See progress.md and evidence/. No commits/pushes.
