# LSP takes SCIP's path — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** LSP, alone or as SCIP's fallback, builds cold then incremental, reuses its answers while its inputs are
unchanged, and a SCIP failure is not retried while SCIP's key is unchanged. Every update equals a full build.

**Architecture:** A `_resolve_lsp` hook in `PythonGraphBuilder`, overridden by `_CachingGraphBuilder` with an LSP reuse
key (spec §4.2). `_CachingGraphBuilder._prepare_scip` also remembers the last SCIP failure by key. `needs_full_build`
shrinks to Jarvis and Joern.

**Tech Stack:** Python 3.11, pytest, pyright langserver and scip-python via Node.

**Spec:** `docs/superpowers/specs/2026-12-02-lsp-incremental-design.md` (builds on `2026-12-02-scip-incremental-design.md`)

## Global Constraints

- Equality: the `_comparable` of `tests/test_incremental_scip.py`, unchanged. Document = full build, run fields ignored.
- The SCIP non-zero-exit reason is `SCIP exited with code N; see stderr.log in log_directory` (spec §4.6).
- LSP key = (source digests, `auxiliary_fingerprint(root)`, eligible digest of sorted `(node_id, path, line,
  column)`, `root.as_uri()`, resolved interpreter, `scip_environment_sha256(ScipConfig())`,
  `runtime_fingerprint(config.command)`, `(request_timeout, initialize_timeout, total_timeout, max_requests,
  max_document_bytes, import_roots)`).
- Keep LSP answers only for report status `ready`, `partial` or `not_needed`, and only when the interpreter equals
  `Path(sys.executable).resolve()`.
- `lsp_mode`: `off | skipped | reused | full | failed`. `scip_mode` gains `failed_reused`. Neither enters the document.
- SCIP failure memory uses the same key and the same refusals as SCIP reuse (spec §4.4).
- `needs_full_build` = Jarvis or Joern.
- MCP rules: no stdout, module logger, docstrings with `Args:`.
- The user commits: no task runs `git commit`.
- Tests run with `.venv/Scripts/python.exe -m pytest ... -q -p no:cacheprovider`.

## Review Focus

1. **SCIP becomes ready after it was remembered as failed** (with no key change, e.g. a transient failure): by
   design, it stays failed until an edit. After an edit it must run and recover → Task 3
   `test_remembered_failure_retries_after_an_edit`.
2. **SCIP ready, then LSP not needed** (`skipped`): the LSP cache must not be cleared, and a later SCIP failure with
   unchanged LSP inputs reuses it → Task 2 `test_lsp_cache_survives_a_skipped_update`.
3. **Eligible calls change without a source change** (SCIP answers more calls): the key's eligible digest forces
   `full` → Task 2 `test_changed_eligible_calls_run_lsp`.
4. **A cached report mutated by the build** (`active`, counts): a reused update must still equal a full build → Task 2
   `test_cached_lsp_report_is_not_changed_by_a_build`.
5. **`VGAR_LSP_PYTHON` set to another interpreter**: never reused → Task 2 `test_other_interpreter_is_never_reused`.

---

### Task 1: `_resolve_lsp` hook

**Files:**
- Modify: `src/vgar/graph/builder.py:258` (call the hook); add the method next to `_prepare_scip`.
- Test: `tests/test_lsp_enrichment.py`

**Interfaces:**
- Produces: `PythonGraphBuilder._resolve_lsp(self, root: Path, eligible: list[_CallRecord]) -> tuple[dict[str,
  tuple[str, list[str]]], dict[str, Any]]`. The base returns `resolve_lsp_calls(root, self.nodes, eligible,
  self.lsp_config, self.trace)`.

- [ ] **Step 0: Baseline.** Full suite into `<workspace>/baseline.txt`. Expected: 5 known failures (4 Jarvis Docker, 1
  official_harness).

- [ ] **Step 1: Failing test** `test_build_resolves_lsp_through_the_hook`:
  - A `PythonGraphBuilder` subclass whose `_resolve_lsp` returns `({c.node_id: ("no_definition", []) for c in
    eligible}, {"requested": "lsp", "active": "static", "status": "ready", "reason": "hook", "semantic_sha256": "h"})`.
  - Build `fixture(tmp_path)` with `lsp=LspConfig(command=("x",))`.
  - Assert `graph['statistics']['resolver']['lsp']['reason'] == 'hook'`.

- [ ] **Step 2: Run** `-k lsp_through_the_hook`. Expected: FAIL (the real resolver runs: `FileNotFoundError` → reason
  differs).

- [ ] **Step 3: Implement** the hook and the call.

- [ ] **Step 4: Run** `tests/test_lsp_enrichment.py tests/test_scip_enrichment.py`. Expected: all pass.

- [ ] **Step 5: Checkpoint:** `src/vgar/graph/builder.py`, `tests/test_lsp_enrichment.py`.

### Task 2: LSP reuse in the incremental builder (alone or as fallback)

**Files:**
- Modify: `src/vgar/graph/incremental.py`. This covers the LSP rule in `__init__`, `UpdateSummary`, the
  `_CachingGraphBuilder` override, `update`/`build`, and the docstring.
- Create: `tests/test_incremental_lsp.py`
- Modify: `tests/test_incremental_scip.py::test_lsp_rules`, `tests/test_incremental.py::test_incremental_rejects_lsp_without_scip`

**Interfaces:**
- Consumes: Task 1 `_resolve_lsp`.
- Produces:
  - `UpdateSummary.lsp_mode: str = "off"` and `lsp_seconds: float = 0.0`.
  - `IncrementalGraphBuilder._lsp: tuple[tuple, dict, dict] | None` holds `(key, results, report)`.
  - `_CachingGraphBuilder(..., lsp_cached=None)` exposes `lsp_mode`, `lsp_seconds` and `lsp_result`.
  - `lsp_mode` is `skipped` when LSP was configured but `_resolve_lsp` was not called. In that case
    `lsp_result = lsp_cached`, so the cache survives.
  - Test helper `fake_lsp(monkeypatch, *, status="ready") -> dict`:
    - it patches `vgar.graph.builder.resolve_lsp_calls`;
    - results are `{c.node_id: ("no_definition", []) for c in calls}`;
    - the report has `requested`, `active="static"`, `status`, `reason=""`, `semantic_sha256` = sha256 of the sorted
      node ids, `eligible_call_count`, `request_count=len(calls)`, `log_directory="run"` and `duration_ms=1.0`;
    - it returns state `{"calls": 0, "status": status}`.

- [ ] **Step 1: Failing tests** in `tests/test_incremental_lsp.py`. Reuse `BASE`, `TSG_CHANGES` and `_write` from
  `test_incremental_tsg`, and `_comparable`, `_full` and `fake_scip` from `test_incremental_scip`. The config is
  `LspConfig(command=("fake-lsp",), output_directory=tmp_path / "lsp-runs")`.

| Test | Setup | Assert |
|---|---|---|
| `test_lsp_alone_incremental_equals_full[change]` (same 5 changes as the SCIP test) | LSP alone, build, change, update | `lsp_mode == "full"`, equal to full |
| `test_lsp_no_edit_is_reused` | build, update | `"reused"`, no new fake call, equal to full |
| `test_lsp_stub_change_runs_lsp` | add `src/pkg/x.pyi` | `"full"` |
| `test_changed_eligible_calls_run_lsp` | patch `PythonGraphBuilder._lsp_eligible_calls` to drop the last call before update | `"full"` |
| `test_other_interpreter_is_never_reused` | `python_executable=` a copy of `sys.executable` in tmp_path | no-edit update `"full"` |
| `test_lsp_fallback_report_is_not_kept` | `status="fallback"` | no-edit update `"failed"`, fake called again |
| `test_cached_lsp_report_is_not_changed_by_a_build` | build | reused update equal to full; `builder._lsp[2]` has no key added by the build (compare with the fake's report) |
| `test_lsp_skipped_when_scip_ready` | fake SCIP ready + LSP `fallback_only=True` | `lsp_mode == "skipped"`, fake not called |
| `test_lsp_cache_survives_a_skipped_update` | fake SCIP fails at build, LSP `fallback_only=True` runs `full`; set `state["status"]="ready"`; edit a file; update | `scip_mode == "full"`, `lsp_mode == "skipped"`, `builder._lsp` is the tuple stored at build (same object) |

  Also change `test_lsp_rules` to assert that `IncrementalGraphBuilder(..., lsp=LspConfig())` builds; drop both
  `pytest.raises`. Change `test_incremental_rejects_lsp_without_scip` into
  `test_incremental_accepts_lsp_without_scip`, which only constructs it.

- [ ] **Step 2: Run** `tests/test_incremental_lsp.py`. Expected: FAIL (`ValueError: ... LSP only as the SCIP fallback`).

- [ ] **Step 3: Implement.**
  - Remove the LSP check in `__init__`.
  - `_CachingGraphBuilder._resolve_lsp(root, eligible)`:
    - compute the key (Global Constraints);
    - if the cached key matches, take `"reused"` and return deep copies;
    - otherwise call super and take `"full"` or `"failed"`.
  - `lsp_result` follows the keep rules (Global Constraints).
  - `lsp_mode` is `"off"` when `lsp_config` is None at construction, else `"skipped"` until the hook runs.
  - `update` passes `lsp_cached=self._lsp`, stores `builder.lsp_result` and fills the summary. `build` clears `_lsp`.

- [ ] **Step 4: Run** `tests/test_incremental_lsp.py tests/test_incremental_scip.py tests/test_incremental.py tests/test_incremental_tsg.py`.
  Expected: all pass.

- [ ] **Step 5: Checkpoint:** `src/vgar/graph/incremental.py`, `tests/test_incremental_lsp.py`,
  `tests/test_incremental_scip.py`, `tests/test_incremental.py`.

### Task 3: Remember a SCIP failure by its key

**Files:**
- Modify: `src/vgar/graph/incremental.py` (`_prepare_scip`, `update`, `build`)
- Modify: `src/vgar/graph/scip_resolver.py:159-174` (spec §4.6: `log_directory` set when the run folder exists; reason
  without the path)
- Test: `tests/test_incremental_scip.py`, `tests/test_scip_enrichment.py`

**Interfaces:**
- Produces:
  - `IncrementalGraphBuilder._scip_failed: tuple[tuple, dict] | None` holds `(key, report)`.
  - `_CachingGraphBuilder(..., scip_failed=None)` exposes `scip_failed_result`.
  - New `scip_mode` value `"failed_reused"`.

- [ ] **Step 1: Failing tests.**
  - In `tests/test_scip_enrichment.py`, add `test_scip_exit_failure_reason_has_no_run_folder`:
    - the entry is a script in tmp_path that exits 1 (`process.exit(1)` in a `.js`, run with real node; skip when
      node is missing);
    - build twice with `PythonGraphBuilder(scip=ScipConfig(command=(node, str(script)), output_directory=tmp_path /
      "runs"))`;
    - assert both `statistics.resolver.reason` are equal, equal `"SCIP exited with code 1; see stderr.log in
      log_directory"`, and contain no `"runs"`.
  - Change `test_scip_failure_matches_full_and_retries`:
    - the build fails, so the call count is 1;
    - a no-edit update is `"failed_reused"`, the call count stays 1, and the result equals a full build;
    - an edit is `"failed"` and the call count is 2.
  - Rename it to `test_scip_failure_is_remembered_until_its_key_changes`.
  - Add `test_remembered_failure_retries_after_an_edit`: fail at build; set `state["status"] = "ready"`; a no-edit
    update is still `"failed_reused"`; an edit is `"full"`; the next no-edit update is `"reused"`. All of them equal
    a full build.
  - Add `test_failure_not_remembered_when_refused`: with `profile="existing_json"` and failing, a no-edit update is
    `"failed"` (called again).
  - Update `test_real_lsp_fallback_incremental_equals_full`:
    - the modes are `["failed"] * 4 + ["failed_reused"]`;
    - the last step's `lsp_mode == "reused"`.

- [ ] **Step 2: Run** `tests/test_incremental_scip.py`. Expected: FAIL (`'failed' != 'failed_reused'`).

- [ ] **Step 3: Implement.**
  - `_reusable` has no index for a failure, so split the refusal checks:
    - `_scip_refused(config, root, report) -> bool` covers bundle, `target_only`, the profile mode and
      `[tool.pyright]`;
    - `_reusable` = not refused + the documents check.
  - `_scip_refused` is true for: `config.bundle`, `config.target_only`, a `report.get("profile")` that is a dict
    with mode in `{"existing_json", "native"}`, or `[tool.pyright]` in the root `pyproject.toml`.
    A failure report without a profile (SCIP died before its profile was made) is therefore remembered.
  - `_reusable` additionally requires `profile.mode == "managed_local"` and every index document in the snapshot.
  - A failure is remembered when it is not refused.
  - A ready run clears the remembered failure.

- [ ] **Step 4: Run** `tests/test_incremental_scip.py tests/test_incremental_lsp.py tests/test_scip_enrichment.py`.
  Expected: all pass.

- [ ] **Step 5: Checkpoint:** `src/vgar/graph/incremental.py`, `src/vgar/graph/scip_resolver.py`,
  `tests/test_incremental_scip.py`, `tests/test_scip_enrichment.py`.

### Task 4: Live builder, `needs_full_build`, README

**Files:**
- Modify: `src/vgar/graph/layer_config.py` (`needs_full_build`), `src/vgar/graph/live_build.py` (docstrings only),
  `README.md` (resolver paragraph)
- Test: `tests/test_layer_config.py::test_needs_full_build_only_for_layers_without_updates`, `tests/test_live_build_layers.py`

- [ ] **Step 1: Failing tests.**
  - In the `needs_full_build` test, LSP alone is now `not needs_full_build`.
  - Add `test_lsp_alone_updates_incrementally` with `fake_lsp` and `LayerConfigs(lsp=LspConfig(command=("fake-lsp",),
    output_directory=tmp_path / "lsp-runs"))`. The second run is `mode == "incremental"` and
    `changed_files == ["pkg/mod.py"]`.

- [ ] **Step 2: Run** both files. Expected: FAIL (`'cold' != 'incremental'`).

- [ ] **Step 3: Implement.**
  - `needs_full_build` returns `self.jarvis is not None or self.joern is not None`.
  - Docstrings: only Jarvis and Joern force full builds.
  - README: replace "With LSP alone, Jarvis or Joern every build is a full build." with "LSP, alone or as SCIP's
    fallback, also updates incrementally and reuses its answers while the sources, stubs, interpreter and limits it
    reads are unchanged; a SCIP failure is not retried until one of SCIP's inputs changes. With Jarvis or Joern
    every build is a full build."

- [ ] **Step 4: Run** the full suite into `<workspace>/task4.txt`. Expected: the failures equal the baseline exactly.

- [ ] **Step 5: Checkpoint:** `src/vgar/graph/layer_config.py`, `src/vgar/graph/live_build.py`, `README.md`,
  `tests/test_layer_config.py`, `tests/test_live_build_layers.py`.

### Task 5: Gate and report

**Files:**
- Modify: `spikes/scip_incremental/edit_sequence_scip.py`. Add mode `lsp-only` (no `VGAR_SCIP_ENTRY`) and the columns
  `lsp_mode` and `lsp_seconds`.
- Modify: `docs/status/tv2_scip_incremental_2026-12-02.md` (new section for LSP)

- [ ] **Step 1:** Write a fresh results file `spikes/scip_incremental/edit_sequence_lsp_results.json` with modes `lsp`
  and `lsp-only` on ShopFlow (`shopflow-clean.zip` inner `shopflow/shopflow`) and CineHub (`%TEMP%\cinehub_base`).
  - Expected: `ALL EQUAL`.
  - Expected: `no_edit` has `lsp_mode == "reused"`, and in mode `lsp` also `scip_mode == "failed_reused"`.

- [ ] **Step 2:** Report section: the table per repo and mode, the no-edit time before and after, and the limits:
  - a transient SCIP failure stays remembered until an edit;
  - LSP coverage is unchanged (200 requests);
  - django is still pending.

- [ ] **Step 3: Checkpoint:** script, results JSON, report.
