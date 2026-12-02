# TSG on by default + incremental updates with TSG: run report (02/12/2026)

Spec `docs/superpowers/specs/2026-12-01-tsg-default-incremental-design.md`, plan
`docs/superpowers/plans/2026-12-02-tsg-default-incremental.md`. Script `spikes/tsg_incremental/edit_sequence.py`,
raw results `spikes/tsg_incremental/edit_sequence_results.json`.

## 1. What changed

- The graph MCP server turns tree-sitter-graph on when `artifacts/tv2/tsg-runtime/bin/tree-sitter-graph.exe` and
  `artifacts/tv2/tsg-runtime/tsdir/` exist (`default_tsg_entries`); `VGAR_TSG=off` keeps it off; host settings win.
- `IncrementalGraphBuilder(tsg=...)` caches TSG facts (or the TSG error) per `(path, file sha256, rules sha256,
  TSG version)` and `variable_accesses` per `(path, file sha256)`; merge, linking and validation still run over
  the whole repository. `UpdateSummary.tsg_runs` lists the files the CLI ran on. A CLI timeout or OS error
  (`TsgTransientError`) is not cached: that file runs again at the next update (final-review fix).
- `LiveGraphBuilder` takes the incremental path when TSG is the only optional layer (`LayerConfigs.needs_full_build`);
  with SCIP, LSP, Jarvis or Joern on, builds stay full.

## 2. Real repositories, fixed edit sequence (G3, G4)

Setup: Windows, Python 3.11.0, tree-sitter-graph 0.12.0 from the runtime folder, static resolver (no SCIP/LSP).
ShopFlow = inner `shopflow/` of `D:\kltn\shopflow-clean.zip`; CineHub = `git archive c5bc4e6`; django =
`%TEMP%\django-11087`. Each repo is copied without `.git`; the edited module is the first non-test package
module (ShopFlow/CineHub `api/handlers.py`, django `django/__main__.py`). After every step the incremental
document is compared with a fresh full build (canonical JSON, all fields except `statistics.build_time_ms`).

**All 24 steps: incremental == full build; the CLI ran only on the edited files.**

| Step | TSG ran on | ShopFlow update / full (s) | CineHub update / full (s) | django update / full (s) |
|---|---|---|---|---|
| cold build (incremental path / full) | all files | 3.58 / 3.25 | 8.11 / 7.64 | 392.7 / 330.2 |
| edit_body (new global in A) | A | 0.23 / 3.28 | 0.37 / 7.50 | 17.4 / 374.9 |
| add_function | A | 0.23 / 3.31 | 0.39 / 7.80 | 24.2 / 358.8 |
| add_file (relative import of A's global) | new | 0.22 / 3.35 | 0.41 / 7.89 | 20.9 / 366.1 |
| rename_global_read_across_files | A, new | 0.38 / 3.45 | 0.51 / 7.76 | 19.4 / 346.9 |
| switch_import (relative → absolute) | new | 0.22 / 3.44 | 0.36 / 7.77 | 17.4 / 363.8 |
| syntax_error | new | 0.22 / 3.42 | 0.38 / 7.77 | 19.8 / 346.8 |
| fix_syntax | new | 0.20 / 3.41 | 0.37 / 7.91 | 18.4 / 346.6 |
| delete_file | — | 0.09 / 3.33 | 0.24 / 7.59 | 18.1 / 357.4 |

django: 2 545 files, ~207.5 k nodes / ~471 k edges, TSG `ready` at every step. One update takes 17-24 s against
~347-375 s for a full build (15-20× faster). The spec's estimate was ~15 s (not a gate): `delete_file`, where TSG
ran on no file, still takes 18 s, so the floor is the whole-repo part (TSG merge, linking, validation), as approach
A intended. The cold build through the incremental path is ~60 s slower than a full build on django (it also
fills the caches); it happens once per server start or HEAD change.

## 3. Unit and integration tests

- `tests/test_incremental_tsg.py` (21 tests): 8 edit kinds incremental == full with a fake CLI that yields
  GlobalVariable facts; only changed/added files run; rules change and new TSG version re-run every file; a failed
  file is not retried until it changes and is retried after; cached facts stay unchanged over three updates;
  `variable_accesses` runs only for changed files; one real-CLI test (3 edits).
- `tests/test_live_build_layers.py`: TSG-only second build is `incremental`; TSG fallback still incremental;
  TSG+SCIP and SCIP stay `cold`.
- `tests/test_layer_config.py`: 5 tests for `default_tsg_entries`.

## 4. Limits

- SCIP and LSP incremental are not done: with them on (the server default when installed) builds stay full, so
  seeing TSG incremental in OpenCode needs `VGAR_SCIP=off` and `VGAR_LSP=off` until that design lands.
- Cold builds are not faster; the TSG CLI still runs one process per file.
- Measurements are single runs per step (no repetitions) on one machine.
- Cache entries for an old rules hash / TSG version stay in memory until their file changes (results stay correct).
