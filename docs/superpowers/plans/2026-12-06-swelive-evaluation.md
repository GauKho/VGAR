# SWE-bench-Live evaluation (stage 1: 185 tasks, stage 2: rest of 500) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure the served graph/retrieval/impact pipeline, unchanged, on SWE-bench-Live `verified`: R1 metrics at budgets 4000 and 12000, trace link P/R, I1 (graph vs diff-only), build time / peak RAM / retrieval latency and robustness, reported by stratum (multi-file / single-file, repo seen in dev / new).

**Architecture:** A new module `vgar.evaluation.swelive` fetches the pinned dataset and writes stage manifests labelled `dataset_id = SWE-bench-Live/SWE-bench-Live`, `split = "live"`; it has its own guard, so `require_split` (the Verified held-out guard) is not touched. A new runner `ablation_matrix/run_swelive_eval.py` runs each task in a child process (clean peak RSS from `os.wait4`, hard timeout), builds the graph once and scores R1 (`task_trace` arm), trace links and I1 on that one graph. `ablation_matrix/summarize_swelive.py` turns the task files into the report tables.

**Tech Stack:** Python 3.11 stdlib + pyarrow (already used by `dataset.py`), pytest. Runs in WSL (Linux: `os.wait4`). TSG CLI, scip-python, pyright as pinned for the server.

**Spec:** `docs/superpowers/specs/2026-12-06-swelive-500-evaluation-design.md`

## Global Constraints

- Served config only: graph TSG + SCIP with LSP fallback, `import_roots=("src","lib")`; JARVIS and Joern off. Retrieval arm `task_trace` (= `RetrievalConfig()`), nothing else. Impact: current default code (direction B), no impact flags.
- Resolver limits = server defaults (`layer_config.py`): SCIP timeout 600 s, LSP total 30 s, request 5 s, max 200 requests.
- Budgets: 4000 (main) and 12000 (side), token counter `bytes_div4_counter` / `FALLBACK_COUNTER_LABEL`, snippet max 80 lines, as R1.
- Query = `problem_statement` only (`problem_statement_only_no_hints_or_gold`); the parquet also has `hints_text` / `all_hints_text`, never read them. Rankings are computed before the gold patch is parsed.
- No text baselines (BM25, grep, neighbor, embedding) and no RRF.
- Source-file rule everywhere = `changed_source_files` of `vgar.evaluation.retrieval.dataset`. Multi-file = ≥ 2 such files.
- Stage 1 = every multi-file task (157) + the tasks of `D:\kltn\swe-live\meta\sample50.json` with exactly 1 source file (28) = 185 tasks / 81 repos. Stage 2 = the other 315.
- `require_split`, `split_of`, `assert_heldout_unlocked` stay unchanged; a Live manifest must still be refused by `require_split`.
- Failed / timed-out task: kept in the main table with recall 0; side table on succeeded tasks only; both print n.
- Tasks with 0 source files: excluded from R1 file/function metrics, counted in the report.
- Stage 1 and stage 2 results must come from one `builder_hash`; the summarizer refuses mixed hashes.
- After the first stage-1 result is seen, only crash/data fixes are allowed (never ranking, thresholds, impact): each fix gets a reason line in the report, a commit, and a rerun of every task on the new commit (spec §6 step 6, and the one-hash rule above).
- Per-task child timeout 3600 s (Claude's call; a task that hits it is a failure, not dropped).
- Claude writes code and commands; the user runs every evaluation in WSL and commits (Claude never commits).

## Review Focus

1. Child killed (timeout, OOM, SIGKILL) → the parent still writes a `FAILED` task file with the reason and peak RSS, and the run goes on (Task 3, `test_parent_records_timeout_and_continues`).
2. Run interrupted mid-task, then `--resume` → only complete task files count as done; a leftover `.tmp` is ignored and the task reruns (Task 3, `test_resume_skips_done_and_ignores_tmp`).
3. Stage 2 run on a different commit than stage 1 → the summarizer stops with both hashes named (Task 4, `test_mixed_builder_hash_is_refused`).
4. Task with no source file (stage 2's 12) → not in R1 means, counted under `n_no_source` (Task 4, `test_no_source_task_is_counted_not_averaged`).
5. Archive download fails (repo renamed / commit gone) → `FAILED` with the error class, recall 0 in the main table (Task 3, `test_child_error_becomes_failed_task`; Task 4, `test_failed_task_is_zero_in_main_table`).

---

### Task 1: Live dataset, stage manifests and guard

**Files:**
- Create: `src/vgar/evaluation/swelive.py`
- Create: `scripts/prepare_swelive_manifest.py`
- Test: `tests/test_swelive_dataset.py`

**Interfaces:**
- Produces:
  - `LIVE_DATASET_ID = "SWE-bench-Live/SWE-bench-Live"`, `LIVE_HF_SPLIT = "verified"`, `LIVE_SPLIT = "live"`.
  - `pick_parquet_files(siblings: list[dict], hf_split: str) -> list[str]` — `rfilename`s of the split's parquet files, sorted; `ValueError` naming the siblings when none.
  - `fetch_live_rows(root: Path, revision: str | None = None) -> tuple[list[dict], dict]` — downloads to `root/data/downloads/swelive/<sha>/` (reuse `dataset.download`), returns rows and `{"dataset_id", "dataset_revision", "downloads": [{"path", "hash"}]}`.
  - `select_stage(rows: list[dict], sample_ids: set[str], stage: int) -> list[dict]` — sorted by `instance_id`.
  - `write_live_manifest(root: Path, rows: list[dict], *, provenance: dict, stage: int, dev_repos: set[str]) -> Path`
  - `require_live(manifest: dict) -> None`
- Task row fields (consumed by Tasks 3–4): `instance_id, repo, base_commit, problem_statement, query_hash, patch_hash, gold_patch_path, test_patch_path, fail_to_pass (list[str]), changed_source_files, n_source_files, is_multi_file, seen_in_dev, stage, split ("live")`.

- [ ] **Step 1: Write the failing tests**

```python
def test_pick_parquet_files_only_the_split():
    siblings = [{"rfilename": "data/verified-00000-of-00001.parquet"}, {"rfilename": "data/test-00000-of-00001.parquet"},
                {"rfilename": "data/202501-00000-of-00001.parquet"}, {"rfilename": "README.md"}]
    assert pick_parquet_files(siblings, "verified") == ["data/verified-00000-of-00001.parquet"]
    with pytest.raises(ValueError, match="README.md"):
        pick_parquet_files(siblings[3:], "verified")

def test_select_stage_one_and_two_partition_the_rows():
    # rows: m1 (2 source files), s1, s2 (1 file), z (0 files: patch touches tests/ only); sample = {s1, z}
    assert [r["instance_id"] for r in select_stage(rows, {"s1", "z"}, 1)] == ["m1", "s1"]
    assert [r["instance_id"] for r in select_stage(rows, {"s1", "z"}, 2)] == ["s2", "z"]

def test_manifest_rows_and_files(tmp_path):
    path = write_live_manifest(tmp_path, rows, provenance=PROV, stage=1, dev_repos={"o/a"})
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert manifest["dataset_id"] == LIVE_DATASET_ID and manifest["split"] == "live" and manifest["stage"] == 1
    task = manifest["tasks"][0]
    assert task["split"] == "live" and task["is_multi_file"] and task["n_source_files"] == 2
    assert task["seen_in_dev"] == (task["repo"] == "o/a")
    assert (tmp_path / task["gold_patch_path"]).read_text(encoding="utf-8") == rows[0]["patch"]
    assert task["gold_patch_path"].startswith("data/gold/live_patches/")
    assert task["fail_to_pass"] == ["tests/test_x.py::test_y"]      # JSON-string field in the parquet decoded to a list

def test_rewriting_a_different_manifest_is_refused(tmp_path): ...   # same stage, other rows -> ValueError (locked file)

def test_require_live_accepts_live_and_verified_guard_refuses_it():
    require_live(live_manifest)
    with pytest.raises(ValueError):
        require_live(live_manifest | {"dataset_id": "SWE-bench/SWE-bench_Verified"})
    with pytest.raises(ValueError):
        require_live({**live_manifest, "tasks": [{**live_manifest["tasks"][0], "split": "dev"}]})
    with pytest.raises(ValueError):
        require_split(live_manifest, allowed=("dev",), protocol="r1")
```

- [ ] **Step 2: Run them to see them fail**

Run: `.venv/Scripts/python -m pytest tests/test_swelive_dataset.py -q`
Expected: FAIL, `ModuleNotFoundError: vgar.evaluation.swelive`

- [ ] **Step 3: Implement `swelive.py`**

`fetch_live_rows` follows `prepare_dataset` (HF API `https://huggingface.co/api/datasets/{LIVE_DATASET_ID}` + `/revision/<sha>`, 40-hex check, `resolve/<sha>/<path>` download, `parquet.ParquetFile(...).iter_batches`). `FAIL_TO_PASS` may be a JSON string or a list: store a list. `write_live_manifest` writes `data/gold/live_patches/<id>.patch` and `data/gold/live_test_patches/<id>.patch`, then `data/manifests/swelive-<rev12>-stage<N>-<count>.json` with `dataset_id`, `dataset_revision`, `split`, `stage`, `query_policy`, `downloads`, `tasks`; refuse to overwrite a differing file (same rule as `prepare_dataset`). `require_live` checks `dataset_id`, manifest `split == "live"` and every task `split == "live"`, raising `ValueError`. Logger per module, no print.

- [ ] **Step 4: CLI `scripts/prepare_swelive_manifest.py`**

`python scripts/prepare_swelive_manifest.py <root> --sample D:/kltn/swe-live/meta/sample50.json [--revision <sha>]` writes both stage manifests (dev repos from `configs/m1/w10_dev_manifest.json`) and prints, per stage, task count, multi-file count, repo count.

- [ ] **Step 5: Run the tests**

Run: `.venv/Scripts/python -m pytest tests/test_swelive_dataset.py tests/test_measure_trace_links.py tests/test_gold_impact.py -q`
Expected: all pass

- [ ] **Step 6: Real fetch (Claude, public data, no personal data sent)**

Run: `.venv/Scripts/python scripts/prepare_swelive_manifest.py D:/kltn/swe-live/eval --sample D:/kltn/swe-live/meta/sample50.json`
Expected: stage 1 = 185 tasks, 157 multi-file, 81 repos; stage 2 = 315 tasks. Checked 06/12 against HF revision `babb27e45e072219195db7a744bbf0d3c1a36e56`: split file `data/verified-00000-of-00001.parquet` (siblings also hold `full-*`, `lite-*`, `test-*` and monthly `2024xx-*` files, which the matcher must not pick), 500 rows, no empty `problem_statement`, `FAIL_TO_PASS` is a list, ids/patches/base commits equal `D:\kltn\swe-live\metaerified.json`. Pass `--revision babb27e45e072219195db7a744bbf0d3c1a36e56`. If the counts differ, stop and report before going on.

- [ ] **Step 7: Hand the user the file list to commit** (`src/vgar/evaluation/swelive.py`, `scripts/prepare_swelive_manifest.py`, `tests/test_swelive_dataset.py`).

---

### Task 2: I1 on a graph that is already built

**Files:**
- Modify: `src/vgar/evaluation/gold_impact.py:141-191` (`evaluate_task`)
- Test: `tests/test_gold_impact.py`

**Interfaces:**
- Produces: `impact_on_document(task_id: str, document: dict, checkout: Path, task_roots: list[str], row: dict, *, impact_flags: dict | None = None) -> dict` — the body of `evaluate_task` after the build (same keys, same statuses `OK` / `NO_SOURCE_CHANGE` / `ERROR`). `row` needs `patch`, `test_patch`, `FAIL_TO_PASS`.
- `evaluate_task` keeps its signature and output: builds, adds `layers` when optional layers are on, then returns `out | impact_on_document(...)`.

- [ ] **Step 1: Failing test** `test_impact_on_document_equals_evaluate_task(repo)`: build the fixture repo once with `PythonGraphBuilder(repo_key=..., repository_revision="base").build(repo)`, assert `impact_on_document(...)` == `evaluate_task(...)` minus nothing (default layers add no keys).
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_gold_impact.py -q` → FAIL (`ImportError: impact_on_document`).
- [ ] **Step 3: Move the post-build body into `impact_on_document`;** the `try/except` that turns any error into `status: ERROR` moves with it, `evaluate_task` keeps its own `try` around the build.
- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest tests/test_gold_impact.py ablation_matrix/tests -q` → all pass.
- [ ] **Step 5: File list for the user to commit.**

---

### Task 3: Runner `run_swelive_eval.py`

**Files:**
- Create: `ablation_matrix/run_swelive_eval.py`
- Test: `ablation_matrix/tests/test_run_swelive_eval.py`

**Interfaces:**
- Consumes: Task 1 manifest rows and `require_live`; Task 2 `impact_on_document`; from `run_r1_ablation`: `run_layers(args)` (same `--scip-entry`, `--lsp-entry`, `--node`, `--scip-timeout`, `--lsp-timeout`, `--lsp-max-requests`, plus `add_layer_options` for `--tsg-*`); `runner.load_or_build_graph`, `runner.key_of`, `runner.sha256`, `runner.source_fingerprint`; `read_repository_sources`, `extract_python_tree`, `variant_outputs`, `evaluate_graph_task`, `native_context_metrics`, `component_metrics`, `make_include`, `CorpusIndex`; `TaskOverlayBuilder`, `trace_quality.score_task`; `layer_summary`; `run_no_trace_ablation._prune`.
- Produces: `<out>/tasks/<instance_id>.json`:
  - always: `instance_id, stage, is_multi_file, n_source_files, seen_in_dev, repo, status ("SUCCEEDED"|"FAILED"), wall_seconds, peak_rss_mb, builder_hash`
  - failed: `error_class, error` (`TimeoutExpired` / `Killed:<signal>` / exception class from the child)
  - succeeded: `graph {build_seconds, nodes, edges, graph_version}, source_file_count, layer_status, anchors (int), retrieval_seconds, gold, ranked (task_trace top 100), metrics {"4000": {...}, "12000": {...}}, trace (asdict TraceScore) | trace_error, i1 (impact_on_document dict)`
- Functions: `evaluate_live_task(root: Path, row: dict, args) -> dict` (child work), `run_child(argv: list[str], timeout: float) -> tuple[int, str | None, float, float]` (exit code, kill reason, wall seconds, peak RSS MB), `main(argv) -> int`.

- [ ] **Step 1: Failing tests**

```python
def test_parse_defaults():
    args = run.parse_args(["root", "m.json", "--out", "o"])
    assert args.budgets == (4000, 12000) and args.task_timeout == 3600 and args.scip_timeout == 600
    assert args.lsp_timeout == 30 and args.lsp_max_requests == 200

def test_child_error_becomes_failed_task(tmp_path, monkeypatch):
    # evaluate_live_task raises RuntimeError("404") in --task mode -> task file status FAILED, error_class RuntimeError, exit 0

def test_parent_records_timeout_and_continues(tmp_path):
    # run_child on [sys.executable, "-c", "import time; time.sleep(30)"] with timeout 1
    code, reason, wall, peak = run.run_child([...], timeout=1)
    assert code == -9 and reason == "TimeoutExpired" and wall < 10 and peak > 0
    # a child whose own child sleeps (tagged argv) leaves no process behind after the timeout: pgrep -f <tag> finds none
    # main with two tasks, child of the first sleeps past --task-timeout: first file FAILED/TimeoutExpired, second written

def test_resume_skips_done_and_ignores_tmp(tmp_path, monkeypatch):
    # tasks/a.json complete, tasks/b.json.x.tmp leftover: --resume spawns only b; without --resume a.json existing -> SystemExit

def test_one_graph_build_per_task(tmp_path, monkeypatch):
    # stub load_or_build_graph counting calls, stub scorers: evaluate_live_task on one row -> 1 build, metrics has "4000" and "12000",
    # trace and i1 present; a trace scorer that raises leaves metrics and i1 in place and sets trace_error

def test_manifest_must_be_live(tmp_path):
    # a Verified-style manifest -> ValueError from require_live before any child starts
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest ablation_matrix/tests/test_run_swelive_eval.py -q` → FAIL (module missing).

- [ ] **Step 3: Implement `evaluate_live_task`**

Order: hash check of patch and query (as `run_r1_ablation.evaluate_task`), sources + tree, one `load_or_build_graph(..., cache=False, layers=run_layers(args))`, then per budget `variant_outputs(..., arms=("task_trace",), budget_tokens=b)` and `evaluate_graph_task(..., budget_tokens=b, frontier=True)` plus `native_context_metrics` and `component_metrics` as R1 does; `retrieval_seconds` = wall time of the 4000 `variant_outputs` call; `anchors` = `len(outputs["task_trace"]["anchors"])`. Only after rankings: trace (`TaskOverlayBuilder(document).build(id, problem_statement)`, `score_task(document, overlay, row["changed_source_files"])`) and I1 (`impact_on_document(id, document, tree, roots, {"patch", "test_patch", "FAIL_TO_PASS"})` with `roots` = first path component of each changed source file, or the file itself when at repo root), each in its own `try` so a failure there keeps R1.

- [ ] **Step 4: Implement `run_child` and the parent loop**

```python
# run_child: Popen(argv, start_new_session=True); poll os.wait4(pid, os.WNOHANG) every 0.5 s;
# past timeout -> os.killpg(pid, SIGKILL) (whole group: a plain proc.kill() leaves the scip/node grandchild running,
# checked in WSL 06/12), then os.wait4(pid, 0). Exit code via os.waitstatus_to_exitcode (-9 when killed).
# peak RSS = rusage.ru_maxrss / 1024 (Linux KB -> MB); includes waited-for grandchildren (scip node) as their max, not a sum
# (checked 06/12: child 15 MB + grandchild 600 MB -> 613).
```
Parent: `require_live`, filter `--only`, for each row skip if `tasks/<id>.json` exists (`--resume`) else `SystemExit`; child argv = own argv + `["--task", id]`; if the child left no task file, the parent writes `FAILED` with `error_class` = kill reason or `ChildExit:<code>`; parent adds `wall_seconds`, `peak_rss_mb` to the file in both cases (re-write with `write_json`, which is atomic); `--prune` after each task. `--task` mode: evaluate one row, write its file, exit 0. Write `summary_run.json` with counts, `builder_hash`, manifest hash, budgets, layer args.

- [ ] **Step 5: Run** `.venv/Scripts/python -m pytest ablation_matrix/tests -q` → all pass. Timeout and wait4 tests are skipped on Windows (`pytest.mark.skipif(sys.platform == "win32")`); Claude also runs this test file in WSL.
- [ ] **Step 6: File list for the user to commit.**

---

### Task 4: Summary tables `summarize_swelive.py`

**Files:**
- Create: `ablation_matrix/summarize_swelive.py`
- Test: `ablation_matrix/tests/test_summarize_swelive.py`

**Interfaces:**
- Consumes: Task 3 task files; `run_r1_ablation._bootstrap(values, seed)`; `gold_impact.summarize`; `trace_quality.summarise`, `TraceScore`, `RankedTrace`.
- Produces: `summarize(out: Path, seed: int = 0) -> dict` and CLI `python ablation_matrix/summarize_swelive.py <out>` writing `<out>/summary.json`, `<out>/summary.md`, `<out>/build_time.csv` (`instance_id, repo, source_file_count, nodes, edges, build_seconds, peak_rss_mb, retrieval_seconds, scip_status`).
- Strata: `all`, `multi`, `single`, `seen`, `new`; each stratum, each budget: per metric mean + CI95, two tables `main` (failed = 0, n = all tasks with ≥ 1 source file) and `succeeded`. Extra per-task metrics computed here from `ranked` and `gold`: `acc_file@{1,3,5,10}` (every gold file in the first k distinct paths) and `all_gold_files_in_context` (`packed_gold_file_in_context == 1.0`). Diff `multi − single` with unpaired bootstrap CI95. Robustness: build success rate, SCIP ready / LSP fallback / both failed, anchor rate (`anchors > 0`). Time: log-log slope of `build_seconds` vs `source_file_count` (`statistics.linear_regression` on logs). Per-repo table. I1 and trace per stratum via the existing summarizers.

- [ ] **Step 1: Failing tests**

```python
def test_failed_task_is_zero_in_main_table(tmp_path):
    # a: SUCCEEDED file_recall@5 = 1.0 ; b: FAILED -> main mean 0.5 (n 2), succeeded mean 1.0 (n 1)

def test_no_source_task_is_counted_not_averaged(tmp_path):
    # c: n_source_files 0 -> summary["n_no_source"] == 1 and c in no R1 mean

def test_mixed_builder_hash_is_refused(tmp_path):
    # two task files, builder_hash "h1" / "h2" -> ValueError mentioning h1 and h2

def test_acc_and_all_gold_in_context():
    # gold files {x, y}; ranked paths [x, z, y] -> acc_file@1 0, acc_file@3 1; packed 1.0 -> all_gold_files_in_context 1

def test_strata_split_multi_single_seen_new(tmp_path): ...   # n per stratum matches the task flags
```

- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest ablation_matrix/tests/test_summarize_swelive.py -q` → FAIL.
- [ ] **Step 3: Implement.** `summary.md` = Vietnamese tables in the style of `tv2_r1_all_numbers_2026-11-16.md` (comma decimals), every table titled with stratum, budget and n.
- [ ] **Step 4: Run** `.venv/Scripts/python -m pytest ablation_matrix/tests -q` → all pass.
- [ ] **Step 5: File list for the user to commit.**

---

### Task 5: Run guide and pilot (user runs)

**Files:**
- Create: `docs/status/tv2_swelive_runs_2026-12-06.md`

- [ ] **Step 1: Write the guide** (Vietnamese, like `tv2_g1_embedding_heldout_runs_2026-11-17.md`): copy the committed code to WSL (`~/vgar-live`, at the commit hash), copy `D:\kltn\swe-live\eval\data` (manifests + patches) to `~/rt1live`, the exact runner command with `--tsg-executable/--tsg-tree-sitter-dir`, `--scip-entry`, `--lsp-entry` pointing at the pinned runtimes, `--budgets 4000,12000 --prune --resume`, then the summarizer command; where logs and results go; what to send back (`summary_run.json`, the pilot task files).
- [ ] **Step 2: Pilot.** User runs `--only pilot.txt` with 8 stage-1 tasks Claude picks (4 multi-file, 4 single; small, medium and large repos; at least one repo from dev). Claude checks each file: SUCCEEDED or a clear reason, both budgets present, trace and i1 present, `layer_status.scip` ready or LSP fallback, peak RSS present. Pilot numbers are not used to change anything (spec §6 step 2).
- [ ] **Step 3: Time gate.** Estimate stage 1 = mean `wall_seconds` of the pilot × 185. If > 48 h, stop and ask the user (spec §6 step 3). Otherwise go on.

---

### Task 6: Stage 1 run and report

**Files:**
- Create: `docs/status/tv2_swelive_stage1_<date>.md`

- [ ] **Step 1: User commits the code, records the hash, runs stage 1** (pilot files removed first so stage 1 reruns them on the same commit).
- [ ] **Step 2: Claude runs the summarizer on the copied results** and checks: 185 task files, one `builder_hash`, failures listed with reasons.
- [ ] **Step 3: Write the report:** purpose and pre-registration (spec §1, §5.1, commit hash, tool versions, dataset revision), robustness, R1 tables (budget 4000 main, 12000 side; main and succeeded tables; multi vs single; seen vs new), trace link, I1, build time plot data and slope, per-repo appendix, dev numbers side by side as description only (`tv2_r1_scip_2026-11-18.md`, `tv2_i1_dataflow_2026-12-03.md`), limits (single-file group is a 28-task sample; `F*_approx`; F2P added by `test_patch` not measurable; peak RSS is the max process, not the sum). Every number with its command and result path.
- [ ] **Step 4: Ask the user whether to run stage 2** (same commit, same `--out`, `--resume`), then update the report to 500 tasks if run.
