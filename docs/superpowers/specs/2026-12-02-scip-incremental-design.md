# Incremental graph updates with SCIP on (whole-repo SCIP, cached layer 1)

Date: 2026-12-02. Status: approved 02/12/2026 (approach A; SCIP default timeout 600 s; LSP limits and time-limit
rule of §5.7). Builds on `2026-12-01-tsg-default-incremental-design.md` (TSG incremental, implemented 02/12,
uncommitted). Evidence: `spikes/scip_incremental/README.md`, `spikes/lsp_determinism/README.md`.

## 1. Intent

While a coding agent edits code, it calls `build_or_update_graph` after each edit. With SCIP on (the server default
when its runtime is installed) every build is a full build today (`LayerConfigs.needs_full_build`): on django one
update costs a full SCIP run plus a full TSG run plus full extraction (~490 s). The user wants updates that do not
rebuild the whole repository graph after each edit, with SCIP (and its LSP fallback and the static resolver) still
on, **on the condition that the updated graph is identical to a full build of the same source**.

## 2. Goals, non-goals, anti-goals

Goals
- G1. With SCIP on (TSG on or off, LSP as SCIP's fallback), `build_or_update_graph` after an edit takes the
  incremental path: syntax extraction, method aliases, TSG and variable accesses come from the existing per-file
  caches; SCIP runs over the whole repository, as in a full build.
- G2. When no Python file, SCIP auxiliary input (config, `.pyi`), environment inventory or SCIP runtime changed since
  the last ready SCIP index, the update reuses that index and runs no SCIP process.
- G3. Every incremental document equals a full `PythonGraphBuilder(scip=..., lsp=..., tsg=...).build` of the same
  source, compared as in §6.1.
- G4. Measured on ShopFlow, CineHub and django: update time per edit kind, SCIP mode per step, equality per step.
- G5. The server's default SCIP timeout fits a django-sized repository: 600 s instead of 120 s (`VGAR_SCIP_TIMEOUT`
  still overrides it).
- G6. The LSP fallback's graph output never depends on machine speed: its three limits become host settings with
  unchanged defaults, and hitting a time limit discards that run's LSP answers (§5.7).

Non-goals
- Re-indexing only edited files with SCIP (approach B, rejected in §4).
- Fixing wrong SCIP targets for `module.Attr` through star re-exports (the `models.XxxField` -> `DateTimeField`
  issue, 5 155 occurrences in the django index): separate later work, decided 02/12.
- LSP-only configurations (`VGAR_SCIP=off`, LSP on), Jarvis, Joern: they stay full builds.
- Skipping the rest of an update when nothing changed (merge, linking, validation still run, ~18 s on django).
- Keeping the SCIP index across server restarts; faster cold builds.
- Raising LSP coverage on large repositories: the 200-request default stays (django: 200 of 103 588 eligible calls;
  querying all would take ~35–50 min at 20–30 ms per request).
- Changing how LSP handles non-time errors (server crash, transport error): partial answers are kept as today.

Anti-goals (failure even if it "works")
- An incremental graph that differs in any way (nodes, edges, properties, graph_version) from the full build.
- A reused SCIP index after something SCIP depends on has changed.
- A SCIP problem on an update breaking the build: it must behave exactly as in a full build (static fallback, then
  LSP when configured as SCIP's fallback).

## 3. Facts the design rests on

From the code
- `PythonGraphBuilder.build` calls `prepare_scip(root, python_files, config, trace)` (`builder.py:197`) before
  extraction; `prepare_scip` (`scip_resolver.py:91`) indexes the whole repository inside `local_profile`, checks the
  source fingerprint before/after, and returns `(index, report)`; `report["semantic_sha256"]` goes into
  `graph_version` (`builder.py:346`). `ScipResolver` reads the index and checks every document against
  `index["source_fingerprint"]`. After `prepare_scip`, `build()` adds keys to `self.resolver_report`
  (`definition_mapping`, `lsp`, call counts, `call_binding_statuses`).
- With SCIP `ready` and LSP `fallback_only`, LSP is skipped (`builder.py:247`); it runs only when SCIP failed.
- `statistics.resolver` already differs between two full builds in run-specific fields (`duration_ms`,
  `log_directory`, `bundle`).
- `IncrementalGraphBuilder` rejects `scip`/`lsp` (`incremental.py:204`). `LiveGraphBuilder` has no "nothing changed"
  shortcut: every call runs a full build or `IncrementalGraphBuilder.update`.
- `layer_configs` sets the SCIP timeout from `VGAR_SCIP_TIMEOUT`, default 120 s (`layer_config.py:212`), and the
  LSP limits as literals: total 30 s, 5 s per request, 200 requests (`layer_config.py:216`), copied from the M1
  W5–W6 `scripts/build_graph.py` CLI defaults of a bounded experiment, not from a server measurement.
- `resolve_lsp_calls` queries eligible calls sorted by `(path, line, column, node_id)` and stops at the request cap
  (status `partial`), when the total budget runs out (status `partial`, reason "LSP total time budget exhausted"),
  or on a request `TimeoutError` (caught as `OSError`: status `partial`, answers so far kept). The kept answers and
  the status enter the LSP `semantic_sha256`, hence `graph_version`.

Measured (02/12)
- Two full SCIP indexes of django are identical (2 544 documents): SCIP output is deterministic for the same source.
- `scip-python` alone: CineHub 3–4.6 s, ShopFlow ~3 s, django 110–154 s.
- `--target-only <file>` documents differ from the full index's on django in 14 of 40 sampled files (ShopFlow 12/12
  and CineHub 12/12 equal): scip-python 0.6.6 resolves `module.Attr` accesses through star re-exports to whichever
  symbol the run saw first, so the answer depends on the run's scope.
- django's SCIP run (110–154 s) is above the 120 s default, so the served graph of django often falls back.
- LSP with SCIP off, server limits, two full builds per repo: identical documents on ShopFlow (163 eligible, all
  queried, 3.1 s), CineHub (861 eligible, cap 200 reached, 2.9 s) and django (103 588 eligible, cap 200 reached,
  6.2 s, 12 resolved). The binding limit is the deterministic request cap; the time limits were never reached.

## 4. Approaches

| | How | django update (est.) | Equal to full |
|---|---|---|---|
| **A (chosen)** | Whole-repo SCIP on every update with changes; reuse the index when nothing SCIP depends on changed; layer-1 caches as today | ~130–175 s with an edit, ~18 s without | yes, by construction (same SCIP input → same index) |
| B | Target-only SCIP for edited files, splice into the previous index, interface cutoff | ~35–45 s | **no**: target-only documents differ from the full index on django (14/40) |
| B + background check | B, then a whole-repo SCIP in the background replaces the graph | ~35 s, corrected ~2 min later | no, during the correction window |

The user picked A on 02/12 after the probes. B's spike and probes stay in `spikes/scip_incremental/` as evidence.

## 5. Design

### 5.1 Builder hook

`PythonGraphBuilder` gets `_prepare_scip(self, root: Path, python_files: list[Path]) -> tuple[dict | None, dict]`;
the base calls `prepare_scip(root, python_files, self.scip_config, self.trace)`, and `build()` calls the hook
instead of `prepare_scip`. Same pattern as `_run_tsg_file` / `_variable_accesses`.

### 5.2 SCIP reuse key

The reuse key of a ready index is the tuple
`(source_fingerprint, auxiliary_inputs, environment_sha256, runtime_inputs)`:
- `source_fingerprint`, `auxiliary_inputs`: already stored in the index by `prepare_scip`; on an update they are
  the `.py` digests the incremental builder already computes and `auxiliary_fingerprint(root)`.
- `environment_sha256`: sha256 of the environment inventory `prepare_scip` writes (or of the configured
  `environment_file`). The inventory building code is extracted from `prepare_scip` into a helper that both use, so
  the digest is computed the same way without running SCIP.
- `runtime_inputs`: `runtime_fingerprint(config.command)`, as in `prepare_scip`.
Config is fixed for the life of an `IncrementalGraphBuilder`, so it is not part of the key.

Never reused (always run `prepare_scip`), *builder-check rulings, author's calls*:
- bundle mode (`config.bundle`) or a configured directory `target_only` (the server sets neither);
- `report["profile"]["mode"]` other than `managed_local` (`existing_json`: the repository ships its own JSON
  pyright config, whose `include`/`extraPaths`/`stubPath` may point at folders the key does not hash; `native`);
- any index document whose path is not in `source_fingerprint` (SCIP indexed a file outside
  `discover_python_files`, e.g. under an ignored folder, which the key cannot watch).

Known limit (author's call, recorded in the report): the environment inventory lists installed packages and their
file lists, not file contents, so editing an installed package's files (or an editable install outside the
repository) during a session is not detected until the next restart or `.py`/config change.

### 5.3 Incremental builder

- `IncrementalGraphBuilder(..., scip=None, lsp=None, tsg=None)` accepts `scip`, and `lsp` only when
  `lsp.fallback_only` (LSP alone still raises `ValueError`). Both go into `_options` for the per-update builder.
- It keeps the last **ready** SCIP result: `(key, index, report)` where `report` is a deep copy taken right after
  `prepare_scip` returned (before `build()` adds keys). `build()` clears it.
- `_CachingGraphBuilder._prepare_scip`:
  - if a cached ready result exists and its key equals the current key → **reused**: return the cached index and a
    deep copy of the cached report with `duration_ms` of this call. No SCIP process, no run folder.
  - otherwise → **full**: call `super()._prepare_scip(...)`; if the report says `ready`, the caller stores
    `(key, index, deep copy of report)`; if not, the cache is cleared, the build continues exactly as a full build
    would (static fallback; LSP runs when configured as fallback), and the next update runs SCIP again.
  The index is treated as read-only by everything after `prepare_scip` (`ScipResolver` only reads it).
- `UpdateSummary` gets `scip_mode: str` (`off` | `reused` | `full` | `failed`) and `scip_seconds: float`. These are
  not written into the graph document.

### 5.4 Live builder

- `LayerConfigs.needs_full_build` becomes true only for Jarvis, Joern, or LSP without SCIP
  (`lsp is not None and not lsp.fallback_only`).
- `LiveGraphBuilder._compute` passes `scip` and `lsp` to `IncrementalGraphBuilder`. Run-folder pruning
  (`prune_layer_runs`) is unchanged; a reused index needs no run folder.
- `changed_files` after a server restart (author's call): today the first full build after a restart compares its
  file hashes with the graph already published (`live_build.py:144`); with SCIP now on the incremental path, a cold
  incremental build does the same comparison when a published graph exists, so
  `test_changed_files_survive_a_server_restart` keeps passing with SCIP (and now also covers TSG-only, closing the
  TSG plan's deferred minor).
- Tests that use SCIP as the "forces a full build" layer switch to a Jarvis stub, except the restart test above,
  which stays on SCIP.

### 5.5 Memory

Between updates the server holds one parsed SCIP index (django: 2 544 documents, ~547 k occurrences). A full build
already holds it at its peak; the gate report records the server's resident memory after a django update with and
without SCIP so the cost is visible. No on-disk form unless that measurement shows a problem.

### 5.6 SCIP default timeout

`layer_configs`: `VGAR_SCIP_TIMEOUT` default 600 s (was 120 s). It stays below the graph build limit
(`VGAR_GRAPH_BUILD_TIMEOUT_SECONDS`, default 900 s), so a slow SCIP run still ends inside one tool call. The README
settings table lists `VGAR_SCIP_TIMEOUT` with its default.

### 5.7 LSP limits and the time-limit rule

- Host settings, read by `layer_configs` (defaults unchanged): `VGAR_LSP_TIMEOUT` (total budget, seconds, default
  30), `VGAR_LSP_REQUEST_TIMEOUT` (seconds per request, default 5), `VGAR_LSP_MAX_REQUESTS` (positive integer,
  default 200). A value that is not a number (or not a positive integer for the cap) raises `ValueError` naming the
  setting, like `VGAR_SCIP_TIMEOUT` today. The README settings table lists all three.
- Time-limit rule in `resolve_lsp_calls`: when the total budget runs out after querying started, or a
  `textDocument/definition` request times out, **all answers of that run are discarded**: status `fallback`,
  active `static`, `reason` and `error_type` say which limit was hit, `resolved_count` 0, and every eligible call
  gets the placeholder `time_budget` (so call sites show `lsp_fallback_reason="time_budget"`). The graph is then the
  static result, a defined state, instead of an answer set that depends on how far the run got.
- Unchanged: the request cap (deterministic; status `partial`, answers kept, placeholder `request_limit`), the
  initialize timeout (no answers exist yet, already a fallback), and non-time errors.
- The LSP `semantic_sha256` keeps its current identity fields; with discarded answers its `results` part is empty.

## 6. Proof of G3

### 6.1 Equality

Canonical JSON of the whole document, ignoring only run-specific fields: `statistics.build_time_ms`,
`statistics.resolver.duration_ms`, `statistics.resolver.log_directory`, `statistics.resolver.bundle`
(and the same keys inside `statistics.resolver.lsp` when LSP ran). Everything else, including `index_sha256`,
`semantic_sha256` and every node/edge `graph_version`, must be equal.

The SCIP-failed case is held to the same equality with the **real** LSP fallback: measured reproducible on all three
repositories (§3), and §5.7 turns the only timing-dependent outcome into the static result. A gate step whose LSP
report shows a time limit is reported as such (expected: none on the measuring machine).

### 6.2 Tests

Fake SCIP (monkeypatched `prepare_scip` returning a small index built from the files, counting calls):
- no edit → `reused`, no `prepare_scip` call, document equal to full;
- body edit, added file, deleted file → `full`, one call, equal;
- `.pyi` or `pyrightconfig.json` changed with no `.py` change → `full`;
- environment digest or runtime fingerprint changed (monkeypatched) → `full`;
- SCIP failing → `failed`, equal to the full build's fallback; next update calls SCIP again;
- the cached report is not changed by a build (keys added by `build()` do not leak into the next update);
- LSP alone → `ValueError`; LSP fallback_only accepted.
Real scip-python (skipped when the runtime is missing): one small repo, edit sequence (body edit, rename used
elsewhere, add file, delete file, no edit), incremental == full (§6.1) at every step.
Real pyright LSP as SCIP's fallback (skipped when either runtime is missing): SCIP made to fail (timeout far below
its run time), same edit sequence, incremental == full at every step, LSP status `ready` or `partial`.
LSP rules (scripted fixture server `tests/fixtures/lsp/server.py`, which tests our control flow, not pyright):
- a request timing out after one answer → status `fallback`, `resolved_count` 0, no `lsp` CALLS edge, every eligible
  call site `lsp_fallback_reason == "time_budget"` (replaces
  `test_partial_timeout_retains_verified_result_and_marks_remaining_site`, which asserts the old behaviour);
- the total budget running out after one answer (a slow-answer mode) → same;
- the request cap → `partial`, answers kept (existing test stays).
Settings: `VGAR_SCIP_TIMEOUT` default 600; the three `VGAR_LSP_*` settings parsed, defaults 30/5/200, bad values
raise `ValueError` naming the setting.
Live build: SCIP on → second build `incremental`; Jarvis on → `cold`.

### 6.3 Real repositories (gate)

A script like `spikes/tsg_incremental/edit_sequence.py` with SCIP on (and TSG on), server settings (SCIP timeout
600 s): the 8-step sequence plus a "no edit" step on ShopFlow, CineHub and django. Every step equal (§6.1); record
SCIP mode, SCIP seconds, update and full times, and resident memory. A second run per repo with SCIP made to fail
and the real LSP fallback on: same steps, every step equal, LSP status and request count recorded. **Gate: 0
mismatches**, and the "no edit" step is `reused` on every repo in the SCIP run. Results go to a `docs/status/`
report as for TSG.

## 7. Expected effect (estimates, not gates)

| TSG + SCIP | full build today | update with an edit | update without an edit |
|---|---|---|---|
| django | ~490 s | ~130–175 s | ~18 s |
| CineHub / ShopFlow | ~12 s / ~6 s | ~4–6 s | < 0.5 s |

## 8. Left to the builder

- Names and placement of the helper extracted from `prepare_scip` for the environment inventory digest.
- How the positive-integer setting is parsed (a small helper next to `_number` is fine).
- How SCIP is made to fail in the LSP tests and gate (a tiny timeout is the realistic choice).
- Whether `scip_mode` also appears in `build_or_update_graph`'s tool result (allowed; not in the graph document).
- How the real-repo script is organised.
