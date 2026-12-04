# JARVIS incremental + Ruff/mypy in verify_patch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** With `VGAR_JARVIS=1` the served graph keeps updating incrementally (JARVIS result reused by key), and `verify_patch` reports `lint` (Ruff) and `typecheck` (mypy) checks counting only diagnostics the patch introduced.

**Architecture:** Part 1 mirrors SCIP's incremental cache: `_CachingGraphBuilder._run_jarvis` reuses a `JarvisResult` keyed by the files JARVIS reads; per-file extraction records are taken before `_apply_jarvis`, so JARVIS is re-applied each update. Part 2 adds `repair/patch_static.py`, run by `verify_patch` on the temp copy before and after the patch is written, compared with the existing `static_diagnostics.compare_diagnostics`.

**Tech Stack:** Python 3.11, pytest, Ruff 0.17.0 and mypy 2.4.0 (`.venv`, run as `sys.executable -m`), Docker only for the user-run gate.

**Spec:** `docs/superpowers/specs/2026-12-03-jarvis-incremental-and-patch-static-design.md`

## Global Constraints
- Incremental document must equal a full `PythonGraphBuilder(**layers.builder_kwargs()).build` of the same source (same nodes, edges, `graph_version`).
- JARVIS confidences unchanged: `CALL_CONFIDENCE` 0.75, `CONFLICT_CONFIDENCE` 0.50, `accumulate` formula.
- Remember JARVIS `failed` and `timeout` by key; never remember `unavailable`.
- Joern still forces a full build.
- Ruff config `configs/mcp_server/static/ruff.toml`: `[lint]` `select = ["E9", "F63", "F7", "F82"]`. mypy config: `configs/m2/static/mypy.ini` (existing, unchanged).
- Ruff timeout 30 s, mypy timeout 120 s per run; mypy scope max 50 files.
- Tools always get the config file as an argument; never the target repo's config or plugins. No shell.
- `lint` FAIL → overall `FAIL` + reason `NEW_LINT_ERRORS`. `typecheck` never changes overall status. `NOT_RUN`/`ERROR` of either never changes overall status.
- `details.introduced` capped at 20 entries.
- No new ranking weights; `score_patch` unchanged.
- MCP rules: no stdout, module logger, docstrings with Args.
- Never commit (user commits); never add `spikes/tree_sitter_shopflow/compare_B_django.json`.

## Review Focus
- A patch whose only change is a test file: Ruff/mypy scope is that test file; JARVIS update is `reused` (test files are not JARVIS input). Test in Task 1 (`test_test_only_edit_reuses_jarvis`) and Task 3 (scope is whatever `.py` the patch changed).
- A patch that adds a new `.py` file: before-run sees an empty file at that path, so every diagnostic in it is introduced. Test in Task 3 (`test_new_file_errors_are_introduced`).
- Target repo with its own `pyproject.toml` `[tool.ruff] select = ["ALL"]` / `[tool.mypy] plugins = ...`: no effect. Test in Task 3 (`test_target_config_is_ignored`).
- JARVIS `ready` result mutated by `_apply_jarvis` or the caller: reused result must be a copy so a second update is identical. Test in Task 1 (`test_incremental_equals_full_each_step`, which runs ≥ 2 updates on the same key).
- `src/` layout repo: mypy finds the package through `MYPYPATH`, so a broken cross-file import is reported. Test in Task 3 (`test_mypy_reports_broken_import_in_unchanged_file` uses `src/pkg/...`).

---

### Task 1: JARVIS result cache in the incremental builder

**Files:**
- Modify: `src/vgar/graph/layer_config.py:49-55` (`needs_full_build`)
- Modify: `src/vgar/graph/incremental.py` (`UpdateSummary`, `_CachingGraphBuilder`, `IncrementalGraphBuilder.__init__/build/update`)
- Modify: `tests/test_layer_config.py:254`
- Create: `tests/test_incremental_jarvis.py`

**Interfaces:**
- Produces: `IncrementalGraphBuilder(repo_key, repository_revision, *, source_roots=("src",), scip=None, lsp=None, tsg=None, jarvis: JarvisConfig | None = None)`; `UpdateSummary.jarvis_mode: str = "off"` (`off | reused | full | failed | failed_reused`), `UpdateSummary.jarvis_seconds: float = 0.0`.

- [ ] **Step 1: Write the failing tests** in `tests/test_incremental_jarvis.py`. Fixture repo in `tmp_path`: `lib/a.py` (`def f(): return 1`), `lib/b.py` (`from lib.a import f\ndef g(): return f()`), `tests/test_a.py` (`from lib.a import f\ndef test_f(): assert f() == 1`). Fake runner via `monkeypatch.setattr(jarvis_runner, "run_jarvis", fake)` where `fake` records each call and returns `JarvisResult("ready", graph={"lib.b.g": ["lib.a.f"]})` (or the status a test sets). Build with `IncrementalGraphBuilder("r", "v1", source_roots=(".",), jarvis=JarvisConfig())`.

```python
def test_no_edit_reuses_jarvis(...):        # build, update → calls == 1, summary.jarvis_mode == "reused"
def test_source_edit_reruns_jarvis(...):    # edit lib/a.py → calls == 2, jarvis_mode == "full"
def test_test_only_edit_reuses_jarvis(...): # edit tests/test_a.py → calls == 1, jarvis_mode == "reused"
def test_timeout_is_remembered_by_key(...): # fake returns status="timeout"; build, update → calls == 1, jarvis_mode == "failed_reused"
def test_unavailable_is_not_remembered(...):# status="unavailable"; build, update → calls == 2, jarvis_mode == "failed"
def test_incremental_equals_full_each_step(...):
    # build; then [no edit, edit lib/a.py, no edit, add lib/c.py]; after each update:
    # comparable(document) == comparable(PythonGraphBuilder("r", "v1", source_roots=(".",), jarvis=JarvisConfig()).build(root))
    # (comparable = json.dumps(document, sort_keys=True) without per-run timing keys, as in tests/test_incremental_scip.py)
```
In `tests/test_layer_config.py:254` replace the assertion with:
```python
    assert not LayerConfigs(jarvis=object()).needs_full_build and LayerConfigs(joern=object()).needs_full_build
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_incremental_jarvis.py tests/test_layer_config.py -q`
Expected: FAIL (`IncrementalGraphBuilder` has no `jarvis` parameter; `needs_full_build` True for JARVIS).

- [ ] **Step 3: Implement.**
  - `needs_full_build` returns `self.joern is not None`; update its docstring (JARVIS: spec 2026-12-03).
  - `IncrementalGraphBuilder.__init__` adds `jarvis` to `self._options` (key `"jarvis"`), and `self._jarvis: tuple[tuple, JarvisResult] | None` (last `ready`) and `self._jarvis_failed: tuple[tuple, JarvisResult] | None`; `build()` resets both; `update()` passes `jarvis_cached=self._jarvis, jarvis_failed=self._jarvis_failed` to `_CachingGraphBuilder` and stores back `builder.jarvis_result` / `builder.jarvis_failed_result`, and copies `jarvis_mode`, `jarvis_seconds` into `UpdateSummary` exactly where `scip_mode`/`scip_seconds` are copied.
  - `_CachingGraphBuilder._run_jarvis(self, root, python_files) -> JarvisResult` overrides the builder method. Key: `(tuple(sorted((rel, self._digests[rel]) for rel in jarvis_inputs)), self.source_roots, self.jarvis_config.image, jarvis_runner.JARVIS_COMMIT)` where `jarvis_inputs` are the relative paths of `python_files` that are not test paths (same filter as `PythonGraphBuilder._run_jarvis`). Reuse → set `self.jarvis_report` exactly as the base method does for that result (factor the report construction in `builder.py` into `_jarvis_report_for(result)` so both paths share it) and return `copy.deepcopy(result)`. Mode/seconds as in spec §5.2.

- [ ] **Step 4: Run** the Step 2 command, then `.venv/Scripts/python -m pytest tests/test_incremental*.py tests/test_jarvis_builder.py tests/test_layer_config.py -q`
Expected: PASS.

- [ ] **Step 5: No commit** (user commits). Ledger line only.

### Task 2: Live build uses incremental with JARVIS; gate script arm

**Files:**
- Modify: `src/vgar/graph/live_build.py:188` (`IncrementalGraphBuilder(...)` call)
- Modify: `spikes/scip_incremental/edit_sequence_scip.py` (mode `jarvis`)
- Test: `tests/test_live_build_layers.py`

**Interfaces:**
- Consumes: Task 1 `IncrementalGraphBuilder(..., jarvis=...)`, `UpdateSummary.jarvis_mode/jarvis_seconds`.

- [ ] **Step 1: Write the failing test** `test_jarvis_layer_updates_incrementally` in `tests/test_live_build_layers.py`, following that file's existing pattern for layer configs: `LayerConfigs(jarvis=JarvisConfig())` with `run_jarvis` faked as in Task 1; first `_compute(None, ...)` returns a non-`None` `IncrementalGraphBuilder`; after editing one non-test file, `_compute(that_builder, ...)` returns the same builder, and the fake ran exactly 2 times in total (cold build + edited update).

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_live_build_layers.py -q` → FAIL.

- [ ] **Step 3: Implement.** Pass `jarvis=self.layers.jarvis` to `IncrementalGraphBuilder` in `_compute`. In the gate script add `"jarvis"` to `mode` choices: env as mode `scip` plus `VGAR_JARVIS="1"`; pass `jarvis=layers.jarvis` to `IncrementalGraphBuilder`; add `"jarvis_mode": summary.jarvis_mode, "jarvis_seconds": round(summary.jarvis_seconds, 2)` to each row.

- [ ] **Step 4: Run** Step 2 command and `.venv/Scripts/python -m pytest tests/test_tv2_live_build.py -q` → PASS. Script check: `.venv/Scripts/python spikes/scip_incremental/edit_sequence_scip.py --help` lists `jarvis`.

- [ ] **Step 5: No commit.** The user runs the real gate (Docker + image `vgar/jarvis-analyzer:v1.0`):
`python spikes/scip_incremental/edit_sequence_scip.py spikes/scip_incremental/edit_sequence_jarvis_results.json jarvis <shopflow> <cinehub>` — every row `equal: true`; report `jarvis_seconds`.

### Task 3: `repair/patch_static.py`

**Files:**
- Create: `configs/mcp_server/static/ruff.toml`
- Create: `src/vgar/repair/patch_static.py`
- Create: `tests/test_patch_static.py`

**Interfaces:**
- Consumes: `vgar.repair.static_diagnostics.{parse_tool_report, build_line_map, compare_diagnostics, scope_digest, DiagnosticReport}`.
- Produces:
  - `RUFF_CONFIG: Path`, `MYPY_CONFIG: Path`, `RUFF_TIMEOUT = 30`, `MYPY_TIMEOUT = 120`, `MYPY_SCOPE_LIMIT = 50`, `INTRODUCED_LIMIT = 20`
  - `run_tool(tool: Literal["ruff", "mypy"], root: Path, scope: list[str], *, mypy_path: list[str] = ()) -> DiagnosticReport` — returns `execution_status="UNAVAILABLE"` with `reason` `TOOL_UNAVAILABLE` (version probe fails) or `TOOL_TIMEOUT`; never raises for tool problems.
  - `check(before: DiagnosticReport, after: DiagnosticReport, before_sources: dict[str, str], after_sources: dict[str, str], *, scope_truncated: bool | None = None) -> dict` — returns `{"status": "PASS"|"FAIL"|"NOT_RUN"|"ERROR", "details": {...}}` per spec §6.2 (`UNAVAILABLE` delta → `NOT_RUN`).
  - `mypy_scope(document: dict, changed_paths: list[str]) -> tuple[list[str], bool]` — changed `.py` paths plus `path` of `Import` nodes with an `IMPORTS` edge to the `Module` node of a changed file; sorted, deduplicated, first 50; bool = truncated.

- [ ] **Step 1: Write the failing tests** (each builds a tiny repo in `tmp_path`, runs `run_tool` on the before tree, writes the after content, runs again, then `check`):

```python
def test_new_undefined_name_fails_lint():          # after adds `return missing_name` → check(...)["status"] == "FAIL"; introduced[0]["code"] == "F821"
def test_existing_error_is_not_introduced():       # F821 present before and after (line shifted by an inserted line) → "PASS"
def test_new_file_errors_are_introduced():         # before: empty file at new path; after: `x = y` → "FAIL"
def test_mypy_reports_broken_import_in_unchanged_file():
    # src/pkg/__init__.py, src/pkg/a.py (def f(): ...), src/pkg/b.py (from pkg.a import f); patch renames f → h in a.py;
    # scope = ["src/pkg/a.py", "src/pkg/b.py"], mypy_path=["src"] → typecheck "FAIL", an introduced entry with path "src/pkg/b.py"
def test_missing_tool_is_not_run(monkeypatch):     # make the version probe fail (patch the module's subprocess call to raise FileNotFoundError) → "NOT_RUN", reason "TOOL_UNAVAILABLE"
def test_timeout_is_not_run(monkeypatch):          # patch timeout constant to 0.001 or subprocess to raise TimeoutExpired → "NOT_RUN", reason "TOOL_TIMEOUT"
def test_target_config_is_ignored():               # repo pyproject.toml has [tool.ruff] lint.select=["ALL"]; clean code → "PASS" and no introduced
def test_introduced_is_capped():                   # 25 new F821 → len(details["introduced"]) == 20 and details["introduced_count"] == 25
def test_mypy_scope_adds_importers():               # graph from PythonGraphBuilder on the src/pkg repo: mypy_scope(doc, ["src/pkg/a.py"]) == (["src/pkg/a.py", "src/pkg/b.py"], False)
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_patch_static.py -q` → FAIL (module missing).

- [ ] **Step 3: Implement** per spec §6.2. Commands (cwd = `root`, `subprocess.run` with list argv, `capture_output`, `timeout`):
  - ruff: `[sys.executable, "-m", "ruff", "check", "--config", RUFF_CONFIG, "--no-cache", "--no-fix", "--output-format", "json", *scope]`
  - mypy: `[sys.executable, "-m", "mypy", "--config-file", MYPY_CONFIG, "--no-incremental", "--cache-dir", <tempdir>, "--output", "json", "--no-error-summary", *scope]`, env = `os.environ` + `MYPYPATH=os.pathsep.join(mypy_path)`
  - version probe `[sys.executable, "-m", tool, "--version"]`, parse like `static_checks.py:101-104`.
  - Build the `command` dict `parse_tool_report` expects (`stdout`, `stderr`, `complete`, `timed_out`, `exit_code`, `diagnostic_context` with `scope`, `scope_hash`, `config_hash` = sha256 hex of the config file, `interpreter_ref = f"{sys.executable}|{sys.version}"`); read `static_checks._invoke_static` for the exact keys.
  - `logger = logging.getLogger(__name__)`; no prints.

- [ ] **Step 4: Run** Step 2 command → PASS.

- [ ] **Step 5: No commit.**

### Task 4: Wire into `verify_patch` and `evidence_fields`

**Files:**
- Modify: `src/vgar/repair/patch_evidence.py` (`verify_patch` ~150-232, `_NOT_MEASURED` :337, `evidence_fields` :354)
- Modify: `src/vgar/mcp/servers/graph_server.py` (docstring/description of `verify_patch_graph_constraints`: list `lint`, `typecheck`)
- Modify: `docs/context_payload_contract.md` (or the doc that lists `verify_patch` checks; grep `source_imports` in `docs/`)
- Test: `tests/test_tv2_patch_evidence.py`

**Interfaces:**
- Consumes: Task 3 `run_tool`, `check`, `mypy_scope`.

- [ ] **Step 1: Write the failing tests** in `tests/test_tv2_patch_evidence.py` (use `_service(tmp_path)` and the file's `REF` patch; build extra diffs inline against `LOGIN_REPO`):

```python
def test_verify_reports_lint_and_typecheck(tmp_path):
    result = verify_patch(service, REF, graph_version=version)
    assert {"lint", "typecheck"} <= set(result["checks"]) and result["checks"]["lint"]["status"] == "PASS"
def test_new_lint_error_fails_verify(tmp_path):     # diff adds `return undefined_thing` in a changed function → status "FAIL", "NEW_LINT_ERRORS" in reasons
def test_typecheck_fail_does_not_change_status(tmp_path, monkeypatch):
    # monkeypatch patch_static.check to return FAIL for typecheck only → result["status"] == "PASS", checks.typecheck.status == "FAIL"
def test_evidence_fields_read_static_checks():
    fields = evidence_fields({"status": "PASS", "checks": {"lint": {"status": "PASS"}, "typecheck": {"status": "FAIL"}}}, {"status": "PASS"})
    assert fields["lint_passed"] == "PASS" and fields["static_typecheck_passed"] == "FAIL" and fields["semantic_invariant_preserved"] == "NOT_RUN"
```
Update `test_reference_patch_passes_graph_checks` only if its key-set assertion needs `lint`/`typecheck` (it uses `<=`, so no change expected).

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_tv2_patch_evidence.py -q` → the four new tests FAIL.

- [ ] **Step 3: Implement.** In `verify_patch`: compute `changed_py = sorted(p for p in changed if p.endswith(".py"))` minus paths the patch deletes (check how `_bind` represents a deletion and exclude those; spec §6.2), `scope, truncated = mypy_scope(document, changed_py)`; mypy path = `[r for r in source_roots if (copy / r).is_dir()]`. Before the loop that writes `changed` into `copy`: write empty files for new paths, run `run_tool("ruff", copy, changed_py)` and `run_tool("mypy", copy, scope, mypy_path=...)`, delete the empty files. After writing: run both again. Then `checks["lint"] = check(...)`, `checks["typecheck"] = check(..., scope_truncated=truncated)`; sources as `str` decoded UTF-8 (`errors="replace"`) for `build_line_map`; new files' before text `""`. No `.py` changed → both checks `{"status": "NOT_RUN", "details": {"reason": "NO_PYTHON_CHANGES"}}` without running tools. Add `lint` `FAIL` to `states` and `NEW_LINT_ERRORS` to `reasons`. `evidence_fields`: `"lint_passed": _check(verify, "lint")`, `"static_typecheck_passed": _check(verify, "typecheck")`; `_NOT_MEASURED = ("semantic_invariant_preserved",)`.

- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest tests/test_tv2_patch_evidence.py tests/test_patch_static.py -q` → PASS. Then full suite `.venv/Scripts/python -m pytest -q -p no:cacheprovider > <workspace>/suite.txt 2>&1`; expected failures only the known pre-existing ones: `test_jarvis_runner` ×4 (missing Docker image), `test_official_harness::test_campaign_reads_pinned_upstream_run_evaluation_directory`.

- [ ] **Step 5: No commit.** Report file list to the user.
