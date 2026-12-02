# TSG on by default + incremental updates with TSG — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The graph MCP server runs tree-sitter-graph (TSG) by default when its runtime is installed, and with TSG
as the only optional layer `build_or_update_graph` after an edit is an incremental update in which the TSG CLI runs
only for changed or added files, while every incremental document still equals a full build.

**Architecture:** Approach A of the spec: `IncrementalGraphBuilder` keeps two per-file caches keyed by file
content (TSG facts or the TSG error; `variable_accesses`); merge, linking and validation still run over the whole
repository, so equality with the full build needs no dependency tracking. `live_build` takes the incremental path
unless a layer other than TSG (SCIP, LSP, Jarvis, Joern) is on. A runtime folder `artifacts/tv2/tsg-runtime/`
turns TSG on by default, mirroring the SCIP/LSP default (`default_resolver_entries`).

**Tech Stack:** Python 3.11, pytest, tree-sitter-graph 0.12 CLI (`TsgConfig`, `tsg_extractor.run_file`).

**Spec:** `docs/superpowers/specs/2026-12-01-tsg-default-incremental-design.md`

## Global Constraints

- Scope is layer 1 only. SCIP/LSP stay rejected by `IncrementalGraphBuilder`; with SCIP or LSP on, builds stay full.
- G3: every incremental document == `PythonGraphBuilder(tsg=...).build` of the same source: same nodes, edges,
  properties, `graph_version`, statistics (compare with `tests/test_incremental.py::_normalized`, which drops only
  `statistics.build_time_ms`).
- Anti-goals: no difference from the full build; no stale TSG facts after `python.tsg` or the TSG binary changes;
  a TSG problem (missing runtime, CLI error, failed file) never breaks or blocks the build.
- `VGAR_TSG=off` (case and spaces ignored, like `VGAR_SCIP=off`) turns the default off; host `VGAR_TSG_*` settings win.
- Default-on applies to the graph MCP server only (`graph_server.py` `__main__`), not to evaluation scripts or CLI builders.
- TSG failures are cached per file content: a failed file is not retried until its bytes change.
- Runtime location `artifacts/tv2/tsg-runtime/` with `bin/tree-sitter-graph.exe` (Windows; `tree-sitter-graph`
  elsewhere) and `tsdir/` (the `TREE_SITTER_DIR`), git-ignored.
- MCP rules (memory `mcp-build-server-rules`): no stdout writes in server code, module-level `logger`, docstrings with `Args:`.
- The user commits: no task runs `git commit`. Each task ends with a checkpoint listing the files to commit.
- Tests run with `.venv/Scripts/python.exe -m pytest` from `D:\kltn\vgar_mcp_mvp_demo`.

## Review Focus

1. **Cached facts mutated by the merge**: a second and third update must still equal the full build (a merge that
   writes into cached `TsgFileFacts` would corrupt later updates) → Task 3 test
   `test_three_updates_keep_cached_tsg_facts_pristine`.
2. **TSG binary upgraded while the server runs** (same rules, new `--version`): every file must rerun → Task 3 test
   `test_new_tsg_version_reruns_every_file`.
3. **A file that fails in TSG and is then fixed**: the fixed file must run again and leave `failed_files` →
   Task 3 test `test_failed_file_is_retried_after_it_changes`.
4. **Runtime folder present but CLI broken** (e.g. grammar needs a compiler that is not on PATH): the server
   must still build, TSG status `fallback`, and stay on the incremental path → Task 4 test
   `test_tsg_fallback_still_updates_incrementally`.
5. **Half-configured host** (`VGAR_TSG_EXECUTABLE` set, `VGAR_TSG_TREE_SITTER_DIR` not): the default must not fill
   the other half (the existing `layer_configs` check then reports the host error) → Task 1 test
   `test_partial_host_tsg_settings_get_no_default`.

---

## File Structure

| File | Change |
|---|---|
| `src/vgar/graph/layer_config.py` | `TSG_RUNTIME`, `default_tsg_entries`; `LayerConfigs.needs_full_build` |
| `src/vgar/mcp/servers/graph_server.py` | apply `default_tsg_entries` next to `default_resolver_entries` |
| `src/vgar/graph/builder.py` | two seams: `_run_tsg_file`, `_variable_accesses` (no behaviour change) |
| `src/vgar/graph/incremental.py` | `tsg=` option, TSG and variable-access caches, `UpdateSummary.tsg_runs` |
| `src/vgar/graph/live_build.py` | incremental path when only TSG is on |
| `.gitignore`, `README.md` | runtime folder ignored; setup note |
| `tests/test_layer_config.py`, `tests/test_incremental_tsg.py` (new), `tests/test_live_build_layers.py` | tests |
| `spikes/tsg_incremental/edit_sequence.py` (new), `docs/status/tv2_tsg_incremental_2026-12-02.md` (new) | real-repo measurement |

---

### Task 1: TSG on by default in the graph server

**Files:**
- Modify: `src/vgar/graph/layer_config.py` (constants near line 24; new function after `default_resolver_entries`, line ~166)
- Modify: `src/vgar/mcp/servers/graph_server.py:44-46`
- Modify: `.gitignore` (next to `artifacts/m1/w7-w8/`, line 27), `README.md` (TSG section, lines ~124-130)
- Test: `tests/test_layer_config.py`

**Interfaces:**
- Produces: `TSG_RUNTIME: Path` (= `ROOT / "artifacts/tv2/tsg-runtime"`);
  `default_tsg_entries(env: Mapping[str, str], *, runtime: Path = TSG_RUNTIME) -> dict[str, str]` returning either
  `{}` or `{"VGAR_TSG_EXECUTABLE": str(abs exe), "VGAR_TSG_TREE_SITTER_DIR": str(abs tsdir)}`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_layer_config.py`, under a `# --- TSG default (spec 2026-12-01 §5.1)` banner)

```python
@pytest.fixture
def tsg_runtime(tmp_path):
    exe = tmp_path / "rt" / "bin" / ("tree-sitter-graph.exe" if os.name == "nt" else "tree-sitter-graph")
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (tmp_path / "rt" / "tsdir").mkdir()
    return tmp_path / "rt", exe

def test_tsg_default_points_to_installed_runtime(tsg_runtime):
    root, exe = tsg_runtime
    assert default_tsg_entries({}, runtime=root) == {
        "VGAR_TSG_EXECUTABLE": str(exe.resolve()), "VGAR_TSG_TREE_SITTER_DIR": str((root / "tsdir").resolve())}

def test_tsg_off_switch(tsg_runtime):
    assert default_tsg_entries({"VGAR_TSG": " Off "}, runtime=tsg_runtime[0]) == {}

def test_host_tsg_settings_win(tsg_runtime, tmp_path):
    env = {"VGAR_TSG_EXECUTABLE": str(tmp_path / "mine.exe"), "VGAR_TSG_TREE_SITTER_DIR": str(tmp_path)}
    assert default_tsg_entries(env, runtime=tsg_runtime[0]) == {}

def test_partial_host_tsg_settings_get_no_default(tsg_runtime, tmp_path):
    assert default_tsg_entries({"VGAR_TSG_EXECUTABLE": str(tmp_path / "mine.exe")}, runtime=tsg_runtime[0]) == {}

def test_missing_tsg_runtime_sets_nothing(tmp_path):
    (tmp_path / "rt" / "tsdir").mkdir(parents=True)   # tsdir without the executable
    assert default_tsg_entries({}, runtime=tmp_path / "rt") == {}
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_layer_config.py -k tsg -v`
Expected: FAIL / ImportError on `default_tsg_entries`.

- [ ] **Step 3: Implement `TSG_RUNTIME` and `default_tsg_entries` in `layer_config.py`**

Return `{}` when `VGAR_TSG` is `off`, when either `VGAR_TSG_*` setting is non-blank, or when the executable file
or the `tsdir` folder is missing. Executable name by OS (`os.name == "nt"`). Docstring with `Args:` like
`default_resolver_entries`.

- [ ] **Step 4: Apply it in `graph_server.py`**

In the `if __name__ == "__main__":` block, after the `default_resolver_entries` line:
`os.environ.update(default_tsg_entries(os.environ))   # TSG on when installed (spec 2026-12-01 §5.1)`.

- [ ] **Step 5: Ignore the runtime folder and document setup**

`.gitignore`: add `artifacts/tv2/tsg-runtime/`. `README.md` TSG section: two sentences — the server turns TSG on
when `artifacts/tv2/tsg-runtime/bin/tree-sitter-graph(.exe)` and `artifacts/tv2/tsg-runtime/tsdir/` exist (copy
`bin` and `tsdir` from the TSG install, and keep `tsdir/config.json` "parser-directories" pointing at the grammar
folder); `VGAR_TSG=off` turns it off; host `VGAR_TSG_*` settings win.

- [ ] **Step 6: Install the runtime on this machine and check it runs**

```powershell
robocopy D:\tools\tsg\bin artifacts\tv2\tsg-runtime\bin /E
robocopy D:\tools\tsg\tsdir artifacts\tv2\tsg-runtime\tsdir /E
```
(`config.json` keeps `"parser-directories": ["D:/tools/tsg/grammars"]`; robocopy keeps timestamps, so
`lib/python.dll` is not recompiled.) Then:
`$env:VGAR_TSG_EXECUTABLE="$PWD\artifacts\tv2\tsg-runtime\bin\tree-sitter-graph.exe"; $env:VGAR_TSG_TREE_SITTER_DIR="$PWD\artifacts\tv2\tsg-runtime\tsdir"; .venv/Scripts/python.exe -m pytest tests/test_tsg_enrichment.py -v`
Expected: all pass, the `needs_cli` tests run (not skipped).

- [ ] **Step 7: Run the layer-config tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_layer_config.py -v` — Expected: PASS.

- [ ] **Step 8: Checkpoint** — files to commit: `src/vgar/graph/layer_config.py`, `src/vgar/mcp/servers/graph_server.py`,
`.gitignore`, `README.md`, `tests/test_layer_config.py`. Suggested message: `feat(mcp): tree-sitter-graph on by default when its runtime is installed`.

---

### Task 2: `IncrementalGraphBuilder` accepts TSG (no caches yet)

Correct first, fast in Task 3: every update builds with TSG on all files, through two new builder seams.

**Files:**
- Modify: `src/vgar/graph/builder.py` (`_collect_tsg_facts` line 1670, `_add_variable_references` line 1828)
- Modify: `src/vgar/graph/incremental.py` (`IncrementalGraphBuilder.__init__`)
- Test: `tests/test_incremental_tsg.py` (new)

**Interfaces:**
- Produces (builder seams, base behaviour unchanged):
  - `PythonGraphBuilder._run_tsg_file(self, root: Path, relative_path: str) -> TsgFileFacts` — base:
    `return tsg_extractor.run_file(self.tsg_config, root, relative_path)` (raises `TsgError`); `_collect_tsg_facts`
    calls it instead of `run_file`.
  - `PythonGraphBuilder._variable_accesses(self, root: Path, path: str) -> list[VariableAccess]` — base:
    `return variable_accesses((root / path).read_bytes(), path)`; `_add_variable_references` calls it.
  - `IncrementalGraphBuilder(repo_key, repository_revision, *, source_roots=("src",), scip=None, lsp=None, tsg: TsgConfig | None = None)`;
    `tsg` goes into `self._options` so every `_CachingGraphBuilder` gets it.
- Test helpers other tasks reuse (in `tests/test_incremental_tsg.py`): `fake_tsg(monkeypatch, *, version="tree-sitter-graph 0.12.0", rules=None) -> tuple[TsgConfig, list[str]]`
  (the list collects every path the fake CLI ran on), `BASE`, `REPO_KEY`, `REVISION`, `_write`, `_full(root, tsg)`,
  `_normalized` (copy `_write` and `_normalized` from `tests/test_incremental.py`; tests are not a package here).

- [ ] **Step 1: Write the fake CLI and the failing equality tests**

The fake must give facts the real merge uses, so edits change REFERENCES. Module-level `NAME = ...` assignments
become GlobalVariable facts (columns are UTF-8 byte offsets, as `_add_tsg_symbol` expects); a file containing
`# tsg-fail` raises `TsgError`:

```python
def fake_tsg(monkeypatch, *, version="tree-sitter-graph 0.12.0", rules=None):
    runs: list[str] = []
    def run_file(config, root, path):
        runs.append(path)
        source = (root / path).read_text(encoding="utf-8")
        if "# tsg-fail" in source:
            raise TsgError(f"{path}: fake failure")
        facts = TsgFileFacts()
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return facts
        for statement in (s for s in tree.body if isinstance(s, ast.Assign)):
            for target in statement.targets:
                if isinstance(target, ast.Name):
                    facts.nodes[len(facts.nodes)] = {"type": "GlobalVariable", "name": target.id,
                        "line": target.lineno, "col": target.col_offset,
                        "end_line": target.end_lineno, "end_col": target.end_col_offset}
        return facts
    monkeypatch.setattr(tsg_extractor, "check_available", lambda config: (None, version))
    monkeypatch.setattr(tsg_extractor, "run_file", run_file)
    return TsgConfig(executable=Path("tsg"), tree_sitter_dir=Path("."), rules=rules or DEFAULT_RULES), runs
```

`BASE`: `src/pkg/__init__.py` empty; `src/pkg/cfg.py` = `"LIMIT = 1\nNAME = 'x'\n\ndef read():\n    return LIMIT\n"`;
`src/pkg/use.py` = `"from pkg.cfg import LIMIT\n\ndef check(n):\n    return n < LIMIT\n"`; `src/pkg/other.py` = `"def h():\n    return 0\n"`.

`TSG_CHANGES` (parametrized, each: build, apply, update, assert `_normalized(update) == _normalized(_full(root, config))`):
`edit_body` (cfg `read` returns `LIMIT + 1`), `add_global` (cfg gains `EXTRA = 2`), `add_file`
(`src/pkg/new.py` reading `LIMIT` via `from pkg.cfg import LIMIT`), `delete_file` (other.py), `rename_global_read_across_files`
(cfg `LIMIT` → `MAX_ITEMS` and use.py imports/reads `MAX_ITEMS`), `relative_import` (use.py `from .cfg import LIMIT`),
`syntax_error` (cfg = `"LIMIT = (\n"`), `tsg_failure` (other.py gains `# tsg-fail`).

Also: `test_noop_update_equals_full_build` and `test_tsg_fallback_equals_full_build` (patch `check_available` to
return `("tree-sitter-graph executable not found: tsg", None)`; update == full, `statistics.tsg.status == "fallback"`).

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_incremental_tsg.py -v`
Expected: FAIL — `IncrementalGraphBuilder() got an unexpected keyword argument 'tsg'`.

- [ ] **Step 3: Add the two seams in `builder.py` and the `tsg` option in `incremental.py`**

Update the `incremental.py` module docstring: "Static resolver only" → "Static resolver, optionally with
tree-sitter-graph".

- [ ] **Step 4: Run the new and the existing tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_incremental_tsg.py tests/test_incremental.py tests/test_tsg_enrichment.py tests/test_layer1_facts.py tests/test_variable_refs.py -v`
Expected: PASS.

- [ ] **Step 5: Checkpoint** — files: `src/vgar/graph/builder.py`, `src/vgar/graph/incremental.py`,
`tests/test_incremental_tsg.py`. Message: `feat(graph): incremental builder accepts tree-sitter-graph`.

---

### Task 3: Per-file caches for TSG facts and variable accesses

**Files:**
- Modify: `src/vgar/graph/incremental.py` (`UpdateSummary`, `_CachingGraphBuilder`, `IncrementalGraphBuilder.update`)
- Test: `tests/test_incremental_tsg.py`

**Interfaces:**
- Consumes: the Task 2 seams `_run_tsg_file`, `_variable_accesses`; `fake_tsg`.
- Produces: `UpdateSummary.tsg_runs: tuple[str, ...] = ()` — sorted paths the TSG CLI ran on in this update
  (empty when TSG is off or in fallback).

Cache design (spec §5.2):
- TSG cache on `IncrementalGraphBuilder`: `dict[tuple[str, str, str, str], TsgFileFacts | str]`, key
  `(path, file sha256, rules_sha256, tsg version)`, value = facts or the `TsgError` message. `_CachingGraphBuilder`
  overrides `_run_tsg_file`: on a hit return the facts or `raise TsgError(message)`; on a miss call `super()`,
  store the result (or `str(error)` and re-raise), append the path to `self.tsg_runs`. `rules_sha256` is computed
  once per update builder (`self._hash_bytes(self.tsg_config.rules.read_bytes())`, the same value the base writes
  into the report); the version comes from `self.tsg_report["version"]`, which the base sets before the per-file loop.
- Variable-access cache: `dict[tuple[str, str], list[VariableAccess]]`, key `(path, file sha256)`; override
  `_variable_accesses`.
- Both caches are pruned in `update()` with the existing file cache: keep only keys whose `(path, digest)` is live.
  `build()` clears them like the other caches.
- No defensive copy of cached facts: `_merge_tsg_facts` only reads them (checked by the pristine test below).

- [ ] **Step 1: Write the failing tests**

```python
def test_only_changed_and_added_files_run_tsg(tmp_path, monkeypatch):
    config, runs = fake_tsg(monkeypatch)
    _write(tmp_path, BASE); builder = IncrementalGraphBuilder(REPO_KEY, REVISION, tsg=config)
    _, first = builder.update(tmp_path)
    assert first.tsg_runs == tuple(sorted(p for p in BASE if p.endswith(".py")))
    _write(tmp_path, {"src/pkg/cfg.py": BASE["src/pkg/cfg.py"] + "EXTRA = 2\n", "src/pkg/new.py": "X = 1\n"})
    runs.clear(); _, second = builder.update(tmp_path)
    assert second.tsg_runs == ("src/pkg/cfg.py", "src/pkg/new.py") and sorted(runs) == list(second.tsg_runs)

def test_noop_update_runs_tsg_on_nothing(...)                 # second update without edits: tsg_runs == ()
def test_deleted_file_facts_leave_the_graph(...)              # delete cfg.py: no node with path src/pkg/cfg.py; == full
def test_rules_change_reruns_every_file(tmp_path, monkeypatch):  # rules = tmp file; rewrite it; tsg_runs == all files; == full
def test_new_tsg_version_reruns_every_file(...)               # second fake_tsg(version="tree-sitter-graph 0.13.0") on the same builder: all files rerun
def test_failed_file_is_not_retried_until_it_changes(...)     # other.py has "# tsg-fail": update without edits -> "src/pkg/other.py" not in runs,
                                                              #   statistics.tsg.failed_files still lists it; == full
def test_failed_file_is_retried_after_it_changes(...)         # then remove the marker: it runs, failed_files == [], status "ready"; == full
def test_three_updates_keep_cached_tsg_facts_pristine(...)    # deepcopy cache values after update 1; after updates 2 and 3
                                                              #   (unrelated edits) the cached facts for unchanged files are equal; each update == full
def test_variable_accesses_run_only_for_changed_files(tmp_path, monkeypatch):
    # wrap vgar.graph.builder.variable_accesses with a counter; after editing use.py only, it ran once, for use.py
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_incremental_tsg.py -v`
Expected: FAIL — `UpdateSummary` has no `tsg_runs` / every file reruns.

- [ ] **Step 3: Implement the caches, the overrides and `tsg_runs`**

- [ ] **Step 4: Run the tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_incremental_tsg.py tests/test_incremental.py tests/test_bench_incremental.py -v`
Expected: PASS.

- [ ] **Step 5: Checkpoint** — files: `src/vgar/graph/incremental.py`, `tests/test_incremental_tsg.py`.
Message: `feat(graph): cache tree-sitter-graph facts and variable accesses per file in incremental updates`.

---

### Task 4: Live server uses the incremental path when only TSG is on

**Files:**
- Modify: `src/vgar/graph/layer_config.py` (`LayerConfigs`)
- Modify: `src/vgar/graph/live_build.py` (lines 87-88 docstring, 113-115 docstring, 144, 164, 180-195)
- Test: `tests/test_live_build_layers.py`

**Interfaces:**
- Consumes: `IncrementalGraphBuilder(..., tsg=...)` (Task 2/3).
- Produces: `LayerConfigs.needs_full_build -> bool` property: True when any optional layer other than `tsg` is on.
  `live_build` uses `needs_full_build` everywhere it used `any_optional` (lines 144, 164, 182) and creates
  `IncrementalGraphBuilder(repo_key=..., repository_revision=revision, tsg=self.layers.tsg)`.
  `layer_profile` and `gold_impact.py` keep `any_optional` (they describe the layers, not the build path).

- [ ] **Step 1: Update the existing full-build test and write the new ones**

- `test_layers_on_uses_full_build`: build with `LayerConfigs(scip=object())`; the `Recording` subclass strips
  `"scip"` instead of `"tsg"`; assert both runs are `cold` and `seen[0]["scip"]` is the sentinel.
- `test_tsg_only_updates_incrementally(tmp_path, monkeypatch)`: fake TSG (`check_available` → `(None, "tree-sitter-graph 0.12.0")`,
  `run_file` → `TsgFileFacts()`); first `run()` is `cold`, edit `pkg/mod.py`, second is `incremental`,
  `result["layers"]["tsg"]["status"] == "ready"`, `result["changed_files"] == ["pkg/mod.py"]`.
- `test_tsg_fallback_still_updates_incrementally`: `TsgConfig` with a missing executable; second run `incremental`,
  `layers.tsg.status == "failed"` (as `layer_summary` maps `fallback` today) and the build succeeds.
- `test_tsg_with_scip_stays_full`: `LayerConfigs(tsg=fake, scip=object())` with the `Recording` stub stripping
  `scip`: both runs `cold`.

- [ ] **Step 2: Run them to see the new ones fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_build_layers.py -v`
Expected: `test_tsg_only_updates_incrementally` and `test_tsg_fallback_still_updates_incrementally` FAIL (mode `cold`).

- [ ] **Step 3: Implement `needs_full_build` and the `live_build` changes**

Docstrings: "with an optional layer other than tree-sitter-graph on, every build is full".

- [ ] **Step 4: Run the live-build and server tests**

Run: `.venv/Scripts/python.exe -m pytest tests/test_live_build_layers.py tests/test_tv2_live_build.py tests/test_layer_config.py -v`
Expected: PASS. Then the full suite: `.venv/Scripts/python.exe -m pytest -q` — Expected: only the failures already
known before this plan (record the count before Task 1 and compare).

- [ ] **Step 5: Checkpoint** — files: `src/vgar/graph/layer_config.py`, `src/vgar/graph/live_build.py`,
`tests/test_live_build_layers.py`. Message: `feat(mcp): incremental graph updates with tree-sitter-graph on`.

---

### Task 5: Real CLI and real repositories

**Files:**
- Test: `tests/test_incremental_tsg.py` (one `needs_cli` test)
- Create: `spikes/tsg_incremental/edit_sequence.py`
- Create: `docs/status/tv2_tsg_incremental_2026-12-02.md`

**Interfaces:**
- Consumes: `IncrementalGraphBuilder(..., tsg=TsgConfig)`, `UpdateSummary.tsg_runs`, `PythonGraphBuilder`.
- Produces: `edit_sequence.py OUT_JSON NAME=REPO_ROOT [...]`, writing per repo: cold seconds (incremental `build`
  and full build), and per step `{step, equal, update_seconds, full_seconds, tsg_runs}`.

- [ ] **Step 1: Real-CLI equality test**

`test_real_cli_incremental_equals_full` (`@needs_cli`, `TsgConfig.from_env()`): `BASE` → build; apply
`add_global`, `rename_global_read_across_files`, `syntax_error` in turn; after each, update == full and
`tsg_runs` lists exactly the edited files.
Run with the runtime env from Task 1 Step 6: `.venv/Scripts/python.exe -m pytest tests/test_incremental_tsg.py -k real_cli -v` — Expected: PASS (not skipped).

- [ ] **Step 2: Write `edit_sequence.py`**

Copy the repo (without `.git`) to a temp folder; pick target module A = first path, in sorted order, of a
non-test `.py` file whose folder has an `__init__.py` and that is not `__init__.py` itself; let P be A's package.
Steps, each followed by `update` and a fresh `PythonGraphBuilder(tsg=...)` full build compared with
`_normalized`-style canonical JSON (drop `statistics.build_time_ms`):
1. `edit_body`: append `\n_vgar_marker = 1\n` to A.
2. `add_function`: append `\ndef _vgar_added():\n    return _vgar_marker\n` to A.
3. `add_file`: write `P/_vgar_new.py` = `from .<A stem> import _vgar_marker\n\ndef reader():\n    return _vgar_marker\n`.
4. `rename_global_read_across_files`: in A and `_vgar_new.py` rename `_vgar_marker` → `_vgar_renamed`.
5. `switch_import`: in `_vgar_new.py` replace `from .<A stem>` with the absolute module name.
6. `syntax_error`: append `def broken(:\n` to `_vgar_new.py`; 7. `fix_syntax`: remove that line.
8. `delete_file`: delete `_vgar_new.py`.
Use `TsgConfig.from_env()`; stop with a message if it is None.

- [ ] **Step 3: Run it on ShopFlow, CineHub and django**

Roots: ShopFlow = the inner `shopflow/` folder of `D:\kltn\shopflow-clean.zip` extracted to a temp folder;
CineHub = `git -C D:\kltn\cinehub_workspace_main_clean archive c5bc4e6` extracted to a temp folder;
django = `%TEMP%\django-11087`. Pass: every step `equal: true`; `tsg_runs` per step = the edited files only.

- [ ] **Step 4: Write the report**

`docs/status/tv2_tsg_incremental_2026-12-02.md`: table per repo (cold incremental build, cold full build, each
step: equal, update s, full s, tsg_runs), the django update time against the ~15 s estimate (spec §3, not a gate),
environment (machine, TSG 0.12.0), and limits (SCIP/LSP still full; cold build unchanged).

- [ ] **Step 5: Checkpoint** — files: `tests/test_incremental_tsg.py`, `spikes/tsg_incremental/edit_sequence.py`,
`docs/status/tv2_tsg_incremental_2026-12-02.md`. Message: `spike(tsg): incremental vs full on ShopFlow, CineHub, django`.
