# I1 (RQ3): impact có / không có Layer 3 dataflow, 03/12/2026

Mục đích: lấy số đo cho tiêu chí "precision improves" của Milestone 5 (proposal §14) ở phần impact, để quyết định có
đưa Layer 3 (Joern `G_code` + cờ `narrow_with_dataflow`) vào demo MCP hay không.

## Cách chạy

- Script: `scripts/measure_patch_impact.py`, gọi qua `spikes/i1_dataflow/run_i1.sh` (WSL, venv `~/vgar/.venv`, code
  của working tree hiện tại). So sánh từng task: `spikes/i1_dataflow/compare_i1.py`.
- Dữ liệu: manifest `configs/m1/w10_dev_manifest.json` (50 task dev). Chỉ **23 task có task input**
  (`configs/m3/w10_dev/tasks`), 27 task còn lại `EXCLUDED`. Checkout ở `~/w10/repositories`, HEAD đúng `base_commit`.
- Patch đem phân tích là patch gold. Graph build trên cả checkout, có test. SCIP và LSP tắt, giống guide 15/11.
- Ba cấu hình (guide `layers_in_build_measurement_guide.md` §2):

| Cấu hình | Layer | Cờ impact |
|---|---|---|
| baseline | không | không |
| A | tree-sitter-graph | `follow_variable_readers` |
| AB | tree-sitter-graph + Joern | `follow_variable_readers` + `narrow_with_dataflow` |

- Joern `ready` 23/23 task ở AB; TSG `ready` 23/23 (3 task có 1 file lỗi). Kết quả lưu ở `~/rt1/results/i1/{baseline,A,AB}`.

## Kết quả tổng (giống hệt nhau ở cả ba cấu hình)

| Phương pháp | Task có F2P đo được | F2P | Recall F2P trong vùng | Trung vị số test trong vùng | Trung vị số node trong vùng |
|---|---|---|---|---|---|
| Chỉ dùng diff (file trong diff + test cùng tên) | 9 | 44/84 | **29,5%** (macro 44,4%) | 13 | 14 |
| Graph impact (`analyze_patch_impact`) | 9 | 44/84 | **2,3%** (macro 11,1%) | 0 | 21 |

14/23 task không có F2P nào có sẵn ở baseline: test F2P do `test_patch` thêm vào nên không phương pháp nào thấy được.

## Theo từng task: cờ có làm đổi vùng impact không

17/23 task có vùng impact giống hệt nhau ở cả ba cấu hình.

| Thay đổi | Task | Vùng impact (node) | F2P chạm được |
|---|---|---|---|
| Cờ A làm vùng **lớn hơn** | flask-5014 (63 → 67), sklearn-10297 (104 → 105), matplotlib-20488 (8 → 12), requests-1766 (9 → 10), matplotlib-20676 (5 → 8) | +1 tới +4 node | không đổi (0) |
| Cờ B làm vùng **nhỏ hơn** (AB so với A) | **chỉ xarray-3993** (108 → 100) | −8 node | không đổi (0) |

## Kết luận

1. **Cờ B (dataflow của Layer 3) gần như không có tác dụng:** chỉ thu hẹp vùng impact ở 1/23 task (−8 node), không
   đổi F2P. Theo tiêu chí của guide ("vùng impact nhỏ đi mà tỉ lệ chạm F2P không giảm"), B không sai nhưng cũng
   không giúp được gì đáng kể. Cái giá vẫn còn: phải có Docker, build chậm hơn, mất incremental. **Giữ Layer 3 tắt
   trong demo** là quyết định có số đo cho cả retrieval (R1 16/11) và impact (lần đo này).
2. **Cờ A** làm vùng impact lớn thêm 1–4 node ở 5/23 task mà không chạm thêm F2P nào: cũng không có lợi trên tập này.
3. **Phát hiện chính (không liên quan Layer 3):** graph impact gần như **không chạm tới test**. Trung vị 0 test trong
   vùng, recall F2P 2,3%, thấp hơn nhiều so với cách chỉ dùng diff (29,5%). Đã kiểm và loại một giả thuyết: test có
   trong graph (graph build trên cả checkout, F2P tìm thấy 44/84). Nguyên nhân còn mở: cách đi ngược từ hàm bị sửa
   qua `CALLS`/`TESTS` (giới hạn 2 hop, `min_confidence` 0,6, 200 node) không tới được hàm test. Có thể do lời gọi từ
   test qua instance/fixture bị giải với confidence thấp khi SCIP/LSP tắt. Đây là phần đáng làm tiếp cho RQ3, vì
   `run_relevant_tests` của demo cũng dựa vào vùng này (trên CineHub nó báo NOT_RUN 4/5 lần).

## Giới hạn

- 23 task, trong đó chỉ 9 task có F2P đo được; một lần chạy.
- SCIP/LSP tắt, khác cấu hình demo hiện tại (SCIP mặc định). Chưa đo lại baseline với SCIP.
- Chưa tách riêng tác dụng của Joern khi không bật cờ B. Theo code, `G_code` chỉ được impact dùng khi bật B.

## Bổ sung 03/12: vì sao graph impact không chạm test F2P (spike `spikes/impact_reach/diagnose.py`)

Với 9 task có F2P đo được, spike dựng lại graph baseline, rồi với mỗi test F2P tìm đường gọi từ test tới node bị sửa
(đi ngược qua `CALLS`, `TESTS`, `MAY_CALL`, mọi confidence, tối đa 4 hop). Output: `spikes/impact_reach/results_2026-12-03.txt`.
Spike chỉ đi qua cạnh gọi: astropy-13033 được I1 chạm qua `INHERITS` → class con → lời gọi constructor, nên spike báo "không tới".

| Nguyên nhân | Task (số F2P) | Tổng | Sửa được bằng quy tắc graph? |
|---|---|---|---|
| Đường gọi có, nhưng qua `MAY_CALL` (walk không đi theo) | django-10973 (4: test → `_run_it` → `runshell_db` qua MAY_CALL 0,5), xarray-3993 (1: MAY_CALL 0,3), pylint-4604 (1) | 6 | có |
| Node bị sửa là `__new__`/`__init__`, còn lời gọi `Permutation(...)` trỏ vào node Class; walk từ method không lấy caller của class | sympy-12481 (1) | 1 | có |
| Thay đổi không nằm trong symbol nào (0 seed) | django-10914 (1) | 1 | không |
| Không có đường gọi tĩnh: test chạy qua CLI/plugin (`testdir.runpytest`), visitor của checker (`astroid.parse` → linter), HTTP session, pipeline vẽ, gọi trên instance không giải được | pytest-7205 (3), pylint-4604 (19), requests-1766 (5), matplotlib-20488 (1), astropy-13033 (1) | 29 | không, bằng call graph |

Ba giới hạn bị nghi trước đây (`min_confidence` 0,6, 2 hop, trần 200 node) **không phải nguyên nhân**: mọi vùng đều
`COMPLETE`, và không đường nào chỉ thiếu vì cạnh `CALLS` confidence thấp. Cách chỉ dùng diff thắng nhờ quy ước đặt
tên (`test_setuponly.py` ↔ `setuponly.py`), không nhờ phân tích lời gọi.

## Đo lại sau hướng B (03/12, `~/rt1/results/i1_b/baseline`)

Code: spec `docs/superpowers/specs/2026-12-03-impact-reaches-tests-design.md` (đi theo `MAY_CALL`, constructor qua
class, `NAMED_TEST`). Cùng manifest và checkout: 23 task OK, 27 bị loại. Cột "chỉ dùng diff" giống hệt lần trước.

| Phương pháp | F2P đo được | Recall F2P trong vùng | Trung vị số test trong vùng | Trung vị số node trong vùng |
|---|---|---|---|---|
| Chỉ dùng diff | 44/84 | 29,5% (macro 44,4%) | 13 | 14 |
| Graph impact, trước | 44/84 | 2,3% (macro 11,1%) | 0 | 21 |
| **Graph impact, sau** | 44/84 | **43,2%** (macro 67,2%) | 21 | 87 |

Theo task (F2P chạm được trước → sau): pytest-7205 0 → 9, django-10973 0 → 4, xarray-3993 0 → 2,
matplotlib-20488 0 → 1, sympy-12481 0 → 1, pylint-4604 0 → 1, astropy-13033 1 → 1. Còn trượt: pylint-4604 (19,
test chạy qua linter và đặt tên `unittest_variables.py`), requests-1766 (5, file test `test_requests.py` không trùng
tên `auth.py`), django-10914 (1, không có seed, test đặt tên `tests.py`).

Cái giá: vùng impact lớn hơn (trung vị 21 → 87 node, trung bình 54 → 92), phần lớn là test theo tên file. Số task
`PARTIAL` từ 2 lên 4 (astropy-13033 và xarray-3993 chạm trần 200 node; F2P của cả hai vẫn chạm được, vì test theo
tên chỉ bị cắt sau node tới được qua lời gọi). Recall file test của `test_patch`: 56,2%, cách chỉ dùng diff được 40,6%.

Kết luận: graph impact giờ chạm nhiều F2P hơn cách chỉ dùng diff (43,2% so với 29,5%). Phần thêm so với diff đến từ
`MAY_CALL` và constructor (django, xarray, sympy, pylint 1). Giới hạn: 9 task có F2P, một lần chạy; vùng lớn hơn
nghĩa là `run_relevant_tests` chạy nhiều test hơn (giới hạn `limit` 50 của `select_related_tests` vẫn áp dụng).
