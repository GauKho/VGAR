# Incremental graph updates with SCIP on — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** With SCIP on (TSG on or off, LSP as SCIP's fallback), `build_or_update_graph` after an edit is an
incremental update whose document equals a full build: layer-1 work comes from the per-file caches, SCIP re-indexes
the whole repository only when something it reads changed, and the LSP fallback's output no longer depends on
machine speed.

**Architecture:** Approach A of the spec. `PythonGraphBuilder` gets a `_prepare_scip` hook; the incremental
builder's override returns the last ready index when its reuse key (source fingerprint, auxiliary inputs,
environment digest, runtime inputs) still matches, otherwise runs `prepare_scip` as a full build does.
`LayerConfigs.needs_full_build` stops counting SCIP and LSP-as-fallback. Settings: SCIP timeout default 600 s, LSP
limits as host settings, and an LSP time limit discards that run's answers.

**Tech Stack:** Python 3.11, pytest, scip-python 0.6.6 and pyright langserver via Node (`SCIP_RUNTIME`,
`LSP_RUNTIME`), psutil (memory in the gate script).

**Spec:** `docs/superpowers/specs/2026-12-02-scip-incremental-design.md`

## Global Constraints

- G3 equality (spec §6.1): canonical JSON of the whole document equals the full build's, ignoring only
  `statistics.build_time_ms`, `statistics.resolver.duration_ms`, `statistics.resolver.log_directory`,
  `statistics.resolver.bundle`, and the same keys inside `statistics.resolver.lsp`. `index_sha256`,
  `semantic_sha256` and every `graph_version` must be equal.
- Reuse key = `(source_fingerprint, auxiliary_inputs, environment_sha256, runtime_inputs)`; never reuse with
  `config.bundle`, a configured `config.target_only`, `report["profile"]["mode"] != "managed_local"`, or an index
  document whose path (with `\` turned into `/`) is not in `source_fingerprint`.
- `scip_mode` values: `off` | `reused` | `full` | `failed`. Not written into the graph document.
- SCIP default timeout 600 s (`VGAR_SCIP_TIMEOUT` overrides). LSP settings `VGAR_LSP_TIMEOUT` (30),
  `VGAR_LSP_REQUEST_TIMEOUT` (5), `VGAR_LSP_MAX_REQUESTS` (200, positive integer).
- LSP time-limit rule: a time limit hit after querying started → all answers discarded, status `fallback`, active
  `static`, `error_type` `TimeoutError`, placeholder `time_budget` for every eligible call. Request cap,
  initialize timeout and non-time errors unchanged.
- Out of scope: target-only SCIP, the `models.XxxField` → `DateTimeField` SCIP issue, LSP-only/Jarvis/Joern
  incremental, raising the 200-request default.
- MCP rules (memory `mcp-build-server-rules`): no stdout in server code, module-level `logger`, docstrings with `Args:`.
- The user commits: no task runs `git commit`. Each task ends with a checkpoint listing the files to commit.
- Tests run with `.venv/Scripts/python.exe -m pytest` from `D:\kltn\vgar_mcp_mvp_demo`. Real-runtime tests use
  `needs_resolvers` from `tests/resolver_fixture.py`.

## Review Focus

1. **Backslash document paths**: scip-python 0.6.6 on Windows writes `src\pkg\cfg.py`; the "document outside the
   snapshot" refusal must normalise them, or a real index is never reused → Task 4 test
   `test_backslash_document_paths_still_reuse` (and the real-SCIP test's `reused` step).
2. **SCIP fails, then works after an edit**: the next update must run SCIP, store the ready index, and reuse it on
   the following no-edit update → Task 4 test `test_scip_recovers_after_a_failure`.
3. **A stub or config file deleted** (not only added) with no `.py` change: must not reuse → Task 4 test
   `test_auxiliary_change_runs_scip[delete_stub]`.
4. **Strict LSP still raises on a time limit** after the rule swallows nothing it should not → Task 2 runs
   `test_transport_failure_has_bounded_fallback_and_strict_mode` unchanged.
5. **Same graph after a time limit**: two builds that both hit the limit give the same `graph_version` → Task 2
   tests rebuild and compare.

---

### Task 1: SCIP timeout default and LSP limits as host settings

**Files:**
- Modify: `src/vgar/graph/layer_config.py:114-124` (add `_positive_int`), `:212-217` (`layer_configs`)
- Modify: `README.md:288-297` (settings table: four rows after `VGAR_SCIP_ENTRY`, `VGAR_LSP_ENTRY`)
- Test: `tests/test_layer_config.py`

**Interfaces:**
- Produces: `_positive_int(env: Mapping[str, str], name: str, default: int) -> int`; `layer_configs(env)` reads
  `VGAR_SCIP_TIMEOUT` (default 600), `VGAR_LSP_TIMEOUT`, `VGAR_LSP_REQUEST_TIMEOUT`, `VGAR_LSP_MAX_REQUESTS`.

- [ ] **Step 0: Baseline.** Run `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider > <workspace>/baseline.txt 2>&1`
  and write the failing test names into the ledger. Expected: only the known Docker/harness failures of the TSG run.

- [ ] **Step 1: Write the failing tests** in `tests/test_layer_config.py`:

```python
def _resolver_env(tmp_path, **extra):
    tool = tmp_path / "tool"
    tool.write_text("", encoding="utf-8")
    return {"VGAR_SCIP_ENTRY": str(tool), "VGAR_LSP_ENTRY": str(tool), "VGAR_NODE": str(tool), **extra}


def test_scip_timeout_defaults_to_600_seconds(tmp_path):
    assert layer_configs(_resolver_env(tmp_path)).scip.timeout_seconds == 600
    assert layer_configs(_resolver_env(tmp_path, VGAR_SCIP_TIMEOUT="45")).scip.timeout_seconds == 45


def test_lsp_limits_default_and_settings(tmp_path):
    lsp = layer_configs(_resolver_env(tmp_path)).lsp
    assert (lsp.total_timeout, lsp.request_timeout, lsp.max_requests) == (30, 5, 200)
    lsp = layer_configs(_resolver_env(tmp_path, VGAR_LSP_TIMEOUT="12.5", VGAR_LSP_REQUEST_TIMEOUT="2",
                                      VGAR_LSP_MAX_REQUESTS="50")).lsp
    assert (lsp.total_timeout, lsp.request_timeout, lsp.max_requests) == (12.5, 2, 50)


@pytest.mark.parametrize("name,value", [("VGAR_LSP_TIMEOUT", "abc"), ("VGAR_LSP_REQUEST_TIMEOUT", "x"),
                                        ("VGAR_LSP_MAX_REQUESTS", "2.5"), ("VGAR_LSP_MAX_REQUESTS", "0")])
def test_bad_lsp_setting_is_named(tmp_path, name, value):
    with pytest.raises(ValueError, match=name):
        layer_configs(_resolver_env(tmp_path, **{name: value}))
```

- [ ] **Step 2: Run them.** `.venv/Scripts/python.exe -m pytest tests/test_layer_config.py -q -k "timeout or lsp_limits or bad_lsp"`
  Expected: FAIL (`120 != 600`; limits not read).

- [ ] **Step 3: Implement.** `_positive_int` next to `_number`: empty → default; not an integer literal or `<= 0`
  → `ValueError(f"{name}={raw!r} is not a positive integer")`. In `layer_configs`: SCIP default `600`;
  `lsp_config(..., total_timeout=_number(env, "VGAR_LSP_TIMEOUT", 30), request_timeout=_number(env,
  "VGAR_LSP_REQUEST_TIMEOUT", 5), max_requests=_positive_int(env, "VGAR_LSP_MAX_REQUESTS", 200), ...)`.
  README table: rows for `VGAR_SCIP_TIMEOUT` (graph; seconds for one SCIP index, default 600) and the three LSP
  settings (graph; total budget default 30 s / per request default 5 s / request cap default 200).

- [ ] **Step 4: Run** `.venv/Scripts/python.exe -m pytest tests/test_layer_config.py -q`. Expected: all pass.

- [ ] **Step 5: Checkpoint (user commits):** `src/vgar/graph/layer_config.py`, `tests/test_layer_config.py`, `README.md`.

### Task 2: LSP time-limit rule

**Files:**
- Modify: `src/vgar/graph/lsp_resolver.py` (`resolve_lsp_calls`, ~lines 300-405)
- Test: `tests/test_lsp_enrichment.py` (replace `test_partial_timeout_retains_verified_result_and_marks_remaining_site`)

**Interfaces:**
- Produces: `resolve_lsp_calls` report on a time limit: `status="fallback"`, `active="static"`,
  `error_type="TimeoutError"`, `reason` `"LSP total time budget exhausted"` (the budget was the binding deadline)
  or the request error text starting `"LSP request timed out"`; results all `("time_budget", [])`.

- [ ] **Step 1: Replace the old partial-timeout test** with:

```python
def _two_calls(tmp_path):
    root = fixture(tmp_path)
    (root/'app.py').write_text((root/'app.py').read_text(encoding='utf-8')+'    worker.execute()\n', encoding='utf-8')
    return root


def _assert_discarded(graph, reason_prefix):
    report = graph['statistics']['resolver']['lsp']
    assert report['status'] == 'fallback' and report['active'] == 'static'
    assert report['error_type'] == 'TimeoutError' and report['reason'].startswith(reason_prefix)
    assert report['resolved_count'] == 0 and report['unqueried_call_count'] == report['eligible_call_count']
    assert not any(e['type']=='CALLS' and e['properties']['binding_kind']=='lsp' for e in graph['edges'])
    calls = [n for n in graph['nodes'] if n['type']=='CallSite']
    assert any(n['properties'].get('lsp_fallback_reason')=='time_budget' for n in calls)


def test_request_timeout_discards_all_lsp_answers(tmp_path):
    root = _two_calls(tmp_path)
    graph = build(root, tmp_path, 'partial_timeout', request_timeout=.2)
    _assert_discarded(graph, 'LSP request timed out')
    assert build(root, tmp_path, 'partial_timeout', request_timeout=.2)['graph_version'] == graph['graph_version']


def test_total_budget_running_out_discards_all_lsp_answers(tmp_path):
    root = _two_calls(tmp_path)
    graph = build(root, tmp_path, 'partial_timeout', request_timeout=5, total_timeout=3)
    _assert_discarded(graph, 'LSP total time budget exhausted')
    again = build(root, tmp_path, 'partial_timeout', request_timeout=5, total_timeout=3)
    assert again['graph_version'] == graph['graph_version']
```

- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_lsp_enrichment.py -q -k discards`.
  Expected: FAIL (`'partial' != 'fallback'`).

- [ ] **Step 3: Implement.** Approach: a local `timed_out = False` before the `try`. In the query loop, the
  `remaining <= 0` check raises `TimeoutError("LSP total time budget exhausted")` instead of setting `partial`; the
  definition request is wrapped so a `TimeoutError` is re-raised as `TimeoutError("LSP total time budget
  exhausted")` when its deadline was the budget (`remaining < config.request_timeout`), else re-raised unchanged.
  In the existing `except (OSError, ...)`: `timed_out = isinstance(error, TimeoutError) and report["status"] ==
  "ready"` (querying had started); if `timed_out`, clear `results` before the existing `report.update(...)` and
  `active="static"`; the trace event reports the discarded count. `strict` still re-raises. Placeholder:
  `"time_budget"` when `timed_out`, otherwise the existing mapping.

- [ ] **Step 4: Run** `.venv/Scripts/python.exe -m pytest tests/test_lsp_enrichment.py -q`.
  Expected: all pass, including `test_transport_failure_has_bounded_fallback_and_strict_mode` (all six modes) and
  `test_missing_runtime_static_fallback_and_query_cap` (request cap still `partial`).

- [ ] **Step 5: Checkpoint:** `src/vgar/graph/lsp_resolver.py`, `tests/test_lsp_enrichment.py`.

### Task 3: `_prepare_scip` hook and the environment digest helper

**Files:**
- Modify: `src/vgar/graph/builder.py:197` (call the hook), add `_prepare_scip` next to `_run_tsg_file`
- Modify: `src/vgar/graph/scip_resolver.py:126-133` (inventory code → helpers)
- Test: `tests/test_scip_enrichment.py`

**Interfaces:**
- Produces: `PythonGraphBuilder._prepare_scip(self, root: Path, python_files: list[Path]) -> tuple[dict | None, dict]`
  (base: `prepare_scip(root, python_files, self.scip_config, self.trace)`);
  `scip_environment_inventory() -> bytes` (the JSON bytes `prepare_scip` writes to `environment.json`);
  `scip_environment_sha256(config: ScipConfig) -> str` (sha256 of `config.environment_file` bytes when set, else of
  `scip_environment_inventory()`), both in `scip_resolver.py`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_build_prepares_scip_through_the_hook(tmp_path):
    root = tmp_path/'repo'
    root.mkdir()
    (root/'app.py').write_text('def f():\n    return 1\n', encoding='utf-8')

    class Hooked(PythonGraphBuilder):
        def _prepare_scip(self, root, python_files):
            return None, {"requested": "scip", "active": "static", "status": "fallback", "reason": "hook"}

    graph = Hooked(repo_key='demo/hook', repository_revision='t', scip=ScipConfig(command=('x',))).build(root)
    assert graph['statistics']['resolver']['reason'] == 'hook'


def test_environment_digest_helper(tmp_path):
    assert scip_environment_sha256(ScipConfig()) == hashlib.sha256(scip_environment_inventory()).hexdigest()
    inventory = tmp_path/'env.json'
    inventory.write_text('[]', encoding='utf-8')
    assert scip_environment_sha256(ScipConfig(environment_file=inventory)) == hashlib.sha256(b'[]').hexdigest()


@needs_resolvers
def test_environment_digest_matches_a_real_scip_report(tmp_path):
    root = write_tree(tmp_path/'repo', {k: v.encode() for k, v in CHAIN.items()})
    config = layer_configs({"VGAR_SCIP_ENTRY": str(SCIP_RUNTIME), "VGAR_NODE": shutil.which("node"),
                            "VGAR_GRAPH_DATABASE": str(tmp_path/'g.db')}).scip
    _, report = prepare_scip(root, discover_python_files(root), config, GraphTrace())
    assert report['status'] == 'ready' and report['environment_sha256'] == scip_environment_sha256(config)
```

- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_scip_enrichment.py -q -k "hook or environment_digest"`.
  Expected: FAIL (import error for the helpers; the hook is not called).

- [ ] **Step 3: Implement** the hook and the two helpers; `prepare_scip` writes `scip_environment_inventory()`
  with `write_bytes` and keeps computing `report["environment_sha256"]` from the file it used (unchanged output).

- [ ] **Step 4: Run** `.venv/Scripts/python.exe -m pytest tests/test_scip_enrichment.py tests/test_lsp_enrichment.py -q`.
  Expected: all pass.

- [ ] **Step 5: Checkpoint:** `src/vgar/graph/builder.py`, `src/vgar/graph/scip_resolver.py`, `tests/test_scip_enrichment.py`.

### Task 4: Incremental builder with SCIP (reuse key, modes, LSP fallback)

**Files:**
- Modify: `src/vgar/graph/incremental.py` (docstring, `UpdateSummary`, `_CachingGraphBuilder`, `IncrementalGraphBuilder`)
- Create: `tests/test_incremental_scip.py`

**Interfaces:**
- Consumes: Task 3 `_prepare_scip`, `scip_environment_sha256`; `runtime_fingerprint`, `auxiliary_fingerprint`
  from `scip_profile`.
- Produces: `IncrementalGraphBuilder(repo_key, repository_revision, *, source_roots=("src",), scip=None, lsp=None,
  tsg=None)` (`lsp` accepted only with `scip` and `lsp.fallback_only`, else `ValueError`);
  `IncrementalGraphBuilder._scip: tuple[tuple, dict, dict] | None` = (key, index, report copy) of the last ready
  run; `UpdateSummary.scip_mode: str = "off"`, `UpdateSummary.scip_seconds: float = 0.0`;
  `_reusable(config: ScipConfig, index: dict, report: dict) -> bool` (the four refusals);
  `_CachingGraphBuilder(..., scip_cached=None)` with attributes `scip_mode`, `scip_seconds`, `scip_result`
  (the tuple to keep, or `None`).
  Key tuple: `(tuple(sorted(fingerprint.items())), tuple(sorted(auxiliary.items())), environment_sha256,
  tuple(sorted(runtime_inputs.items())))`; stored from the run's own `index["source_fingerprint"]`,
  `index["auxiliary_inputs"]`, `report["environment_sha256"]`, `report["runtime_inputs"]`; current from
  `self._digests`, `auxiliary_fingerprint(root)`, `scip_environment_sha256(config)`,
  `runtime_fingerprint(config.command)`.
  Test helper (used again by Task 5): `fake_scip(monkeypatch, tmp_path, *, status="ready",
  profile="managed_local", extra_documents=(), backslash=False) -> tuple[ScipConfig, dict]`:
  - config `ScipConfig(command=("fake-scip",), output_directory=tmp_path / "scip-runs")` (never the default
    `artifacts/...` folder: `prune_layer_runs` deletes run folders there);
  - state `{"calls": [], "status": status}`; tests flip `state["status"]` to simulate recovery;
  - patches `vgar.graph.builder.prepare_scip`: appends to `state["calls"]`; on `"ready"` returns index
    `{"root_uri", "tool": "fake-scip", "tool_version": "0", "documents": [one {"path", "encoding": 2,
    "occurrences": []} per source file (path with `\` when `backslash`) + `extra_documents`],
    "source_fingerprint": source_fingerprint(root, files), "auxiliary_inputs": auxiliary_fingerprint(root)}` and
    report `{"requested": "scip", "active": "scip", "status": "ready", "reason": "", "semantic_sha256": sha256 of
    the sorted fingerprint, "index_sha256": same, "environment_sha256": "env-1", "runtime_inputs": {},
    "profile": {"mode": profile}, "tool": "fake-scip", "tool_version": "0", "log_directory": "run",
    "bundle": "run/manifest.json", "duration_ms": 1.0}`; otherwise `(None, {"requested": "scip", "active":
    "static", "status": "fallback", "reason": "fake failure"})`;
  - patches `vgar.graph.incremental.scip_environment_sha256` → `"env-1"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_incremental_scip.py` (import `BASE`, `TSG_CHANGES`,
  `_write` from `test_incremental_tsg`; `_comparable(document) -> str` implements the Global Constraints equality;
  "call" = an entry in `state["calls"]`):

| Test | Setup | Assert |
|---|---|---|
| `test_scip_incremental_equals_full_build[change]` (`TSG_CHANGES` keys `edit_body`, `add_file`, `delete_file`, `rename_global_read_across_files`, `syntax_error`) | build, write change, update | `summary.scip_mode == "full"`, one more call, `_comparable(doc) == _comparable(full)` |
| `test_no_edit_reuses_the_index` | build, update | `"reused"`, no new call, equal to full |
| `test_auxiliary_change_runs_scip[add_config, add_stub, delete_stub]` | `pyrightconfig.json` written / `src/pkg/x.pyi` written / a stub present at build then deleted | `"full"` |
| `test_environment_change_runs_scip` | patch `scip_environment_sha256` → `"env-2"` before update | `"full"` |
| `test_runtime_change_runs_scip` | patch `vgar.graph.incremental.runtime_fingerprint` → `{"node": "other"}` | `"full"` |
| `test_reuse_refused[existing_json, outside_snapshot, bundle]` | `profile="existing_json"` / `extra_documents=("build/gen.py",)` with `build/gen.py` on disk (an ignored folder) / the fake config with `bundle="unused.json"` (`dataclasses.replace`) | no-edit update is `"full"` |
| `test_backslash_document_paths_still_reuse` | `backslash=True` | no-edit update is `"reused"` |
| `test_scip_failure_matches_full_and_retries` | `status="fallback"` | `"failed"`, equal to full; next no-edit update calls again, `"failed"` |
| `test_scip_recovers_after_a_failure` | `status="fallback"` at build; set `state["status"] = "ready"`, then edit | edit → `"full"`, next no-edit → `"reused"`, both equal to full |
| `test_cached_report_is_not_changed_by_a_build` | build | `"definition_mapping" not in builder._scip[2]` and `"scip_call_count" not in builder._scip[2]`; reused update equals full |
| `test_lsp_rules` | — | `IncrementalGraphBuilder(..., lsp=LspConfig())` raises `ValueError`; `scip=cfg, lsp=LspConfig(fallback_only=True)` builds |
| `test_scip_off_mode` | no scip | `summary.scip_mode == "off"` |
| `test_real_scip_incremental_equals_full` (`needs_resolvers`) | `CHAIN`, `layer_configs` with real SCIP+LSP; steps: body edit, rename `check`→`verify` in repo.py and service.py, add file, delete file, no edit | equal at every step; modes `full`×4 then `reused` |
| `test_real_lsp_fallback_incremental_equals_full` (`needs_resolvers`) | same, `VGAR_SCIP_TIMEOUT="0.01"` | equal at every step; `scip_mode == "failed"`; LSP status in `{"ready", "partial"}` |

- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_incremental_scip.py -q`.
  Expected: FAIL (`ValueError: incremental update supports the static resolver only`).

- [ ] **Step 3: Implement.** Remove the SCIP/LSP rejection (keep it for LSP alone); put `scip`/`lsp` into
  `_options`. `_CachingGraphBuilder._prepare_scip`: when `scip_cached` exists, `_reusable(...)` holds and the
  stored key equals the current key → `scip_mode="reused"`, return `(index, copy.deepcopy(report) | {"duration_ms":
  <this call>})`; otherwise call `super()._prepare_scip(...)`, `scip_mode` `"full"` or `"failed"` by
  `report["status"] == "ready"`, and `scip_result = (stored key, index, copy.deepcopy(report))` on success, `None`
  on failure. `update()` passes `self._scip`, then stores `builder.scip_result` and fills the two summary fields;
  `build()` clears `_scip`. Update the module docstring (SCIP index reused or re-run whole; target-only rejected,
  spec 2026-12-02).

- [ ] **Step 4: Run** `.venv/Scripts/python.exe -m pytest tests/test_incremental_scip.py tests/test_incremental_tsg.py tests/test_incremental.py -q`.
  Expected: all pass (real-runtime tests run when the runtimes exist).

- [ ] **Step 5: Checkpoint:** `src/vgar/graph/incremental.py`, `tests/test_incremental_scip.py`.

### Task 5: Live builder takes the incremental path with SCIP

**Files:**
- Modify: `src/vgar/graph/layer_config.py:47-50` (`needs_full_build`)
- Modify: `src/vgar/graph/live_build.py:84-88, 103-108` (docstrings), `:144-145, 163-165` (`_file_hashes`), `:180-197` (`_compute`)
- Modify: `README.md:314` (resolver paragraph)
- Test: `tests/test_live_build_layers.py`, `tests/test_layer_config.py`

**Interfaces:**
- Consumes: Task 4 `IncrementalGraphBuilder(scip=, lsp=)`, `fake_scip` (import from `test_incremental_scip`).
- Produces: `LayerConfigs.needs_full_build` true only for `jarvis`, `joern`, or `lsp` without `fallback_only`;
  `LiveGraphBuilder._changed_since(self, document: dict) -> list[str]` (files whose hash differs from
  `self._file_hashes`; `[]` when it is `None`), used by both the full and the cold incremental path.

- [ ] **Step 1: Write the failing tests.** In `tests/test_layer_config.py`:

```python
def test_needs_full_build_only_for_layers_without_updates():
    fallback = LspConfig(fallback_only=True)
    assert not LayerConfigs(scip=object()).needs_full_build
    assert not LayerConfigs(scip=object(), lsp=fallback, tsg=object()).needs_full_build
    assert LayerConfigs(lsp=LspConfig()).needs_full_build
    assert LayerConfigs(jarvis=object()).needs_full_build and LayerConfigs(joern=object()).needs_full_build
```

  In `tests/test_live_build_layers.py`: new `test_scip_on_updates_incrementally` (fake SCIP; second run
  `mode == "incremental"`, `changed_files == ["pkg/mod.py"]`, `layers["scip"]["status"] == "ready"`);
  `test_changed_files_survive_a_server_restart` parametrised over `scip` (fake SCIP) and `tsg` (`_fake_tsg`): a
  restarted builder's first run reports `["pkg/mod.py"]`. Switch `test_layers_on_uses_full_build`,
  `test_tsg_with_scip_stays_full` (rename `test_tsg_with_jarvis_stays_full`) and
  `test_full_rebuild_with_layers_lists_changed_files` to a Jarvis stub (`SimpleNamespace()`, stripped by
  `_recording_builder(monkeypatch, "jarvis")`).

- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest tests/test_live_build_layers.py tests/test_layer_config.py -q`.
  Expected: FAIL (`'cold' != 'incremental'`; restart with TSG reports `[]`; `needs_full_build` true for SCIP).

- [ ] **Step 3: Implement.** `needs_full_build` per Interfaces. `_work`: load `_file_hashes` from the published
  graph whenever it is `None` and a previous graph exists (any layers); after publishing, always set
  `_file_hashes = _file_hashes(document)`. `_compute`: pass `scip=self.layers.scip, lsp=self.layers.lsp`; the
  cold incremental branch returns `self._changed_since(document)`. Docstrings: full builds only with Jarvis, Joern
  or LSP alone. README line 314: with SCIP on (LSP as its fallback) updates stay incremental; SCIP re-indexes the
  whole repository when a Python file, a stub/config file, the installed packages or its runtime changed, and
  reuses its index otherwise; with LSP alone, Jarvis or Joern every build is full.

- [ ] **Step 4: Run** the whole suite: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider > <workspace>/task5.txt 2>&1`.
  Expected: failures equal the Step 0 baseline exactly.

- [ ] **Step 5: Checkpoint:** `src/vgar/graph/layer_config.py`, `src/vgar/graph/live_build.py`, `README.md`,
  `tests/test_live_build_layers.py`, `tests/test_layer_config.py`.

### Task 6: Real-repository gate and report

**Files:**
- Create: `spikes/scip_incremental/edit_sequence_scip.py`, `spikes/scip_incremental/edit_sequence_scip_results.json`
- Create: `docs/status/tv2_scip_incremental_<YYYY-MM-DD of the run>.md`

**Interfaces:**
- Consumes: `edits(root)` from `spikes/tsg_incremental/edit_sequence.py` (import it, do not copy);
  `IncrementalGraphBuilder(scip=, lsp=, tsg=)`, `UpdateSummary.scip_mode/scip_seconds`.

- [ ] **Step 1: Write the script.** `python edit_sequence_scip.py OUT_JSON {scip|lsp} NAME=ROOT [...]`: copy the
  repo without `.git` to a temp folder; layers from `layer_configs` with the SCIP/LSP runtimes, node,
  `default_tsg_entries`, `VGAR_GRAPH_DATABASE` in the temp folder, and `VGAR_SCIP_TIMEOUT=0.01` in `lsp` mode; cold
  build, then the 8 TSG-script edits plus a `no_edit` step; per step the incremental update vs a fresh
  `PythonGraphBuilder(**layers.builder_kwargs())`, compared as in Global Constraints; record `equal`, `scip_mode`,
  `scip_seconds`, update/full seconds, RSS in MB (`psutil`), and in `lsp` mode the LSP status, request count and
  whether `error_type == "TimeoutError"`. Print `ALL EQUAL` or the failing steps.

- [ ] **Step 2: Run ShopFlow and CineHub** (roots as in `docs/status/tv2_tsg_incremental_2026-12-02.md` §2), both
  modes. Expected: `ALL EQUAL`; `no_edit` is `reused` in `scip` mode.

- [ ] **Step 3: Run django in the background** (`%TEMP%\django-11087`), both modes (several hours). Expected:
  `ALL EQUAL`; `no_edit` `reused`; SCIP `ready` with the 600 s timeout.

- [ ] **Step 4: Write the report:** what changed, the per-step table per repo and mode, memory, LSP time-limit
  hits (expected none), limits (single runs, one machine, the DateTimeField issue still present, installed-package
  file contents not in the reuse key — spec §5.2). Gate: 0 mismatches.

- [ ] **Step 5: Checkpoint:** the script, results JSON and report.
