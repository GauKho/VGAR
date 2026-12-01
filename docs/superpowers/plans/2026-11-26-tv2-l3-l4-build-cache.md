# Đợt 7: Tăng tốc Layer 3/4 — E1 no-op, E2 cache Joern theo file, E3 cache GraphDiff theo commit

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) hoặc
> superpowers:executing-plans để implement task-by-task. Steps dùng checkbox (`- [ ]`).

**Goal:** Giảm thời gian build/phân tích của L3 (`G_code` bằng Joern) và L4 (`GraphDiff`) mà **không đổi định nghĩa**
`G_code`, không đổi output tool, không chạy analyzer trong agent loop. Ba cơ chế:

- **E1** — `build_or_update_graph` trả ngay snapshot cũ khi source/revision/config/dirty không đổi.
- **E2** — cache facts Joern theo `(path, nội dung file, image, export.sc)`; file đổi thì chỉ chạy Joern cho file đó.
- **E3** — cache GraphDiff theo `(revision, max_commits, source_roots, config)` và theo từng commit; HEAD tiến một commit
  thì chỉ tính commit mới.

**Architecture:** Hiện `LiveGraphBuilder` với bất kỳ layer tùy chọn nào luôn full build (`live_build.py:87-88,182-190`),
`joern_runner.run_joern` chạy 2 container cho toàn bộ file (`joern_runner.py:24-27,65-114`),
`run_graphdiff` đi qua từng commit trong cửa sổ (`graphdiff.py:501-515`). Plan thêm 3 module cache ở **cạnh database**,
không ghi vào repo; tool MCP vẫn là 11 core của §10.3, không thêm tool mới.

**Tech Stack:** Python 3.11, dulwich (Git), tree-sitter, Joern pysrc2cpg trong Docker, RefactoringMiner/`ast` fallback,
SQLite, pytest. Không thêm dependency mới.

**Nguồn đã chốt:**
- Proposal `D:\kltn\proposal_vgar_mcp_final_corrected.md` §5.2, §7.2–7.4, §10.3; spec L3-1
  `docs/superpowers/specs/2026-11-09-tv2-l3-1-g-code-design.md`; spec SCIP
  `docs/superpowers/specs/2026-11-24-tv2-scip-in-served-graph-design.md`.
- Số đo L3: `docs/status/tv2_l3_1_g_code_run_2026-11-09.md:7-24` (xarray: 9,1 s → 52,1 s; 70.303 → 208.447 cạnh;
  digest `465308d97fef45e6…` / `c8850c98e900dc93…`).
- Số đo L4: `docs/status/graphdiff_ast_vs_proposal_tools_2026-11-14.md:74-85` (`ast` 13 ms/commit, 30 s/30 commit;
  RM 0,06 s/commit với 1 JVM `-bc`, 165 s; GumTree 249 s).

## Global Constraints

- **Không `git commit`, không merge.** TV2 tự commit. Cuối mỗi task liệt kê file đã đổi.
- Chạy test: `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider <đường dẫn>` trong `D:\kltn\vgar_mcp_mvp_demo`.
- Không in ra stdout trong code server; hàm public có docstring với mục `Args:`; `logger = logging.getLogger(__name__)`.
- **Không đổi** retrieval weights, `ContextPayload`, hình dạng 11 tool, `IncrementalGraphBuilder`, script R1/G1/I1/V1,
  và không gọi Joern/GraphDiff từ agent loop.
- Cache là **best-effort**: file hỏng/đọc lỗi = cache miss, không được làm build fail. Ngược lại, nếu Joern chạy thất bại
  trên **bất kỳ file miss nào** thì trả `JoernResult("failed")` — **không** ghép facts cũ thành `G_code` một phần.
- Mọi key cache có `VERSION` riêng; bump khi đổi serializer/export script/pipeline. Cache cũ không tương thích = miss.
- Thư mục cache: `<thư mục chứa VGAR_GRAPH_DATABASE>/joern-cache` và `…/graphdiff-cache`. Không bao giờ nằm trong repo
  đang phân tích, kể cả khi repo là chính workspace này.
- `graph_version` phải **bằng nhau** giữa build đầy đủ và build từ cache. Số hit/miss chỉ ghi vào `statistics`,
  **không** được băm vào `graph_version`.
- `verify_patch_graph_constraints` phải rebuild bằng cùng Joern image/export digest; nếu lệch thì vẫn trả
  `BUILDER_OPTIONS_OR_SOURCE_DIFFER_FROM_SNAPSHOT` như hiện nay.
- Held-out ShopFlow **chưa được chạm** cho tới khi freeze file được cập nhật hash và ký đủ 3 thành viên.

### Quyết định của plan (chi tiết hoá yêu cầu)

1. E1 chỉ áp dụng khi `layers.any_optional` (đúng đường full-build hiện tại). Đường incremental không đổi.
2. Điều kiện no-op gồm **5 cái**: `graph_version` cũ tồn tại + revision HEAD khớp + `worktree_dirty` khớp +
   `layer_config_digest` khớp + hash nội dung mọi file `.py` khớp. Thiếu một cái thì rebuild. Đặc biệt: đổi file không
   phải `.py` làm đổi `dirty` → vẫn rebuild (an toàn, chi phí nhỏ).
3. `layer_config_digest` = sha256 của `repr(LayerConfigs)` + `BUILDER_VERSION` + `SCHEMA_VERSION` +
   `RESOLVER_PROFILE`. Lưu vào `document["statistics"]["layer_config_digest"]` lúc publish. Graph cũ không có field này
   thì không no-op.
4. E2 cache **mỗi file một entry**: `JoernMethod.path/line/name` là định danh ghép với Function/Method của builder
   (`builder.py:2064-2075`); facts CFG/CDG/DDG nằm nội bộ method (`code_graph.py:46-57`), không có cạnh cross-file trong
   export. Vì vậy cache theo file an toàn, kể cả khi file khác đổi. Key bắt buộc có relative path để tránh ghép nhầm khi
   cùng nội dung được chuyển chỗ.
5. E2 cache full-run **không** cache `cpg.bin`; chỉ cache TSV đã parse. Merge theo thứ tự file đầu vào để
   `graph_version` không đổi.
6. E3 cache 2 tầng: (a) toàn `GraphDiffResult` cho đúng key; (b) `CommitAnalysis` (AST diffs + refactorings) theo
   `commit_id` + blob sha + config detector. Mapping/scoring (`type_commit_edits`, `score_edit`, `raw_diff_entities`)
   luôn chạy lại với `SnapshotIndex` mới vì node id phụ thuộc snapshot.
7. E3 không cache `raw_diff_entities` vào tầng (b) vì nó cần snapshot; tính lại nhưng chỉ trên commit mới.
8. Không thêm tool/resource MCP. Nếu sau E5 đo thấy agent cần hỏi trực tiếp, mở plan riêng.

## Bảng metric và tiêu chí dừng

baseline là số đã đo, không phải mục tiêu suy diễn. `p50/p95` tính trên 5 lượt chạy liên tiếp cùng một repo.

| ID | Kịch bản | Metric chính | Baseline | Mục tiêu | Gate dừng |
|---|---|---|---|---|---|
| E0 | Cold build có Joern (+ GraphDiff nếu bật) | `duration_ms`, node, cạnh, JSON bytes, `graph_version` | xarray 52,1 s; 89.304 node; 208.447 cạnh; 217,7 MB (`tv2_l3_1…:9-12`) | chỉ làm mốc | ghi đủ 5 số + digest `465308d97fef…` |
| E1 | Gọi `build_or_update_graph` lại, source/revision/config/dirty không đổi | `no_op`, `duration_ms` p50/p95, `graph_version` | full build mỗi lần (~52 s với Joern) | `no_op=True`, p95 ≤ 5% E0, version không đổi | KHÔNG được ingest lại; KHÔNG đổi `statistics` trừ `duration_ms` trong payload |
| E2 | Đổi đúng 1 file non-test, build lại | `cache_hits`, `cache_misses`, `duration_ms`, `graph_version`, `code_graph_digest` | Joern chạy lại toàn repo (~52 s) | `misses=1`, `hits=N-1`, thời gian < 25% E0 | `graph_version` và `code_graph_digest` **bằng E0**; mọi edge `CFG_NEXT/DATA_DEPENDS_ON/CONTROL_DEPENDS_ON` giữ `source_tool="joern-pysrc2cpg"` |
| E3a | Chạy GraphDiff cùng `(revision, max_commits, config)` lần 2 | `cache_stats.result`, `duration_ms` | 30 commit / 30 s (`ast`), 165 s (RM) | `hit`, p95 < 1 s | `edits_total`, `edits_validated`, `edits_high_confidence`, `summary.history_label` bằng E0 |
| E3b | HEAD tiến 1 commit, window 30→31 | `cache_stats.commit_hits/misses`, `duration_ms`, `commits_read` | 31 commit tính lại | `misses ≤ 1`, thời gian < 20% E3 cold | cùng output với chạy lạnh trên window 31; không lệch node id |
| E4 | Spike chưa chắc (1-JVM Joern, native Joern, GumTree) | `duration_ms`, reason | chưa có số | chỉ đo, không claim | không đưa vào báo cáo nếu chưa có số p50/p95 |
| E5 | Chất lượng sau cache | I1 multi-file, V1, GD1; `unavailable_features`; payload bytes | xem `docs/status/tv2_proposal_vs_demo_review_2026-11-25.md` | **không tệ hơn** baseline dev | didn't-touch-held-out; freeze hash mới + chữ ký 3 người trước held-out |

Tiêu chí loại bỏ ngay: (1) cache làm đổi `graph_version`; (2) `unavailable_features` tăng; (3) tool payload > 32 KiB;
(4) xuất hiện `BUILDER_OPTIONS_OR_SOURCE_DIFFER_FROM_SNAPSHOT`; (5) I1/V1/GD1 giảm.

## Review Focus

- Joern không có Docker: vẫn `unavailable` + graph build xong, `layers.joern.status` ghi reason; cache không che lỗi này.
- Cache corrupt / truncated / version cũ: phải là miss, không raise, không trả facts sai.
- File đổi nhưng nội dung cùng hash: no-op đúng; file đổi nội dung: rebuild; HEAD đổi nhưng file cùng: rebuild.
- `dirty` đảo mà file `.py` cùng hash: rebuild (để `worktree_dirty` trong statistics không bị cũ).
- RefactoringMiner fallback (`ast`) khác config → key khác; không trộn kết quả RM vào cache `ast`.
- Snapshot mới khi HEAD tiến: không dùng lại `GraphEdit` cũ đã chấm điểm theo node id cũ.

---

### Task 1: Helper dùng chung + E1 no-op trong `LiveGraphBuilder`

**Files:**
- Create: `src/vgar/graph/build_cache.py`
- Modify: `src/vgar/graph/live_build.py`
- Test: `tests/test_live_build_layers.py`

**Interfaces:**
- Produces (trong `build_cache.py`):
  - `current_file_hashes(root: Path) -> dict[str, str]` — dùng `builder.discover_python_files` và
    `PythonGraphBuilder._hash_bytes(path.read_bytes())`; trả `path.relative_to(root).as_posix() -> hash`.
  - `layer_config_digest(layers: LayerConfigs, *, builder_version: str, schema_version: str,
    resolver_profile: str) -> str` — `sha256:` của `repr(từng config theo LAYERS)` + 3 constant, không chứa run id.
- Produces: `LiveGraphBuilder.run()["no_op"]: bool`; `document["statistics"]["layer_config_digest"]: str`.

- [ ] **Step 1: Viết test (RED)** — thêm vào cuối `tests/test_live_build_layers.py`:

```python
def _layer_live(root, database, *, tsg=None):
    fake = tsg or TsgConfig(executable=root.parent / "tsg", tree_sitter_dir=root.parent)
    return LiveGraphBuilder(root, database, layers=LayerConfigs(tsg=fake))

def test_no_op_when_source_revision_config_and_dirty_match(tmp_path, monkeypatch):
    from vgar.graph import live_build
    root, _ = _git_repo(tmp_path)
    calls = []
    original = live_build.PythonGraphBuilder
    class Counting(original):
        def __init__(self, **kwargs):
            calls.append(kwargs)
            super().__init__(**{k: v for k, v in kwargs.items() if k != "tsg"})
    monkeypatch.setattr(live_build, "PythonGraphBuilder", Counting)
    live = _layer_live(root, tmp_path / "g.db")
    first = live.run()
    second = live.run()
    assert first["no_op"] is False and second["no_op"] is True
    assert second["graph_version"] == first["graph_version"] and second["unchanged"] is True
    assert len(calls) == 1

def test_no_op_survives_server_restart(tmp_path):
    root, _ = _git_repo(tmp_path)
    database = tmp_path / "g.db"
    first = _layer_live(root, database).run()
    restarted = _layer_live(root, database).run()
    assert first["no_op"] is False and restarted["no_op"] is True
    assert restarted["graph_version"] == first["graph_version"]

def test_changed_source_forces_rebuild(tmp_path, monkeypatch):
    from vgar.graph import live_build
    root, _ = _git_repo(tmp_path)
    calls = []
    original = live_build.PythonGraphBuilder
    class Counting(original):
        def __init__(self, **kwargs):
            calls.append(1)
            super().__init__(**{k: v for k, v in kwargs.items() if k != "tsg"})
    monkeypatch.setattr(live_build, "PythonGraphBuilder", Counting)
    live = _layer_live(root, tmp_path / "g.db")
    live.run()
    (root / "pkg" / "mod.py").write_bytes(FILES["pkg/mod.py"] + b"\nX = 1\n")
    edited = live.run()
    assert edited["no_op"] is False and edited["changed_files"] == ["pkg/mod.py"] and len(calls) == 2

def test_changed_layer_config_forces_rebuild(tmp_path, monkeypatch):
    from vgar.graph import live_build
    root, _ = _git_repo(tmp_path)
    calls = []
    original = live_build.PythonGraphBuilder
    class Counting(original):
        def __init__(self, **kwargs):
            calls.append(kwargs)
            super().__init__(**{k: v for k, v in kwargs.items() if k != "tsg"})
    monkeypatch.setattr(live_build, "PythonGraphBuilder", Counting)
    database = tmp_path / "g.db"
    _layer_live(root, database).run()
    other = TsgConfig(executable=tmp_path / "other-tsg", tree_sitter_dir=tmp_path)
    LiveGraphBuilder(root, database, layers=LayerConfigs(tsg=other)).run()
    assert len(calls) == 2

def test_revision_flip_forces_rebuild(tmp_path, monkeypatch):
    from vgar.graph import live_build
    root, sha = _git_repo(tmp_path)
    versions = iter([sha, sha, "0" * 40, "0" * 40])
    monkeypatch.setattr(live_build, "head_revision", lambda *a, **k: (next(versions), False))
    calls = []
    original = live_build.PythonGraphBuilder
    class Counting(original):
        def __init__(self, **kwargs):
            calls.append(1)
            super().__init__(**{k: v for k, v in kwargs.items() if k != "tsg"})
    monkeypatch.setattr(live_build, "PythonGraphBuilder", Counting)
    live = _layer_live(root, tmp_path / "g.db")
    live.run()
    assert live.run()["no_op"] is True
    assert live.run()["no_op"] is False and len(calls) == 2

def test_dirty_flip_without_python_change_forces_rebuild(tmp_path):
    root, _ = _git_repo(tmp_path)
    database = tmp_path / "g.db"
    assert _layer_live(root, database).run()["no_op"] is False
    (root / "README.md").write_text("dirty", encoding="utf-8")  # not graphed, but HEAD comparison flips
    assert _layer_live(root, database).run()["no_op"] is False
```

- [ ] **Step 2: Chạy, thấy FAIL** — `ImportError: cannot import name 'current_file_hashes'` hoặc `KeyError: 'no_op'`.

- [ ] **Step 3: Cài đặt**
  - `build_cache.py`: hai hàm như phần Interfaces; import constant từ `builder.py` ở chỗ gọi (không import ngược từ
    `builder` vào `build_cache` để tránh cycle — truyền constant như tham số).
  - `live_build._work`: sau khi lấy `previous`, nếu `self.layers.any_optional` và `previous` tồn tại thì load document
    một lần, lưu `published = {file_hashes, config_digest, revision, dirty, version}`.
  - Trước `_compute`: tính `revision = head_revision(self.root, check_dirty=False)[0]`, `current =
    current_file_hashes(self.root)`, `dirty = head_revision(self.root)[1]`, `digest = layer_config_digest(...)`.
    Nếu `published` và `current == published.file_hashes` và mọi giá trị khớp → gán `job.result` với `no_op=True`,
    `mode="cold"`, `changed_files=[]`, `nodes/edges` lấy từ published document, `unchanged=True`, rồi `return`.
  - Sau `_compute`: `document["statistics"]["layer_config_digest"] = digest` **trước** `store.ingest`.
  - Thêm `"no_op": bool` vào mọi nhánh trả result (cả nhánh rebuild: `False`). Giữ nguyên các key cũ.

- [ ] **Step 4: Chạy, thấy PASS** — chạy `tests/test_live_build_layers.py`, rồi
  `tests/test_patch_checks_from_snapshot.py tests/mcp_server/test_tv2_build_tool.py` để chắc contract cũ không đổi.

- [ ] **Step 5: Liệt kê file** — `src/vgar/graph/build_cache.py`, `src/vgar/graph/live_build.py`, `tests/test_live_build_layers.py`.

---

### Task 2: E2 — cache Joern theo file và chạy Joern chỉ cho file miss

**Files:**
- Create: `src/vgar/graph/joern_cache.py`
- Modify: `src/vgar/graph/code_graph.py` (serializer `JoernMethod`)
- Modify: `src/vgar/graph/joern_runner.py` (`export_script_digest`, cache param, counters)
- Modify: `src/vgar/graph/builder.py` (`joern_cache` kwarg, report counters, digest export script)
- Modify: `src/vgar/graph/layer_config.py` (`LayerConfigs.joern_cache`, tạo cache cạnh DB)
- Test: `tests/test_joern_cache.py` (mới)

**Interfaces:**
- `JoernFileCache(directory: Path)`, `JOERN_CACHE_VERSION = "joern-methods-v1"`.
  - `key(relative_path: str, content: bytes, config: JoernConfig, export_digest: str) -> str`
  - `get_many(keys: Sequence[str]) -> dict[str, tuple[JoernMethod, ...]]`
  - `put_many(entries: Mapping[str, Sequence[JoernMethod]]) -> None`
  - `MAX_ENTRIES = 20000`; prune theo mtime khi vượt.
- `joern_runner.export_script_digest() -> str` — sha256 của `joern/export.sc`.
- `joern_runner.run_joern(root, python_files, config, *, cache: JoernFileCache | None = None) -> JoernResult`;
  `JoernResult` thêm `cache_hits: int = 0`, `cache_misses: int = 0`.
- `PythonGraphBuilder(..., joern_cache: JoernFileCache | None = None)`; `code_graph_report` thêm
  `cache_hits`, `cache_misses`.
- `LayerConfigs.joern_cache: Any = None` — **không** nằm trong `LAYERS`, nên `builder_kwargs()` và `any_optional` không đổi.

- [ ] **Step 1: Viết test (RED)** — tạo `tests/test_joern_cache.py`:

```python
from vgar.graph.code_graph import JoernMethod, method_from_json, method_to_json
from vgar.graph.joern_cache import JoernFileCache
from vgar.graph import joern_runner
from vgar.graph.joern_runner import JoernConfig, JoernResult, export_script_digest

FILES = {"a.py": b"def a():\n    return 1\n", "b.py": b"def b():\n    return 2\n"}

def _methods():
    return (JoernMethod(path="a.py", line=1, name="a", nodes={"1": ("METHOD", 1)},
                        cfg=[("1", "2")], data=[("1", "2", "x")], raises={}),)

def test_method_json_round_trip():
    assert method_from_json(method_to_json(_methods()[0])) == _methods()[0]

def test_key_changes_with_path_content_image_and_export(tmp_path):
    cache = JoernFileCache(tmp_path / "cache")
    config = JoernConfig(image="image:a")
    base = cache.key("a.py", b"x", config, "export-a")
    assert base != cache.key("b.py", b"x", config, "export-a")
    assert base != cache.key("a.py", b"y", config, "export-a")
    assert base != cache.key("a.py", b"x", JoernConfig(image="image:b"), "export-a")
    assert base != cache.key("a.py", b"x", config, "export-b")

def test_all_hits_return_ready_without_docker(tmp_path, monkeypatch):
    from pathlib import Path
    root = Path(tmp_path) / "repo"
    root.mkdir()
    for name, data in FILES.items():
        (root / name).write_bytes(data)
    cache = JoernFileCache(tmp_path / "cache")
    digest = export_script_digest()
    config = JoernConfig()
    keys = {name: cache.key(name, data, config, digest) for name, data in FILES.items()}
    cache.put_many({keys["a.py"]: _methods(), keys["b.py"]: _methods()})
    monkeypatch.setattr(joern_runner, "_analyse", lambda *a, **k: (_ for _ in ()).throw(AssertionError("docker ran")))
    result = joern_runner.run_joern(root, [root / "a.py", root / "b.py"], config, cache=cache)
    assert result.status == "ready" and result.cache_hits == 2 and result.cache_misses == 0
    assert len(result.methods) == 2

def test_partial_hit_runs_only_missed_file(tmp_path, monkeypatch):
    from pathlib import Path
    root = Path(tmp_path) / "repo"
    root.mkdir()
    for name, data in FILES.items():
        (root / name).write_bytes(data)
    cache = JoernFileCache(tmp_path / "cache")
    config, digest = JoernConfig(), export_script_digest()
    cache.put_many({cache.key("a.py", FILES["a.py"], config, digest): _methods()})
    seen = []
    def fake_analyse(temporary, root_, files, config_, deadline):
        seen.append([p.name for p in files])
        return JoernResult("ready", methods=_methods())
    monkeypatch.setattr(joern_runner, "_analyse", fake_analyse)
    result = joern_runner.run_joern(root, [root / "a.py", root / "b.py"], config, cache=cache)
    assert seen == [["b.py"]] and result.cache_hits == 1 and result.cache_misses == 1
    assert result.status == "ready" and len(result.methods) == 2

def test_failed_miss_never_returns_partial_g_code(tmp_path, monkeypatch):
    from pathlib import Path
    root = Path(tmp_path) / "repo"
    root.mkdir()
    for name, data in FILES.items():
        (root / name).write_bytes(data)
    cache = JoernFileCache(tmp_path / "cache")
    config, digest = JoernConfig(), export_script_digest()
    cache.put_many({cache.key("a.py", FILES["a.py"], config, digest): _methods()})
    monkeypatch.setattr(joern_runner, "_analyse", lambda *a, **k: JoernResult("failed", "boom"))
    result = joern_runner.run_joern(root, [root / "a.py", root / "b.py"], config, cache=cache)
    assert result.status == "failed" and result.methods == ()

def test_corrupt_entry_is_a_miss(tmp_path):
    cache = JoernFileCache(tmp_path / "cache")
    key = cache.key("a.py", b"x", JoernConfig(), "export-a")
    cache.directory.mkdir(parents=True, exist_ok=True)
    (cache.directory / f"{key}.json").write_text("{broken", encoding="utf-8")
    assert cache.get_many([key]) == {}

def test_cache_counters_do_not_change_graph_version(tmp_path, monkeypatch):
    from vgar.graph import builder as builder_module
    from vgar.graph.builder import PythonGraphBuilder
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_bytes(b"def a():\n    return 1\n")
    config = JoernConfig()
    def fake_run(root_, files, config_, *, cache=None):
        return JoernResult("ready", methods=_methods(), cache_hits=0 if cache is None else 1,
                           cache_misses=1 if cache is None else 0)
    monkeypatch.setattr(builder_module.joern_runner, "run_joern", fake_run)
    plain = PythonGraphBuilder(repo_key="t/joern", repository_revision="rev", joern=config).build(root)
    cached = PythonGraphBuilder(repo_key="t/joern", repository_revision="rev", joern=config,
                                joern_cache=JoernFileCache(tmp_path / "cache")).build(root)
    assert plain.graph_version == cached.graph_version

def test_layer_configs_puts_cache_next_to_database(tmp_path):
    from vgar.graph.layer_config import layer_configs
    db = tmp_path / "g.db"
    layers = layer_configs({"VGAR_GRAPH_DATABASE": str(db), "VGAR_JOERN": "1"})
    assert layers.joern is not None and layers.joern_cache.directory == tmp_path / "joern-cache"
```

- [ ] **Step 2: Chạy, thấy FAIL** — `ImportError: cannot import name 'JoernFileCache'`.

- [ ] **Step 3: Cài đặt**
  - `code_graph.py`: `method_to_json(m) -> dict` và `method_from_json(data) -> JoernMethod`; dùng danh sách cho
    `nodes` (chuyển `{"id": [label, line]}`), tuple cho `cfg/data`, dict cho `raises`. Không thêm field mới.
  - `joern_cache.py`: key = `sha256(VERSION + "\0" + relative_path + "\0" + sha256(content) + "\0" + image + "\0" +
    export_digest)`. Mỗi file `<key>.json`; đọc bằng `json.loads`, validate VERSION + kiểu dữ liệu, lỗi → miss.
    Ghi atomic: file `.tmp` rồi `os.replace`. `put_many` cập nhật mtime; prune khi > `MAX_ENTRIES`.
  - `joern_runner.py`: `export_script_digest()` đọc `_SCRIPTS / "export.sc"`. Trong `run_joern`, nếu `cache` không
    `None`: tính key cho từng file (đọc bytes, lỗi → `JoernResult("failed", …)`), lấy hits, gọi `_analyse` **chỉ với
    file miss**; nếu `_analyse` trả status không `ready` → trả ngay status đó, `methods=()`; nếu `ready` thì
    `cache.put_many` cho miss rồi merge `hits + fresh` theo đúng thứ tự `python_files`. Không cache khi `cache is None`.
  - `builder.py`: `__init__` nhận `joern_cache`; `_run_joern` truyền `cache=self.joern_cache` và ghi
    `cache_hits/cache_misses` vào report. `_calculate_graph_version` đổi đoạn Joern
    (`builder.py:354-356`) thành băm thêm `export_script_digest()` — **không** băm counters.
  - `layer_config.py`: thêm field `joern_cache`; trong `layer_configs`, sau khi xử lý `database`, nếu `joern is not None`
    và database tuyệt đối thì `joern_cache = JoernFileCache(Path(database).parent / "joern-cache")`.
    `LayerConfigs.builder_kwargs()` vẫn chỉ trả 5 key cũ; `LiveGraphBuilder._compute` truyền thêm
    `joern_cache=self.layers.joern_cache`.

- [ ] **Step 4: Chạy, thấy PASS** — `tests/test_joern_cache.py`, rồi `tests/test_joern_runner.py tests/test_graph_builder.py`
  để chắc runner cũ không đổi khi không truyền cache.

- [ ] **Step 5: Liệt kê file** — `src/vgar/graph/joern_cache.py`, `src/vgar/graph/code_graph.py`,
  `src/vgar/graph/joern_runner.py`, `src/vgar/graph/builder.py`, `src/vgar/graph/layer_config.py`,
  `src/vgar/graph/live_build.py`, `tests/test_joern_cache.py`.

---

### Task 3: E3 — cache GraphDiff theo kết quả và theo commit

**Files:**
- Create: `src/vgar/graph/graphdiff_cache.py`
- Modify: `src/vgar/graph/graphdiff.py` (serializer, `cache` param, `cache_stats`)
- Modify: `scripts/graphdiff.py` (`--cache-dir`, in cache stats)
- Test: `tests/test_graphdiff_cache.py` (mới)

**Interfaces:**
- `GraphDiffCache(directory: Path)`, `GRAPHDIFF_CACHE_VERSION = "graphdiff-v1"`.
  - `result_key(repo_key, revision, max_commits, source_roots, config_digest) -> str`
  - `commit_key(commit_id, blob_shas: Mapping[str, str], detector_digest) -> str`
  - `get_result(key) -> GraphDiffResult | None`, `put_result(key, result)`
  - `get_commit(key) -> CommitAnalysis | None`, `put_commit(key, analysis)`
  - `CommitAnalysis(files: tuple[PythonFileDiff, ...], refs: CommitRefactorings)` — dataclass trong cache module.
- `run_graphdiff(..., cache: GraphDiffCache | None = None) -> GraphDiffResult`;
  `GraphDiffResult` thêm `cache_stats: dict[str, Any] = field(default_factory=dict)`.
  `summary` **không đổi** để so sánh full/cached được trực tiếp.

Serializer cần thiết (đặt trong `graphdiff_cache.py`): `DefinitionSpan`, `SymbolEdit`, `PythonAstDiff`, `ParseError`,
`PythonFileDiff`, `FileVersion`, `SymbolRef`, `Refactoring` (frozenset → sorted list), `CommitRefactorings`,
`GraphEdit` (`to_json()` đã có; cần `from_json` chuyển `before/after` về tuple), `GraphDiffResult`.

- [ ] **Step 1: Viết test (RED)** — tạo `tests/test_graphdiff_cache.py`:

```python
from vgar.graph import graphdiff
from vgar.graph.graphdiff import GraphDiffResult, GraphEdit
from vgar.graph.graphdiff_cache import GraphDiffCache, graph_diff_result_from_json, graph_diff_result_to_json

def _edit():
    return GraphEdit(commit_id="c1", path="p.py", edit_type="UPDATE_METHOD_BODY", entity="p.f",
                     node_id="n1", node_type="Function", in_test_file=False, node_in_snapshot=True,
                     before=(1, 2), after=(1, 2), is_refactoring=False, refactoring=None)

def test_result_json_round_trip(tmp_path):
    result = GraphDiffResult((_edit(),), ({"path": "p.py"},), {"history_label": "git:x:1"})
    assert graph_diff_result_from_json(graph_diff_result_to_json(result)) == result

def test_exact_result_hit_skips_history(tmp_path, monkeypatch):
    cache = GraphDiffCache(tmp_path / "cache")
    from vgar.graph.builder import PythonGraphBuilder
    from pathlib import Path
    root = tmp_path / "repo"; root.mkdir()
    (root / "p.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    doc = PythonGraphBuilder(repo_key="t/gd", repository_revision="0" * 40).build(root)
    def fake_history(*a, **k):
        raise AssertionError("history must not run on a result hit")
    monkeypatch.setattr(graphdiff, "read_commit_history", fake_history)
    key = cache.result_key("t/gd", "0" * 40, 3, ("src",), "cfg-a")
    cache.put_result(key, GraphDiffResult((_edit(),), (), {"history_label": "git:x:3"}))
    result = graphdiff.run_graphdiff(root, doc, max_commits=3, cache=cache, config_digest="cfg-a")
    assert result.cache_stats["result"] == "hit" and result.summary["history_label"] == "git:x:3"

def test_commit_key_includes_blob_shas_and_detector(tmp_path):
    cache = GraphDiffCache(tmp_path / "cache")
    base = cache.commit_key("c1", {"p.py": "blob-a"}, "ast-v1")
    assert base != cache.commit_key("c1", {"p.py": "blob-b"}, "ast-v1")
    assert base != cache.commit_key("c1", {"p.py": "blob-a"}, "rm-v1")

def test_corrupt_result_is_a_miss(tmp_path):
    cache = GraphDiffCache(tmp_path / "cache")
    key = cache.result_key("t/gd", "0" * 40, 3, ("src",), "cfg-a")
    cache.directory.mkdir(parents=True, exist_ok=True)
    (cache.directory / f"result-{key}.json").write_text("{broken", encoding="utf-8")
    assert cache.get_result(key) is None
```

Thêm một test cho tầng commit (không cần Docker) — nằm tiếp trong cùng file:

```python
def test_old_commit_analysis_is_reused_on_new_snapshot(tmp_path, monkeypatch):
    from dataclasses import replace
    from git_fixture import linear_repo
    from dulwich import porcelain
    from vgar.graph.builder import PythonGraphBuilder

    root = tmp_path / "repo"
    shas = linear_repo(root, [
        ("base", {"p.py": b"def f():\n    return 1\n"}),
        ("next", {"p.py": b"def f():\n    return 2\n"}),
    ])
    porcelain.reset(str(root), "hard")   # dulwich commit không checkout sẵn
    cache = GraphDiffCache(tmp_path / "cache")
    doc = PythonGraphBuilder(repo_key="t/gd", repository_revision=shas[0]).build(root)

    calls = {"diff": [], "refs": []}
    real_diff, real_refs = graphdiff.diff_python_commit, graphdiff.detect_refactorings

    def counted_diff(repo_root, commit):
        calls["diff"].append(commit.commit_id)
        return real_diff(repo_root, commit)

    def counted_refs(repo_root, history, blobs, config):
        calls["refs"].extend(c.commit_id for c in history.commits)
        return real_refs(repo_root, history, blobs, config)

    monkeypatch.setattr(graphdiff, "diff_python_commit", counted_diff)
    monkeypatch.setattr(graphdiff, "detect_refactorings", counted_refs)
    graphdiff.run_graphdiff(root, doc, max_commits=30, cache=cache)  # warm 1 commit của shas[0]

    assert calls["diff"] == [shas[0]] and calls["refs"] == [shas[0]]
    calls["diff"].clear(); calls["refs"].clear()

    original_index = graphdiff.SnapshotIndex.from_document
    def shifted_index(document, **kwargs):
        return replace(original_index(document, **kwargs), revision=shas[1])
    monkeypatch.setattr(graphdiff.SnapshotIndex, "from_document", shifted_index)

    result = graphdiff.run_graphdiff(root, doc, max_commits=30, cache=cache)
    assert result.cache_stats["commit_hits"] == 1 and result.cache_stats["commit_misses"] == 1
    assert calls["diff"] == [shas[1]] and calls["refs"] == [shas[1]]
```

- [ ] **Step 2: Chạy, thấy FAIL** — `ImportError: cannot import name 'GraphDiffCache'`.

- [ ] **Step 3: Cài đặt**
  - `graphdiff_cache.py`: implement serializer + 2 tầng cache như Interfaces; mọi lỗi đọc/giải mã = miss; ghi atomic;
    giới hạn `MAX_RESULTS = 20`, `MAX_COMMITS = 2000`, prune theo mtime.
  - `graphdiff.py`:
    - thêm `config_digest` tham số nội bộ (mặc định `sha256(asdict(config) sorted + asdict(rm_config))`);
    - nếu `cache` và `get_result(result_key)` trả về → `return replace(result, cache_stats={"result": "hit"})`;
    - khi `cache is None`: giữ nguyên đường hiện nay — một lần `detect_refactorings` cho cả window rồi vòng lặp commit;
    - khi có `cache`: chuyển `detect_refactorings` vào xử lý **từng commit miss** (truyền `CommitHistory` một commit +
      blobs của commit đó). Vòng lặp commit thử `cache.get_commit(commit_key)`; hit → dùng `analysis.files/analysis.refs`,
      không gọi `diff_python_commit` hay `detect_refactorings` cho commit đó; miss → chạy như hiện nay rồi `put_commit`.
      Blobs vẫn được đọc cho `raw_diff_entities` và `type_commit_edits`;
    - luôn chạy `type_commit_edits`, `score_edit`, `raw_diff_entities`; gán `cache_stats` gồm `result`,
      `commit_hits`, `commit_misses`; KHÔNG sửa `summary`.
  - `scripts/graphdiff.py`: thêm `--cache-dir`; khi có thì tạo `GraphDiffCache`, truyền vào `run_graphdiff`, ghi
    `cache_stats` vào `summary.json` **chỉ trong file output của CLI** (không đưa vào `GraphDiffResult.summary`).

- [ ] **Step 4: Chạy, thấy PASS** — `tests/test_graphdiff_cache.py`, rồi
  `tests/test_graphdiff.py tests/test_graphdiff_cli.py tests/test_graphdiff_label_kit.py`.

- [ ] **Step 5: Liệt kê file** — `src/vgar/graph/graphdiff_cache.py`, `src/vgar/graph/graphdiff.py`,
  `scripts/graphdiff.py`, `tests/test_graphdiff_cache.py`.

---

### Task 4: Harness đo E0–E3 và template báo cáo

**Files:**
- Create: `scripts/eval_build_cache.py`
- Create: `tests/test_eval_build_cache.py`
- Create: `docs/status/tv2_l3_l4_build_cache_experiment.md` (template, điền số ở Task 5)

**Interfaces:**
- CLI: `python scripts/eval_build_cache.py <repo> --database <absolute.db> [--max-commits 30]
  [--joern] [--source-root src] [--graphdiff-cache <dir>]`
- Output: `results/build_cache/<repo>-<utc>/report.json`, mỗi entry có tối thiểu:
  `scenario`, `duration_ms`, `graph_version`, `no_op`, `cache_stats`, `digest`, `nodes`, `edges`.
  Không in nội dung graph ra stdout; chỉ in đường dẫn report.

- [ ] **Step 1: Viết test (RED)** — tạo `tests/test_eval_build_cache.py`:

```python
from scripts.eval_build_cache import build_report_entry, write_report  # hoặc importlib theo convention repo

def test_report_entry_has_required_keys():
    entry = build_report_entry("E0", {"graph_version": "sha256:x", "nodes": 2, "edges": 1, "no_op": False},
                               duration_ms=12.0, cache_stats=None)
    assert entry["scenario"] == "E0" and entry["duration_ms"] == 12.0
    assert {"graph_version", "no_op", "cache_stats", "nodes", "edges"} <= entry.keys()

def test_write_report_creates_json(tmp_path):
    path = write_report(tmp_path, [{"scenario": "E1", "duration_ms": 1}])
    assert path.is_file() and '"E1"' in path.read_text(encoding="utf-8")
```

- [ ] **Step 2: Chạy, thấy FAIL** — module chưa tồn tại.

- [ ] **Step 3: Cài đặt**
  - `eval_build_cache.py`: dùng `LiveGraphBuilder` cho E0/E1/E2; `run_graphdiff` cho E3a/E3b; đo bằng
    `time.perf_counter`; lưu report bằng `json.dumps(..., indent=2, ensure_ascii=False)`. Khi `--joern` không được truyền
    thì vẫn chạy được (dùng layer rỗng) để test unit nhanh; nhưng báo cáo phải ghi rõ `joern=False`.
  - Template status doc chứa nguyên bảng metric của plan này, các ô để trống `ĐANG CHỜ`, và mục "Cách chạy lại".

- [ ] **Step 4: Chạy, thấy PASS** — `tests/test_eval_build_cache.py`.

- [ ] **Step 5: Liệt kê file** — `scripts/eval_build_cache.py`, `tests/test_eval_build_cache.py`,
  `docs/status/tv2_l3_l4_build_cache_experiment.md`.

---

### Task 5: Thực nghiệm trên repo thật và khép freeze (thủ công, sau khi Task 1–4 PASS)

**Files:**
- Modify (điền số): `docs/status/tv2_l3_l4_build_cache_experiment.md`
- Có thể modify: `docs/protocol_freeze_heldout.md` (chỉ khi đã chốt config và đủ chữ ký)

- [ ] **Step 1: Chạy E0/E1/E2 trên `xarray`** (có Docker + image ghim). Ghi p50/p95 của 5 lượt;
  so `graph_version` và `code_graph_digest` với mốc `465308d97fef45e6…`. Dừng ngay nếu lệch.

- [ ] **Step 2: Chạy E3a/E3b trên cùng repo** với `max_commits=30`, `source_root=src`, `ast` + RefactoringMiner
  (1 JVM `-bc`). So `edits_total`, `edits_validated`, `edits_high_confidence`, `history_label`.

- [ ] **Step 3: Chạy E4 dạng spike** (1-JVM Joern / native / GumTree) nếu còn thời gian. Không đưa số chưa có p50/p95
  vào báo cáo chính.

- [ ] **Step 4: Chạy E5 trên dev** — I1 multi-file, V1, GD1; kiểm tra `unavailable_features` không tăng, payload ≤32 KiB,
  không có lỗi rebuild lệch backend.

- [ ] **Step 5: Cập nhật freeze** — thay hash config cũ `sha256:993f02c9…` bằng hash mới, điền mọi ô `ĐANG CHỜ`,
  xin chữ ký 3 thành viên + tag `protocol-freeze`. **Chỉ sau đó** chạy ShopFlow held-out, mỗi config đúng 1 lượt.

- [ ] **Step 6: Liệt kê file** — doc status đã điền số; (nếu có) freeze file đã cập nhật.

---

## Definition of Done

- Tất cả test trong Task 1–4 PASS; E0–E5 có số thật trong `docs/status/tv2_l3_l4_build_cache_experiment.md`.
- `graph_version` cold == cached; `code_graph_digest` cold == cached; GraphDiff summary cold == cached.
- Không có tool/resource MCP mới; agent vẫn gọi đúng 11 core tool của proposal §10.3.
- Không commit/push; không chạm held-out trước freeze hợp lệ.
