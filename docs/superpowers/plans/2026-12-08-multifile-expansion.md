# Mở rộng vòng hai cho bug nhiều file: kế hoạch triển khai

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Đo xem các file gold bị sót của bug nhiều file nằm ở đâu trên graph. Sau đó thêm cờ `use_result_expansion` vào
retrieval, chọn tham số trên 28 task dev nhiều file, và đưa cánh mới vào freeze R1.

**Architecture:**
- Bước 1 là một spike đọc graph đã cache, dùng adjacency của chính `GraphContextRetriever`, để chẩn đoán.
- Bước 2 thêm một vòng sau lần chấm điểm đầu tiên trong `GraphContextRetriever.retrieve()`: lấy các mục đầu bảng làm
  seed, đi 1 bước qua `self.adjacency`, gộp ứng viên, rồi chấm điểm lại bằng công thức cũ.
- Bước 3 thêm các cánh vào `retrieval_variants.GRAPH_ARM_SPECS` và họ kiểm định "nhiều file" vào `run_r1_ablation.summarize`.

**Tech Stack:** Python 3.11, pytest. Chạy trong WSL (`~/.vgar-wsl`), code chạy từ bản sao `~/vgar-mf`, dữ liệu ở `~/rtmf`.

**Spec:** `docs/superpowers/specs/2026-12-08-multifile-expansion-design.md`

## Global Constraints

- Chỉnh tham số **chỉ trên** 28 task dev nhiều file
  (`~/rtmf/data/manifests/verified-c104f840cc67-dev-28.json`). Kiểm "không hỏng" trên dev 50
  (`~/rt1/data/manifests/w10-dev-50-gold.json`).
- **Không mở held-out, và không chỉnh theo số Live.**
- Cờ tắt thì `ranking_config_hash(RetrievalConfig())` vẫn bằng `FROZEN_RANKING_HASH`
  (`tests/test_graph_retrieval.py:23`), và kết quả các cánh cũ không đổi.
- Không bật layer (giống freeze). Ngân sách 12.000 là chính, báo thêm 4000.
- Lưới chọn tham số tối đa **6** cấu hình, khai báo trước khi chạy.
- Ngưỡng dừng sau bước 1: dưới **30%** file gold bị sót nằm trong 1–2 bước từ G1 thì dừng.
- Quy tắc MCP: không in ra stdout trong `src/`, mỗi module một logger, docstring có Args.
- Người dùng tự commit. Claude chỉ đưa danh sách file và lệnh.

## Review Focus

1. **Seed là anchor, hoặc seed đã có trong `states`:** vòng hai không được làm giảm confidence hay khoảng cách của ứng
   viên cũ. Test `test_expansion_never_lowers_existing_state` (Task 3).
2. **Không có ứng viên nào**, chẳng hạn issue không có anchor: vòng hai không chạy, kết quả giống hệt khi tắt cờ. Test
   `test_expansion_with_no_candidates_is_noop` (Task 3).
3. **Node mới bị `include` loại** (test, file ngoài corpus): không được đưa vào. Test
   `test_expansion_respects_include` (Task 3).
4. **Graph đã ở trần `max_candidates`:** vòng hai không vượt trần. Test `test_expansion_respects_max_candidates`
   (Task 3).
5. **Task không có G1** trong chẩn đoán: vẫn có dòng kết quả, chỉ đo khoảng cách từ anchor. Test
   `test_task_without_found_gold_uses_anchors_only` (Task 1).

---

### Task 1: Spike chẩn đoán và báo cáo

**Files:**
- Create: `spikes/multifile_diagnosis/diagnose.py`
- Create: `spikes/multifile_diagnosis/test_diagnose.py`
- Create: `spikes/multifile_diagnosis/run_wsl.sh`
- Create: `docs/status/tv2_multifile_diagnosis_2026-12-08.md`

**Interfaces:**
- Consumes:
  - graph đã cache trong `~/rtmf/data/graphs/` (do `run_r1_ablation.py --cache-graphs` tạo; lượt build đang chạy);
  - các bước dựng giống hệt `evaluate_task` (`ablation_matrix/run_r1_ablation.py:179-195`):
    `read_repository_sources(row, root/"data"/"repositories", network=False)`, `extract_python_tree`,
    `runner.load_or_build_graph(..., cache=True, layers=run_layers(args))`, `CorpusIndex(sources)`, rồi
    `variant_outputs(document, tree, row["problem_statement"], include=make_include(corpus), ..., arms=("task_trace",), sources=sources)`.
    Chỉ đọc `outputs["task_trace"]["candidates"]` và `"anchors"`. Phải truyền đúng `include` và `sources`, nếu không thì
    danh sách ứng viên khác với lượt baseline;
  - `GraphContextRetriever(document, tree, ...).adjacency`.
- Produces:
  - `shortest_hops(adjacency: dict[str, list[tuple[str, float, str]]], sources: set[str], targets: set[str], max_hops: int = 3) -> tuple[int, tuple[str, ...]] | None`:
    số bước ít nhất và chuỗi tên quan hệ của một đường đi;
  - `diagnose_task(...) -> list[dict]`: mỗi file gold khác G1 một dòng, gồm các khóa `instance_id`, `gold_file`,
    `g1_file` (None nếu không có), `candidate_file_rank` (None nếu không phải ứng viên), `top100`, `hops_from_g1`,
    `relations_from_g1`, `hops_from_anchors`, `relations_from_anchors`, `same_component`, `same_dir`.

- [ ] **Step 1: Viết test cho `shortest_hops` và cho task không có G1**

```python
def test_shortest_hops_finds_two_step_path():
    adj = {"a": [("b", 1.0, "CALLS")], "b": [("a", 1.0, "CALLERS"), ("c", 0.9, "IMPORTS")],
           "c": [("b", 0.9, "IMPORTED_BY")]}
    assert shortest_hops(adj, {"a"}, {"c"}) == (2, ("CALLS", "IMPORTS"))
    assert shortest_hops(adj, {"a"}, {"c"}, max_hops=1) is None
    assert shortest_hops(adj, {"a"}, {"a"}) == (0, ())

def test_task_without_found_gold_uses_anchors_only():
    rows = rows_for(gold=["x.py", "y.py"], file_rank={}, adjacency=..., anchors={"x.py::f"})
    assert all(row["g1_file"] is None and row["hops_from_g1"] is None for row in rows)
    assert {row["gold_file"] for row in rows} == {"x.py", "y.py"}
```

`rows_for` là phần thuần của `diagnose_task`: nhận gold, thứ hạng file, adjacency, map node→path, anchor; không đọc
đĩa.

- [ ] **Step 2: Chạy test, thấy fail**

Run: `.venv/Scripts/python.exe -m pytest spikes/multifile_diagnosis/test_diagnose.py -q`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Viết `shortest_hops`, `rows_for`, `diagnose_task` và `main` trong `diagnose.py`**

- `shortest_hops`: BFS trên `adjacency` (đã có cả hai chiều), gặp node đích đầu tiên thì dừng. Đã kiểm: `Component`
  không nằm trong `_RETRIEVABLE`, nên không có đường tắt kiểu File → Component → File. Mỗi bước giữa hai file luôn đi qua
  một quan hệ giữa symbol.
- G1 là file gold có thứ hạng file tốt nhất trong toàn bộ `candidates`.
- `main(root, manifest, out_json)` lặp qua manifest, ghi `out_json` (danh sách dòng) và in bảng tổng hợp ra stderr.
- Phải chạy từ bản sao `~/vgar-mf`, để `builder_hash` khớp cache. Cache không khớp thì dừng với lỗi rõ ràng, **không**
  build lại.

- [ ] **Step 4: Chạy test, thấy pass**

Run: `.venv/Scripts/python.exe -m pytest spikes/multifile_diagnosis/test_diagnose.py -q`
Expected: 2 passed.

- [ ] **Step 5: Chạy trên 28 task trong WSL**

`run_wsl.sh` chép `diagnose.py` vào `~/vgar-mf/spikes/multifile_diagnosis/`, rồi chạy
`PYTHONPATH=src ~/.vgar-wsl/bin/python spikes/multifile_diagnosis/diagnose.py ~/rtmf <manifest> ~/rtmf/results/diagnosis.json`.
Expected: 28 task, mỗi task có ít nhất một dòng, không có lỗi cache.

- [ ] **Step 6: Viết báo cáo `tv2_multifile_diagnosis_2026-12-08.md`**

Gồm các bảng:
- (a) file bị sót: có là ứng viên hay không, thứ hạng nếu có;
- (b) phân bố `hops_from_g1` (0–3, không tới), so với `hops_from_anchors`;
- (c) tần suất các loại quan hệ trên đường đi ngắn nhất;
- (d) cùng component / cùng thư mục.

Cuối báo cáo đặt **cổng quyết định**:
- dưới 30% file nằm trong 1–2 bước từ G1 → dừng;
- phần lớn đã là ứng viên → chọn cách "thêm + cộng điểm";
- phần lớn chưa là ứng viên → chọn cách "chỉ thêm".

Ghi `expansion_relations` đề xuất: các quan hệ chiếm phần lớn đường đi 1 bước.

- [ ] **Step 7: Dừng, báo người dùng kết quả và cổng quyết định. Chờ người dùng chọn rồi mới làm Task 2.**

- [ ] **Step 8: Đưa lệnh commit cho người dùng**

```bash
git add spikes/multifile_diagnosis docs/status/tv2_multifile_diagnosis_2026-12-08.md ablation_matrix/run_r1_ablation.py
git commit -m "spike(retrieval): where the missed gold files of multi-file tasks sit on the graph (28 dev tasks)"
```

(`run_r1_ablation.py` vì có thêm cờ `--cache-graphs`.)

### Task 2: Các trường cấu hình

**Files:**
- Modify: `src/vgar/graph/retrieval.py`: `RetrievalConfig` (dòng 44–65), `__post_init__`, `RT1_FLAG_DEFAULTS` (dòng 103)
- Test: `tests/test_retrieval_expansion.py` (file mới)

**Interfaces:**
- Produces: các trường của `RetrievalConfig`:
  - `use_result_expansion: bool = False`;
  - `expansion_seeds: int = 5`;
  - `expansion_decay: float = 0.5`;
  - `expansion_relations: tuple[str, ...] = ()` (tên quan hệ trong `self.adjacency`, ví dụ `"CALLS"`, `"IMPORTED_BY"`);
  - `expansion_boost_existing: bool = False` (cách "thêm + cộng điểm").
- Cả năm trường được thêm vào `RT1_FLAG_DEFAULTS` với đúng các giá trị tắt ở trên.

- [ ] **Step 1: Viết test**

```python
def test_expansion_fields_off_keep_frozen_hash():
    assert ranking_config_hash(RetrievalConfig()) == FROZEN_RANKING_HASH
    assert ranking_config_hash(RetrievalConfig(use_result_expansion=True, expansion_relations=("CALLS",))) != FROZEN_RANKING_HASH

@pytest.mark.parametrize("field,value", [("expansion_seeds", 0), ("expansion_decay", 1.5),
                                         ("expansion_relations", ("NOT_A_RELATION",)), ("use_result_expansion", 1)])
def test_expansion_fields_are_validated(field, value):
    with pytest.raises((InvalidLimitError, InvalidQueryError)):
        RetrievalConfig(**{field: value})
```

- [ ] **Step 2: Chạy test, thấy fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_retrieval_expansion.py -q`
Expected: FAIL (`TypeError: unexpected keyword`).

- [ ] **Step 3: Thêm các trường và kiểm tra hợp lệ**

- `expansion_seeds` ≥ 1.
- `0 < expansion_decay ≤ 1`.
- Mỗi phần tử của `expansion_relations` phải nằm trong tập tên quan hệ mà `_index_relations` tạo ra. Khai báo tập này
  một lần thành hằng `_RELATIONS` ở đầu module.
- Các cờ phải là bool thật.

- [ ] **Step 4: Chạy test, cùng các test hash cũ**

Run: `.venv/Scripts/python.exe -m pytest tests/test_retrieval_expansion.py tests/test_retrieval_variables.py tests/test_retrieval_rt1.py tests/test_graph_retrieval.py -q`
Expected: tất cả pass.

### Task 3: Vòng mở rộng trong `retrieve()`

**Files:**
- Modify: `src/vgar/graph/retrieval.py`: `retrieve()` (vòng chấm điểm, dòng 306–347); thêm method `_expand_from_results`
- Test: `tests/test_retrieval_expansion.py`

**Interfaces:**
- Consumes: các trường ở Task 2.
- Produces:
  - `GraphContextRetriever._expand_from_results(self, seeds: list[str], states: dict[str, tuple[int, float, tuple[str, ...]]], include) -> dict[str, tuple[int, float, tuple[str, ...]]]`:
    trả về các state mới hoặc được nâng;
  - rationale có dạng `f"RESULT_EXPANSION:{relation}:{seed}->{target}"`.

- [ ] **Step 1: Viết test**

Dùng graph nhỏ dựng bằng `PythonGraphBuilder` trên một repo tạm. Theo mẫu `_repo` / `_candidates` của
`tests/test_retrieval_variables.py`, repo có `a.py` gọi `b.py`, và `b.py` gọi `c.py`; issue chỉ nhắc tên hàm trong
`a.py`; `max_hops=1`.

```python
def test_expansion_reaches_a_file_one_step_past_the_top_result(tmp_path):
    root, doc = _repo(tmp_path)
    off = _candidate_paths(root, doc, max_hops=1)
    on = _candidate_paths(root, doc, max_hops=1, use_result_expansion=True, expansion_seeds=2,
                          expansion_relations=("CALLS",))
    assert "c.py" not in off and "c.py" in on

def test_expansion_never_lowers_existing_state(tmp_path): ...   # mọi node có ở cả hai: distance_on <= distance_off, confidence_on >= confidence_off
def test_expansion_with_no_candidates_is_noop(tmp_path): ...   # issue không có anchor: kết quả bật == tắt
def test_expansion_respects_include(tmp_path): ...             # include loại c.py: c.py không xuất hiện
def test_expansion_respects_max_candidates(tmp_path): ...      # max_candidates=2: số ứng viên được đếm <= 2
def test_boost_existing_raises_a_neighbour_of_the_top_result(tmp_path): ...   # expansion_boost_existing=True: confidence của b tăng, rationale có RESULT_EXPANSION
def test_default_ranking_unchanged(tmp_path): ...              # cờ tắt: candidates giống hệt RetrievalConfig()
```

- [ ] **Step 2: Chạy test, thấy fail**

Run: `.venv/Scripts/python.exe -m pytest tests/test_retrieval_expansion.py -q`
Expected: các test mới FAIL.

- [ ] **Step 3: Cài đặt**

- Gom phần dựng một candidate trong vòng `for node_id, (distance, confidence, rationale) in states.items()` thành
  một closure cục bộ, để chấm lại được. Logic chấm điểm giữ nguyên.
- Khi bật `use_result_expansion` và có candidate:
  1. sắp xếp như hiện tại;
  2. `seeds` = node_id của `expansion_seeds` candidate đầu;
  3. gọi `_expand_from_results`;
  4. `states.update(...)`;
  5. dựng và sắp xếp lại toàn bộ candidate.
- `_expand_from_results`:
  - với mỗi seed, duyệt `self.adjacency[seed]` và lọc theo `expansion_relations`;
  - state mới = `(d_seed + 1, min(c_seed, c_edge) * expansion_decay, rationale_seed + (tag,))`;
  - target chưa có trong `states` thì thêm, nếu qua được `include`, không phải `tests.`, và tổng số ứng viên được đếm
    còn dưới `max_candidates`;
  - target đã có thì chỉ nâng confidence khi `expansion_boost_existing` bật và confidence mới lớn hơn, giữ distance cũ;
  - trùng target thì lấy confidence lớn nhất.
- Mỗi lần thêm hoặc nâng, ghi một sự kiện trace `retrieval_result_expansion`.

- [ ] **Step 4: Chạy test, thấy pass, rồi chạy cả nhóm retrieval**

Run: `.venv/Scripts/python.exe -m pytest tests/test_retrieval_expansion.py tests/test_graph_retrieval.py tests/test_retrieval_rt1.py tests/test_retrieval_variables.py tests/test_retrieval_proposal_alignment.py -q`
Expected: tất cả pass.

### Task 4: Các cánh, họ kiểm định "nhiều file" và lượt chạy dev

**Files:**
- Modify: `ablation_matrix/retrieval_variants.py:26-33` (`GRAPH_ARM_SPECS`)
- Modify: `ablation_matrix/run_r1_ablation.py`: `METRICS`, `PAIRS`, thêm `MULTIFILE_PAIRS`, `MULTIFILE_METRICS`,
  thêm khóa `"multifile"` vào kết quả `summarize`; thêm tuỳ chọn `--arm-flags-json`
- Test: `ablation_matrix/tests/test_run_r1_ablation.py`
- Create: `docs/status/tv2_multifile_expansion_dev_2026-12-XX.md`

**Interfaces:**
- Consumes: các trường ở Task 2.
- Produces:
  - các cánh:
    - `"task_trace_hops3": ("overlay", {"max_hops": 3}, False)`;
    - `"task_trace_rt1_flags": ("overlay", {"use_component_dependents": True, "use_trace_component": True}, False)`.
      Không bật `use_variable_references`, vì graph build không có TSG nên không có cạnh đọc biến; cờ đó không làm gì;
    - `"task_trace_expand": ("overlay", {<giá trị chọn ở Step 6>}, False)`;
  - `MULTIFILE_PAIRS = (("task_trace_expand", "task_trace"),)`;
  - `MULTIFILE_METRICS = ("file_all_gold@10", "packed_all_gold_files_in_context")`;
  - `evaluate_task` ghi thêm `result["is_multi_file"] = bool(row["is_multi_file"])`. Hiện file kết quả task **chưa có**
    trường này. Cả manifest dev 28, manifest dev 50 lẫn manifest held-out do `prepare_manifest.py` tạo đều có trường
    này;
  - `summarize(out)["multifile"]`: giống cấu trúc `primary`, nhưng chỉ tính trên task có `is_multi_file`, với Holm
    riêng của họ này. Task cũ không có trường này thì bị bỏ khỏi họ, không đoán;
  - `--arm-flags-json PATH`: JSON `{arm: {field: value}}` gộp vào `arm_flags(args)`, dùng cho lưới.

- [ ] **Step 1: Viết test**

```python
def test_task_result_records_is_multi_file(...): ...   # evaluate_task với row is_multi_file=True: result["is_multi_file"] is True

def test_multifile_family_uses_only_multi_file_tasks(tmp_path):
    # 2 task nhiều file (expand hơn baseline 1.0) + 1 task một file (expand kém hơn 1.0)
    summary = run.summarize(_write_tasks(tmp_path, ...))
    cell = summary["multifile"]["task_trace_expand - task_trace"]["file_all_gold@10"]
    assert cell["mean_delta"] == 1.0 and "p_holm" in cell
    assert summary["multifile_family"]["size"] == 2

def test_arm_flags_json_merges_into_arm_flags(tmp_path): ...
```

Trước khi viết, kiểm `flat_metrics` đã có `file_all_gold@10` và `packed_all_gold_files_in_context` chưa. Nếu chưa, thêm
vào `METRICS` là đủ, vì `summarize_swelive.py` đã dùng hai metric này từ cùng `score_record`.

- [ ] **Step 2: Chạy test, thấy fail.** Run: `.venv/Scripts/python.exe -m pytest ablation_matrix/tests/test_run_r1_ablation.py -q`

- [ ] **Step 3: Cài đặt. Viết `_multifile` theo mẫu `_primary`; ô thiếu dữ liệu có p = 1.**

- [ ] **Step 4: Chạy test, thấy pass.** Cùng lệnh, kèm `ablation_matrix/tests/test_retrieval_variants.py` nếu có.

- [ ] **Step 5: Khai báo lưới (tối đa 6 cấu hình) vào báo cáo dev, trước khi chạy**

Lưới: `expansion_seeds` ∈ {3, 10} × `expansion_decay` ∈ {0.5, 0.8}, cùng `expansion_relations` lấy từ Task 1. Cộng
thêm 2 cấu hình có `expansion_boost_existing=True` (seeds 10, decay 0.5 và 0.8) nếu Task 1 chọn cách "thêm + cộng
điểm". Tổng tối đa 6.

- [ ] **Step 6: Chạy trong WSL**

- **Graph cache build ở Task 1 không dùng lại được**: Task 2–3 sửa `src/`, nên `builder_hash` (vân tay của
  `src`/`scripts`/`tests`) đổi và mọi khóa cache đều trượt.
- Vì vậy, tạo **một** bản sao mới `~/vgar-mf2` từ working tree sau Task 3. Mọi lượt của Step 6 chạy từ bản sao này và
  đều có `--cache-graphs`: lượt đầu build và ghi cache, các lượt sau đọc cache. `--arm-flags-json` nằm trong
  `ablation_matrix/`, ngoài vân tay, nên không làm trượt cache.
- Dev 50 cũng vậy: lượt đầu trên `~/rt1` build lại, có `--cache-graphs`.
- Mỗi cấu hình là một lượt trên 28 task dev:
  `run_r1_ablation.py ~/rtmf <manifest28> --out ~/rtmf/results/grid_<k> --arms task_trace,task_trace_expand --arm-flags-json grid_<k>.json --allow-fallback-counter`.
- Chọn cấu hình có `file_all_gold@10` trung bình cao nhất trên 28 task. Hoà thì chọn cấu hình có
  `packed_all_gold_files_in_context` cao hơn, rồi tới cấu hình ít seed hơn.
- Ghi giá trị đã chọn vào spec của cánh `task_trace_expand`.
- Chạy tiếp một lượt với các cánh `task_trace,task_trace_hops3,task_trace_rt1_flags,task_trace_expand` trên 28 task dev
  và trên dev 50 (`~/rt1`).

Expected: 28/28 và 50/50 SUCCEEDED.

- [ ] **Step 7: Viết báo cáo dev**

Gồm:
- bảng lưới;
- bảng 4 cánh trên 28 task;
- kiểm không hỏng trên nhóm một file của dev 50: `file_recall@5`, `function_mrr`, CI của hiệu không được toàn âm;
- `file_mrr` (rủi ro đẩy file đầu xuống).

Nếu kiểm không hỏng thất bại: dừng và báo người dùng.

- [ ] **Step 8: Đưa lệnh commit cho người dùng** (Task 2–4: `src/vgar/graph/retrieval.py`,
  `tests/test_retrieval_expansion.py`, `ablation_matrix/retrieval_variants.py`, `ablation_matrix/run_r1_ablation.py`,
  `ablation_matrix/tests/test_run_r1_ablation.py`, báo cáo dev).

### Task 5: Cập nhật bản nháp freeze R1

**Files:**
- Modify: `docs/protocol_freeze_r1_heldout.md` (mục 4 "Cấu hình (cánh)"; thêm mục họ kiểm định "nhiều file"; mục 2,
  ghi chú phải ghim lại `builder_hash` khi tag)

**Interfaces:**
- Consumes: cấu hình `task_trace_expand` đã chọn ở Task 4, `MULTIFILE_PAIRS`, `MULTIFILE_METRICS`.

- [ ] **Step 1: Thêm dòng `task_trace_expand` vào bảng cánh**, gồm cấu hình đầy đủ và `ranking_config_hash` tính bằng
  `ranking_config_hash(arm_config("task_trace_expand"))`.
- [ ] **Step 2: Thêm mục "Họ kiểm định nhiều file"**: 42 task held-out có ≥ 2 file nguồn, 1 cặp × 2 metric, bootstrap
  ghép cặp, Holm trong họ, tách khỏi họ chính 24 phép kiểm.
- [ ] **Step 3: Ghi chú ở mục 2** rằng `builder_hash 7af65aa5…` đã cũ và phải ghim lại trên commit tag, sau khi chạy lại
  dev trên commit đó.
- [ ] **Step 4: Báo người dùng.** Bản freeze vẫn là **bản nháp**: việc ký và tag do nhóm làm. Đưa lệnh commit
  `git add docs/protocol_freeze_r1_heldout.md`.

---

## Thứ tự và điểm dừng

Task 1 → **người dùng quyết** → Task 2 → Task 3 → Task 4 → (dừng nếu kiểm không hỏng thất bại) → Task 5.
