# Spike: SCIP per-file update with an interface cutoff (02/12/2026, throwaway)

`spike_scip_partial.py`, results `scip_spike_results.json`. Question: after an edit, can SCIP re-index only the edited
files (`scip-python --target-only <file>`) and splice the documents into the previous index, and when must other
documents be re-indexed so the index equals a full one?

Findings
- 19/19 edits (CineHub: 6 synthetic + 6 real agent fixes + all 6 together; django: 6 synthetic on
  `django/db/models/deletion.py`, `CASCADE` referenced by 143 files): an interface-based rule was sound — when the
  edited files' definitions (symbol + documentation, `local` symbols excluded) did not change, no other document
  changed; when they changed, every changed document referenced a symbol of the edited files.
- Other documents changed only on `rename_F` (CineHub 3, django 143 = the referencing files).
- `--target-only <file>` gave documents equal to the full index for the edited file in 24/24 runs: CineHub
  0.6-1.1 s vs 3.0 s full; django ~16 s vs ~110 s full.
- SCIP is deterministic: two full django indexes, 2 544 documents, identical occurrences and documentation.
- Return-type change with attribute use (mini repo: `make()` returns X -> Y, `b.py` uses `make().val`): `b.py`'s
  occurrences change (`X#val` disappears) and pyright's documentation shows it (`def make(): # -> X` -> `# -> Y`),
  so the rule catches it; a fixpoint is needed for chains (b's own inferred types may change in turn).
- Artifact: django steps report "interface changed" for every Collector method because the spike rewrote the file
  with CRLF (Python text mode on Windows), changing docstrings; the cutoff was conservative there, still sound.

Not covered: edits to `__init__.py` re-exports, stub/config files, star imports, more than one hop of inferred types.

## Follow-up probe (builder check, 02/12): target-only vs full under the server's `local_profile`

`probe_target_only_interfaces.py`, results `probe_small_results.json`, `probe_django40_results.json`.
- ShopFlow 12/12 and CineHub 12/12 files: target-only document (occurrences) and interface equal to the full index's.
- **django 40 files: occurrences equal only 26/40** (14 differ). Example `tests/modeladmin/test_checks.py:248`
  `delete = forms.BooleanField()`: full index -> `ChoiceField#` (wrong), target-only -> `BooleanField#`. Not memory
  (same with `--max-old-space-size=8192`, no cache-discard log); full runs stay deterministic.
- Interface must be read as "symbol infos of symbols defined in X, from any document": target-only puts other
  files' symbol infos in the target document, and the full index sometimes puts X's infos in another document.
- Conclusion: splicing target-only documents cannot guarantee equality with a full build on large repos; approach B
  as specified is unsafe; approach A (full SCIP per update, other caches reused) keeps equality by construction.

## Why target-only and full differ (02/12)

`probe_name_filter.py`, results `probe_name_filter_results.json`. scip-python 0.6.6 gives every `models.XxxField`
access in a run ONE symbol: full index -> `DateTimeField#` for AutoField/CharField/BooleanField/...; target-only ->
the first field seen in that file (e.g. all `AutoField#`). Same for `forms.XxxField` (`ChoiceField#`). Pattern:
attribute access on a package that re-exports via `import *` (`django.db.models` <- `fields`). Both modes are wrong;
the "winner" depends on what the run saw first, hence the mismatch.
- The full django index has **5 155 occurrences right after `.` whose symbol name differs from the source token**
  (wrong SCIP targets today, e.g. `models.CharField(...)` -> `DateTimeField`).
- Dropping those occurrences does NOT make target-only == full (0/15): a correct-by-luck occurrence survives in one
  mode and not the other. No sound per-file splice found.

## JARVIS incremental gate (03/12/2026)

Spec `docs/superpowers/specs/2026-12-03-jarvis-incremental-and-patch-static-design.md` §5.3. Mode `jarvis` = SCIP + LSP
(fallback) + TSG + JARVIS (`VGAR_JARVIS=1`, image `vgar/jarvis-analyzer:v1.0`), run on Windows by the user.
Results: `edit_sequence_jarvis_results.json`.

| Repo | Steps equal to full build | `jarvis_mode` on source edits | JARVIS per edit | Update per edit | Full build | `no_edit` |
|---|---|---|---|---|---|---|
| CineHub (59 .py) | 9/9 (`ALL EQUAL`) | `full` (8/8, status ready) | 2.66–3.00 s | 8.09–8.78 s | 14.24–15.75 s | `reused`, 1.02 s |

Before this change JARVIS forced a full build on every update (~15 s on CineHub). The edit sequence has no test-only
edit, so "test-only edit reuses JARVIS" is covered by unit tests only (`tests/test_incremental_jarvis.py`). ShopFlow
not run yet.

## SCIP/LSP incremental gate on django (03/12/2026)

Rows `django/scip` and `django/lsp-only` in the results files: 18/18 steps equal to a full build. Table and notes in
`docs/status/tv2_scip_incremental_2026-12-02.md` §3 "django".
