# TSG on by default, kept on through incremental updates (layer 1)

Date: 2026-12-01. Status: draft for approval. Scope: layer 1 only (tree-sitter, tree-sitter-python builder,
tree-sitter-graph). SCIP + incremental is a separate, later design.

## 1. Intent

The graph MCP server is used while a coding agent edits code: after each edit the agent calls
`build_or_update_graph`. The user wants tree-sitter-graph (TSG) **on by default at every stage** (first build and
every update after an edit) to see whether keeping it on affects anything: correctness, speed, stability.

Today any optional layer, TSG included, turns every build into a full build (`live_build.py:182`); on django a
full build with TSG takes about 374 s, so an agent cannot rebuild after each edit. TSG is also off unless the host
sets `VGAR_TSG_EXECUTABLE` and `VGAR_TSG_TREE_SITTER_DIR`.

## 2. Goals, non-goals, anti-goals

Goals
- G1. TSG on by default in the graph MCP server when its runtime is installed; `VGAR_TSG=off` turns it off.
- G2. With TSG on (and no other optional layer), `build_or_update_graph` after an edit is an incremental update:
  TSG runs only for changed or added files.
- G3. Every incremental document equals a full `PythonGraphBuilder(tsg=...).build` of the same source (same nodes,
  edges, properties, graph_version), as the existing incremental contract already requires for the static build.
- G4. Measured effects of keeping TSG on: update time, cold time, equality over an edit sequence, on ShopFlow,
  CineHub and django.

Non-goals
- SCIP or LSP incremental (next design). With SCIP on, builds stay full as today.
- Faster cold builds (e.g. running TSG files in parallel).
- Changing `python.tsg` rules or the builder's facts; BOM / non-UTF-8 handling.
- Incremental parsing with tree-sitter's `Tree.edit`.

Anti-goals (failure even if it "works")
- An incremental graph that differs in any way from the full build of the same source.
- Stale TSG facts after `python.tsg` or the TSG binary changes.
- A TSG problem (missing runtime, CLI error, failed file) breaking or blocking the build.

## 3. Facts the design rests on (measured 01/12 on django, 2 545 files)

| Full build with TSG, 374 s | seconds | per file? |
|---|---|---|
| `_collect_tsg_facts` (one CLI process per file) | 312 | yes |
| `_extract_file` (tree-sitter-python) | 23 | yes (already cached by incremental) |
| `_merge_tsg_facts`, of which `_add_variable_references` 15 s (ast + symtable per file) | 19.5 | the `variable_accesses` part is per file |
| linking, call resolution, validation | ~8 | whole repo |

Static incremental update after one edit today: 10.7 s (whole-repo linking re-runs by design).

## 4. Approaches considered

| | How | Update on django (est.) | Equal to full build | Size |
|---|---|---|---|---|
| **A (chosen)** | Cache TSG facts and `variable_accesses` per file (keyed by content digest); merge and link over the whole repo as today | ~15 s | yes | medium |
| B | Cache TSG facts only | ~30 s | yes | a bit smaller |
| C | Merge TSG facts per file and patch the graph | ~11 s | needs cross-file dependency tracking (REFERENCES, Schema read other files' imports/variables); easy to diverge | large |

A was chosen (my call, user did not object): C saves ~4 s but gives up G3; A costs little more than B and halves
the update time.

## 5. Design

### 5.1 TSG on by default (G1)
- `layer_config.py`: add `TSG_RUNTIME = ROOT / "artifacts/tv2/tsg-runtime"` holding `bin/tree-sitter-graph(.exe)`
  and `tsdir/` (the `TREE_SITTER_DIR` with `config.json` and the v0.23.6 grammar), git-ignored like the SCIP
  runtime. Add `default_tsg_entries(env)` mirroring `default_resolver_entries`: when `VGAR_TSG` is not `off`, the
  host has not set `VGAR_TSG_EXECUTABLE`/`VGAR_TSG_TREE_SITTER_DIR`, and both runtime paths exist, return those two
  settings; else `{}`.
- `graph_server.py:45`: also apply `default_tsg_entries(os.environ)`.
- Missing runtime: TSG stays off (as today). Runtime present but CLI unusable: existing `tsg.status = "fallback"`.
- Setup: a short note (where the runtime goes, `VGAR_TSG=off`) in the existing setup docs. On this machine the
  runtime is a copy of `D:\tools\tsg\bin` and `D:\tools\tsg\tsdir`; WinLibs gcc is needed only the first time the
  grammar is compiled.

### 5.2 Incremental with TSG (G2, G3)
- `IncrementalGraphBuilder(..., tsg=TsgConfig | None)`: accepted and passed to every per-update builder. SCIP/LSP
  stay rejected.
- Two caches kept by `IncrementalGraphBuilder`, pruned with the existing file cache (changed/deleted files drop out):
  - TSG facts: key `(path, sha256 of file, rules_sha256, tsg version)` -> `TsgFileFacts` **or** the `TsgError`
    message, so a failed file stays reported as failed without re-running.
  - Variable accesses: key `(path, sha256 of file)` -> `list[VariableAccess]` (pure function of the bytes).
- `_CachingGraphBuilder` overrides `_collect_tsg_facts`: call `check_available` once, run the CLI only for cache
  misses, fill `tsg_report` exactly as the base method (status, failed_files, file_count, rules_sha256).
- `builder.py`: one indirection so the cache can be used: `_add_variable_references` calls a new method
  `_variable_accesses(root, path)` (base: `variable_accesses((root / path).read_bytes(), path)`). No other builder
  change.
- Cached facts are shared across updates, so `_merge_tsg_facts` must not mutate them; the builder checks this and
  hands the merge a copy if it does (the equality tests in §6 would catch a corrupted cache).
- `UpdateSummary` gains `tsg_runs` (files the CLI ran on in this update) so tests and measurements can prove only
  changed files ran.

### 5.3 Live server (G2)
- `live_build.py`: the full-build path is taken when an optional layer **other than TSG** is on (SCIP, LSP,
  Jarvis, Joern); with only TSG on, the incremental path is used with `tsg` passed to `IncrementalGraphBuilder`.
- First build after server start, new HEAD, or after an error: cold, as today. The `layers` summary in the result
  keeps showing the TSG status.
- With SCIP on (the current default when installed), builds stay full: observing TSG incremental in the server
  needs `VGAR_SCIP=off` and `VGAR_LSP=off` until the SCIP design lands.

## 6. Tests and checks

Unit (fake CLI, monkeypatched `tsg_extractor.run_file` counting calls)
- After editing one file, `run_file` runs once and only for that file; added file runs; deleted file's facts gone.
- Incremental document == full build document after: edit, add, delete, rules hash change (all files re-run),
  a file that fails in TSG (stays in `failed_files` without re-running).
- `variable_accesses` cache: an edit that changes a cross-file REFERENCES (rename a global another file reads) gives
  the same REFERENCES as the full build.
- `default_tsg_entries`: on when runtime present, off with `VGAR_TSG=off`, host settings win, nothing when missing.
- `live_build`: with only TSG configured the second build is `incremental` (the existing
  `test_edit_then_rebuild_is_incremental_and_visible` passes with the TSG env set); with SCIP configured it stays
  `cold`.

Real CLI (`needs_cli`): incremental == full on a small repo with edits.

Real repos (spike script, results in `docs/status/`): ShopFlow, CineHub, django; a fixed edit sequence (edit body,
add function, add file, delete file, rename a global read across files, switch an import to relative, introduce
then fix a syntax error); after each step compare the incremental document with a fresh full build (canonical
JSON, all fields) and record update time and `tsg_runs`; plus cold time. Pass: every step equal; django update
time reported (target about 15 s, not a gate).

## 7. Calls made without the user (check these)
- Approach A over B/C (§4).
- Runtime location `artifacts/tv2/tsg-runtime/` (git-ignored, copied from `D:\tools\tsg`), mirroring the SCIP
  runtime; executable name chosen by OS (`tree-sitter-graph.exe` on Windows).
- Default-on applies to the graph MCP server only, not to evaluation scripts or the CLI builders.
- TSG failures are cached per file content (a failed file is not retried until it changes).

## 8. Left to the builder
- Exact cache data structures and where the variable-access cache is consulted.
- Whether `check_available` is cached for the life of the server (it is cheap; keep it per update unless measured).
- Wording of the setup note.
