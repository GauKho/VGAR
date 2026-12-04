# Incremental graph updates with SCIP on: run report (02/12/2026)

Spec: `docs/superpowers/specs/2026-12-02-scip-incremental-design.md` (approach A).
Plan: `docs/superpowers/plans/2026-12-02-scip-incremental.md`.
Gate script: `spikes/scip_incremental/edit_sequence_scip.py`. Results: `spikes/scip_incremental/edit_sequence_scip_results.json`.

## 1. What changed

- **SCIP no longer forces full builds.** With SCIP on (TSG on or off, LSP as SCIP's fallback), `build_or_update_graph`
  takes the incremental path.
  - Layer 1 comes from the per-file caches.
  - SCIP runs over the whole repository when a Python file, a stub/config file, the installed-package inventory or
    the SCIP runtime changed. Otherwise it reuses its last ready index (`scip_mode`: `off | reused | full | failed`).
- **The index is never reused when:**
  - SCIP runs in bundle mode or with `target_only`;
  - the profile is not `managed_local`;
  - an index document lies outside the snapshot;
  - the root `pyproject.toml` has `[tool.pyright]` (added after the final review: its venv and extra paths are not
    hashed).
- **Full builds remain only for** Jarvis, Joern, or LSP without SCIP.
- **`changed_files` survives a server restart** on the incremental path too.
- **Settings:**
  - `VGAR_SCIP_TIMEOUT` default 600 s (was 120 s, below django's 110–154 s).
  - New: `VGAR_LSP_TIMEOUT` (30), `VGAR_LSP_REQUEST_TIMEOUT` (5), `VGAR_LSP_MAX_REQUESTS` (200).
- **LSP time limit.** A definition request timing out, or the total budget running out after querying started,
  discards all LSP answers of that run. The result is status `fallback`, active `static`, placeholder `time_budget`.
  The output therefore no longer depends on machine speed. The request cap, the initialize timeout and other errors
  behave as before.

## 2. Tests

- **Full suite:** 3 855 passed, 28 skipped, 1 xfailed, 5 failed. The 5 failures are the same as before the change
  (4 Jarvis tests that need Docker, and `test_official_harness::test_campaign_reads_pinned_upstream_run_evaluation_directory`).
  The baseline was 3 819 passed.
- **New test file:** `tests/test_incremental_scip.py`, 23 tests.
  - A fake SCIP covers each edit, every reuse refusal, a failure and the recovery after it, backslash document paths,
    and that the cached report stays unchanged.
  - Real SCIP (5-step sequence) and the real LSP fallback (SCIP forced to fail): every step equals a full build.

## 3. Real repositories, edit sequence + no-edit step (gate §6.3)

Setup:
- Windows, Python 3.11, TSG on, scip-python 0.6.6 and pyright via Node.
- **ShopFlow** is the inner `shopflow/` of `shopflow-clean.zip` (27 files). **CineHub** is `git archive c5bc4e6`
  (59 files).
- The edit sequence is the 8 steps of `spikes/tsg_incremental/edit_sequence.py` plus `no_edit`.
- After each step the incremental document is compared with a fresh full build, ignoring only the run fields of
  spec §6.1.

**All 36 steps: incremental == full build.**

| Repo / mode | Edit steps: SCIP | update (s) | full build (s) | `no_edit` | RSS (MB) |
|---|---|---|---|---|---|
| ShopFlow / SCIP | `full`, 3.2 s | 3.3–3.6 | 5.4–5.6 | `reused`, 0.75 s | 48–55 |
| CineHub / SCIP | `full`, 4.1–4.3 s | 4.5–4.8 | 10.0–10.3 | `reused`, 1.0 s | 68–78 |
| ShopFlow / SCIP fails → LSP | `failed`; LSP `partial`, 200 requests | 4.2–4.5 | 6.2–6.4 | `failed` (as designed) | 48–54 |
| CineHub / SCIP fails → LSP | `failed`; LSP `partial`, 200 requests | 4.6–4.8 | 10.1–10.3 | `failed` | 66–76 |

- No step hit an LSP time limit.
- ShopFlow with TSG on has more than 200 LSP-eligible calls, so the request cap applies: `partial`.

### django (rerun 03/12, one mode at a time)

The first django run (both modes together) was stopped by the host before its first step finished: the machine was
low on memory (about 3.6 GB free of 15.6 GB afterwards). It was rerun on 03/12, one mode at a time (results written
03:39 for `scip`, 08:33 for `lsp-only`). django at `%TEMP%\django-11087`: 2 545 Python files, TSG on.

**All 18 steps: incremental == full build.**

| Mode | Cold build (s) | Edit steps | resolver per edit (s) | update (s) | full build (s) | `no_edit` | RSS (MB) |
|---|---|---|---|---|---|---|---|
| `scip` | 483 | SCIP `full` (8/8) | SCIP 84.8–114.1 | 108.7–141.1 | 403–647 | SCIP `reused`, 19.9 s | 2 627–3 458 |
| `lsp-only` (in `edit_sequence_lsp_results.json`) | 404 | LSP `full` (8/8) | LSP 6.3–16.8 | 24.5–42.9 | 329–480 | LSP `reused`, 23.4 s | 722–2 956 |

- With SCIP, an edit costs about 3–4× less than a full build, but SCIP still re-indexes the whole repository on every
  source edit (85–114 s of the 109–141 s). Spec §7's estimate (about 130–175 s per edit, about 18 s with no edit) is
  close: measured 109–141 s and 19.9 s.
- LSP alone is about 10–15× faster than a full build per edit. Its `no_edit` (23.4 s) is not much below its edit steps:
  most of that time is outside LSP (0.7 s), in the rest of the update on 2 545 files.
- Full-build times vary between steps (403–647 s for `scip`) on the same machine; single runs.
- Memory grows across the run (SCIP mode up to about 3.5 GB RSS), which is why the two modes had to run separately.

To rerun, one mode at a time:

```
python spikes/scip_incremental/edit_sequence_scip.py spikes/scip_incremental/edit_sequence_scip_results.json scip django=%TEMP%\django-11087
python spikes/scip_incremental/edit_sequence_scip.py spikes/scip_incremental/edit_sequence_lsp_results.json lsp-only django=%TEMP%\django-11087
```

## 4. Known limits

- Single runs on one machine.
- The SCIP `models.XxxField` → `DateTimeField` issue (spikes/scip_incremental/README.md) is still present; this work
  does not change it.
- The reuse key does not cover:
  - the contents of installed-package files (only the inventory of names, versions and file lists);
  - Python files in ignored folders (`build/`, `dist/`, `.venv`, …) that sources import.

  Editing either one without touching a snapshot file can leave a reused index stale.
- After an LSP time limit, `statistics.resolver.lsp.request_count` and `reason` can differ between two runs.
  The nodes, edges and `graph_version` are the same.

## 5. LSP takes SCIP's path (spec `2026-12-02-lsp-incremental-design.md`)

What changed:
- LSP now uses the incremental builder whether it runs alone or as SCIP's fallback. Only Jarvis and Joern still
  force full builds.
- LSP answers are reused while the LSP inputs are unchanged: sources, stubs/config, the calls to ask, the repository
  root, the interpreter and its packages, the pyright runtime and the limits. When any of them changes, LSP queries
  again. Answers are not kept after a time limit or an error, nor when `VGAR_LSP_PYTHON` names another interpreter.
- A SCIP failure is remembered with SCIP's key and is not retried until that key changes (`scip_mode`
  `failed_reused`).
- A SCIP non-zero exit no longer puts the random run folder in `reason`. Before, two full builds differed in that
  field; `graph_version` was not affected.

Gate (`spikes/scip_incremental/edit_sequence_lsp_results.json`): ShopFlow and CineHub, the 8 edits plus `no_edit`.
Mode `lsp` forces SCIP to fail (`VGAR_SCIP_TIMEOUT=0.01`); mode `lsp-only` has no SCIP.

**All 36 steps: incremental == full build.** No LSP time limit was hit. LSP was `partial` throughout, because the
200-request cap applies.

| Repo / mode | Edit steps | update (s) | full build (s) | `no_edit` | `no_edit` (s) |
|---|---|---|---|---|---|
| ShopFlow / lsp | SCIP `failed`, LSP `full` | 5.3–5.7 | 6.8–7.2 | SCIP `failed_reused`, LSP `reused` | 1.43 |
| CineHub / lsp | SCIP `failed`, LSP `full` | 5.7–6.0 | 10.9–11.3 | SCIP `failed_reused`, LSP `reused` | 2.08 |
| ShopFlow / lsp-only | LSP `full` | 3.8–4.0 | 5.9–6.1 | LSP `reused` | 0.78 |
| CineHub / lsp-only | LSP `full` | 4.1–4.5 | 9.9–10.1 | LSP `reused` | 0.96 |

Before this change, the `lsp`-mode `no_edit` update took 4.2 s (ShopFlow) and 4.6 s (CineHub); see §3.

Limits:
- A SCIP failure that was only transient stays remembered until the next edit.
- LSP coverage is unchanged (200 requests).
- The keys compute the package-inventory digest on every update, about 0.35 s each time.
- django was measured in `lsp-only` mode only (9/9 equal, see §3 "django"); the `lsp` mode (SCIP forced to fail)
  was not run on django.
