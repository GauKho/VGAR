# TV2 · Task nhiều file: file gold bị sót nằm ở đâu trên graph (08/12/2026)

> Brief `.superpowers/sdd/2026-12-08-multifile-expansion/task-1-brief.md` · plan `docs/superpowers/plans/2026-12-08-multifile-expansion.md` ·
> spec `docs/superpowers/specs/2026-12-08-multifile-expansion-design.md`.
> Mã: `spikes/multifile_diagnosis/` (`diagnose.py`, `test_diagnose.py`, `run_wsl.sh`). Kết quả thô nằm ngoài repo:
> `~/rtmf/results/diagnosis.json`, log `~/rtmf/results/diagnosis.log` và `~/rtmf/results/build_missing.log` (WSL).
> Mọi lệnh chạy trong WSL (Ubuntu), từ bản sao `~/vgar-mf` của cây nguồn đang dùng trong workspace (HEAD `5ddc6f3c`).

## 0. Tóm tắt

Mục tiêu: trước khi thêm bước mở rộng (expansion) cho retrieval, đo xem các file gold **không phải G1** của 28 task dev
nhiều file đang nằm cách file đã tìm được (G1) bao nhiêu bước trên graph, và chúng có phải ứng viên sẵn hay không.

| Câu hỏi | Kết quả |
|---|---|
| Chạy được không? | **28/28 task**, mỗi task ít nhất một dòng, không lỗi cache; 46 dòng = 46 file gold ngoài G1 (73 file gold, 2–6 file/task) |
| File sót cách G1 bao xa? | **41/42 dòng có G1 (97,6%)** nằm trong **1–2 bước**; tính cả 4 dòng không có G1 là **41/46 (89,1%)**. Trong 42 dòng có G1, không dòng nào không tới được G1 trong 3 bước |
| Bao nhiêu đã là ứng viên? | **35/46 (76%)** là ứng viên; **24/46 (52%)** nằm trong top 100. Trong 42 dòng có G1: 35 là ứng viên (83%), 24 top 100 (57%) |
| Có nên làm expansion? | **Có.** Cổng quyết định: 97,6% ≥ 30% → không dừng; 35/41 dòng gần G1 đã là ứng viên (85%) → chọn **"thêm + cộng điểm"** (`expansion_boost_existing=True`) |
| Quan hệ nên mở rộng | Họ call: **`CALLS`, `CALLERS`, `MAY_CALL`, `MAY_CALLED_BY`** — 25/30 đường 1 bước (83%). Thêm `IMPORTS`/`IMPORTED_BY`/`SUBCLASS` chỉ phủ thêm 5/30 |

## 1. Cách đo

**Dữ liệu.** Manifest `~/rtmf/data/manifests/verified-c104f840cc67-dev-28.json`, split `dev`, 28 task nhiều file
trên 7 repo (astropy 2, django 13, matplotlib 1, xarray 3, pylint 3, sphinx 3, sympy 3). Tổng **73 file gold**,
trung bình 2,6 file/task; `extract_gold` cho đúng `rows + 1` file với mọi task có G1 và `rows` file với task không có
G1 (không lệch task nào).

**Cấu hình.** Đúng cấu hình R1 mặc định của `run_r1_ablation.py`: chỉ cánh `task_trace`, ngân sách 12.000 token,
`--allow-fallback-counter`; mọi layer tuỳ chọn tắt (TSG/Joern/Jarvis), không truyền `--scip-entry`/`--lsp-entry` nên
graph là graph Python tĩnh; `source_fingerprint(~/vgar-mf)` =
`sha256:a839215470ddc3fbd10a9fbf56d420456af18ca99096b1c9f4b154d030d971cc`. Graph lấy từ cache
`~/rtmf/data/graphs/` (11 GB, 28/28 cặp `.json` + `.meta.json`); cache thiếu/không khớp thì spike dừng, **không build
lại**. Cache được điền bằng cờ `--cache-graphs` mới thêm vào `run_r1_ablation.py` (9 graph đã có từ lượt baseline,
19 graph còn thiếu được dựng trong 17 phút; lượt chẩn đoán 32 phút).

**Các bước dựng** giống hệt `evaluate_task` (`ablation_matrix/run_r1_ablation.py:179-195`):
`read_repository_sources(..., network=False)` → `extract_python_tree` → `load_or_build_graph(..., layers=run_layers(args))`
→ `CorpusIndex(sources)` → `variant_outputs(..., arms=("task_trace",), sources=sources)`. Chỉ đọc
`outputs["task_trace"]["candidates"]` và `"anchors"`, nên danh sách ứng viên trùng với lượt baseline (đã đối chiếu
top 10 của `pylint-dev__pylint-4551`).

**Định nghĩa.**

- **G1** = file gold có thứ hạng tốt nhất trong **toàn bộ** danh sách ứng viên (không chỉ top 100); `None` nếu không
  file gold nào là ứng viên. Mỗi file gold khác G1 là một dòng.
- **hops** = số cạnh ít nhất trên `GraphContextRetriever.adjacency` (đã có cả hai chiều của mỗi cạnh; `Component`
  không nằm trong `_RETRIEVABLE` nên không có đường tắt File → Component → File). BFS dừng ở node đích đầu tiên;
  `hops_from_g1` đo từ mọi node của G1 tới mọi node của file gold, `hops_from_anchors` đo từ các anchor của task.
- `relations_from_*` là tên các cạnh trên một đường đi ngắn nhất (theo hướng đã lưu trong `adjacency`, nên có cả
  `CALLS`/`CALLERS`, `MAY_CALL`/`MAY_CALLED_BY`).
- `same_component` = hai file cùng một `Component` của graph; `same_dir` = cùng thư mục.

**Kết quả chạy.** 28/28 task, 46 dòng, 1 task không có G1 (`pylint-dev__pylint-4551`). Test của spike: `2 passed`
(`.venv/Scripts/python.exe -m pytest spikes/multifile_diagnosis/test_diagnose.py -q`), `ruff check` sạch.

## 2. Kết quả

### (a) File bị sót: có là ứng viên không, thứ hạng bao nhiêu

"Không phải ứng viên" = file gold không xuất hiện trong danh sách ứng viên của `task_trace`; "hạng" là vị trí trong
toàn bộ danh sách ứng viên (1 = tốt nhất).

| Nhóm | Số file | Tỉ lệ /46 |
|---|---:|---:|
| hạng 1–10 | 11 | 24% |
| hạng 11–100 | 13 | 28% |
| hạng >100 | 11 | 24% |
| không phải ứng viên | 11 | 24% |
| **Tổng** | **46** | **100%** |

Trong top 100 có **24/46 (52%)**. Trong 42 dòng có G1: 11 hạng 1–10, 13 hạng 11–100, 11 hạng >100, **7 không phải
ứng viên** — tức 35/42 (83%) đã là ứng viên nhưng **24/42 (57%) nằm ngoài top 10** và **18/42 (43%) nằm ngoài top
100** (11 trong số đó vẫn là ứng viên, chỉ thứ hạng thấp).

Điểm đáng chú ý: **7 file không phải ứng viên nhưng có G1**, và 6 trong 7 file đó chỉ cách G1 **1–2 bước**
(`sympy/assumptions/ask_generated.py`, `sympy/core/assumptions.py`, `pylint/constants.py`,
`pylint/config/argument.py`, `pylint/config/utils.py`, `pylint/lint/base_options.py`); file còn lại
(`sympy/printing/tree.py`) cách 3 bước. Đây chính là nhóm expansion có thể đưa vào mà retrieval hiện bỏ sót hoàn toàn.

### (b) Phân bố số bước từ G1 và từ anchors

| Số bước | Từ G1 (42 dòng có G1) | Từ anchors (46 dòng) |
|---|---:|---:|
| 0 | 0 | 15 |
| 1 | 30 | 14 |
| 2 | 11 | 8 |
| 3 | 1 | 5 |
| không tới trong 3 bước | — | 4 |
| không có G1 | 4 | — |
| **Tổng** | **46** | **46** |

- Từ G1: **30 dòng 1 bước**, 11 dòng 2 bước, 1 dòng 3 bước, **không dòng nào không tới** trong 3 bước.
- Từ anchors: 15 dòng 0 bước (anchor đã nằm ngay trong file bị sót), 14 dòng 1 bước, 8 dòng 2 bước, 5 dòng 3 bước;
  4 dòng của `pylint-dev__pylint-4551` không tới được anchor nào trong 3 bước.
- Việc 15 dòng có anchor 0 bước (anchor nằm ngay trong file bị sót) cho thấy anchor không hề "thiếu"; các dòng này
  đều đã là ứng viên, chỉ là nhiều dòng bị xếp hạng thấp (19–83). Ngược lại, **7 dòng không phải ứng viên đều có anchor
  cách 2–3 bước**. Nói cách khác: anchor đúng file không bảo đảm thứ hạng tốt, còn file mà anchor không chạm tới là
  đúng nhóm cần expansion từ kết quả/anchor.

### (c) Tần suất quan hệ trên đường đi ngắn nhất

| Quan hệ | 1 bước từ G1 | Mọi bước từ G1 | 1 bước từ anchors | Mọi bước từ anchors |
|---|---:|---:|---:|---:|
| `MAY_CALL` | 8 | 15 | 0 | 5 |
| `MAY_CALLED_BY` | 6 | 14 | 9 | 13 |
| `CALLS` | 6 | 8 | 0 | 2 |
| `CALLERS` | 5 | 7 | 4 | 7 |
| `SUBCLASS` | 2 | 4 | 1 | 1 |
| `IMPORTS` | 2 | 3 | 0 | 3 |
| `IMPORTED_BY` | 1 | 2 | 0 | 4 |
| `INHERITS` | 0 | 2 | 0 | 1 |
| `CONTAINED_BY` | 0 | 0 | 0 | 6 |
| `CONTAINS` | 0 | 0 | 0 | 3 |
| **Tổng lượt** | **30** | **55** | **14** | **45** |

Họ call (`CALLS`, `CALLERS`, `MAY_CALL`, `MAY_CALLED_BY`) chiếm **25/30 đường 1 bước từ G1 (83%)** và 13/14 đường
1 bước từ anchors (93%). Import và kế thừa chỉ là phần nhỏ. `CONTAINS`/`CONTAINED_BY` xuất hiện ở đường từ anchors
nhưng không xuất hiện trên đường 1 bước từ G1.

### (d) Cùng component / cùng thư mục với G1

| Tiêu chí | Số dòng | Tỉ lệ /42 dòng có G1 |
|---|---:|---:|
| cùng component | 16 | 38% |
| cùng thư mục | 16 | 38% |
| một trong hai | 16 | 38% |

Trong dữ liệu này hai tiêu chí cho kết quả trùng nhau (16 dòng, cùng tập file). **26/42 dòng (62%) nằm khác thư mục
và khác component với G1**, nên mở rộng chỉ theo "file cùng thư mục/cùng component" sẽ bỏ sót phần lớn; phần giá trị
nằm ở cạnh quan hệ giữa symbol.

### Theo repo

| Repo | Task | File sót | Ứng viên | Top 100 | ≤2 bước từ G1 | Không có G1 |
|---|---:|---:|---:|---:|---:|---:|
| astropy | 2 | 3 | 3 | 2 | 3 | 0 |
| django | 13 | 18 | 18 | 14 | 18 | 0 |
| matplotlib | 1 | 2 | 2 | 2 | 2 | 0 |
| pydata (xarray) | 3 | 3 | 3 | 3 | 3 | 0 |
| pylint-dev | 3 | 8 | 0 | 0 | 4 | 4 |
| sphinx-doc | 3 | 4 | 4 | 2 | 4 | 0 |
| sympy | 3 | 8 | 5 | 1 | 7 | 0 |
| **Tổng** | **28** | **46** | **35** | **24** | **41** | **4** |

Toàn bộ 4 dòng "không có G1" đến từ một task (`pylint-dev__pylint-4551`); 7 file không phải ứng viên còn lại đến từ
sympy (3) và pylint (4). Django là repo sạch nhất: 18/18 file là ứng viên, 14/18 trong top 100, 18/18 trong 2 bước.

## 3. Cổng quyết định

| Điều kiện | Số liệu | Kết luận |
|---|---|---|
| Dưới 30% file nằm trong 1–2 bước từ G1 → dừng | **41/42 = 97,6%** (toàn bộ 46 dòng: 41/46 = 89,1%) | **Không dừng**; expansion là hướng đúng |
| Phần lớn file gần G1 đã là ứng viên → "thêm + cộng điểm" | **35/41 = 85,4%** (toàn bộ: 35/46 = 76,1%) | **"Thêm + cộng điểm"**: `use_result_expansion=True`, `expansion_boost_existing=True` |
| Phần lớn chưa là ứng viên → "chỉ thêm" | không xảy ra (chỉ 11/46 = 24% chưa là ứng viên) | — |

Đọc kèm: 31/42 dòng có G1 nằm ngoài top 10 (trong đó 24 vẫn là ứng viên) và 18/42 nằm ngoài top 100, nên "cộng
điểm" có ý nghĩa ngay cả với file đã là ứng viên; 6 file chưa là ứng viên nhưng cách G1 1–2 bước là phần "chỉ thêm" mà
expansion phải cứu. Riêng `pylint-dev__pylint-4551` không có G1 và anchor không tới được trong 3 bước — expansion từ
kết quả hiện tại không thể cứu task này; cần xử lý ở khâu grounding/anchor, không phải khâu mở rộng.

## 4. Đề xuất `expansion_relations`

Đường 1 bước từ G1 bị chi phối bởi họ call, nên tập lõi:

```python
expansion_relations = ("CALLS", "CALLERS", "MAY_CALL", "MAY_CALLED_BY")
```

Tập này phủ 25/30 đường 1 bước (83%). Nếu muốn phủ thêm import và kế thừa (5/30 còn lại), mở rộng thành:

```python
expansion_relations = ("CALLS", "CALLERS", "MAY_CALL", "MAY_CALLED_BY", "IMPORTS", "IMPORTED_BY", "SUBCLASS")
```

Khuyến nghị cho lượt đo đầu tiên của Task 3: dùng **tập lõi 4 quan hệ** để giữ độ chính xác, rồi đo thêm biến thể
"đầy đủ" nếu kết quả lõi tốt. Lý do: 5/30 đường còn lại chỉ thêm ~17% độ phủ nhưng `IMPORTS`/`IMPORTED_BY` dễ kéo
theo nhiều file cùng package, làm loãng top-N. Từ anchors, tín hiệu cũng nhất quán: `MAY_CALLED_BY` (9) + `CALLERS`
(4) chiếm 13/14 đường 1 bước.

## 5. Hạn chế

- Đây là đo **khoảng cách trên graph**, không chứng minh quan hệ nhân quả: 1 bước nghĩa là "có cạnh trực tiếp", không
  chắc file đó cần sửa cùng. Kết quả Task 3 (đo R1 thật) mới quyết định.
- G1 là proxy cho "seed tốt nhất retrieval đã tìm được"; trong Task 3 seed sẽ là top-N ứng viên, nên độ phủ kỳ vọng
  không thấp hơn con số 89–98% ở trên, nhưng thứ hạng cuối cùng còn phụ thuộc decay và boost.
- `hops_from_anchors = 0` (15 dòng) nghĩa là anchor đã nằm trong file bị sót; đây là tín hiệu cho boost ở những dòng
  còn thứ hạng thấp, nhưng báo cáo này chưa đo trực tiếp việc dùng anchor làm seed.
- Một task (`pylint-dev__pylint-4551`) không có file gold nào là ứng viên và anchor không tới trong 3 bước; đây là
  giới hạn của retrieval hiện tại, không phải của expansion.

## Phụ lục A · Từng dòng chẩn đoán (46 dòng)

| # | Task | File gold bị sót | G1 | Hạng | Top 100 | G1 hops | Quan hệ từ G1 | Anchor hops | Cùng component | Cùng thư mục |
|---:|---|---|---|---:|---|---:|---|---:|---|---|
| 1 | `astropy__astropy-13398` | `astropy/coordinates/builtin_frames/__init__.py` | `astropy/coordinates/builtin_frames/intermediate_rotation_transforms.py` | 312 | — | 2 | IMPORTS, IMPORTED_BY | 2 | ✓ | ✓ |
| 2 | `astropy__astropy-13398` | `astropy/coordinates/builtin_frames/itrs.py` | `astropy/coordinates/builtin_frames/intermediate_rotation_transforms.py` | 8 | ✓ | 1 | CALLS | 0 | ✓ | ✓ |
| 3 | `django__django-11138` | `django/db/backends/oracle/operations.py` | `django/db/backends/mysql/operations.py` | 64 | ✓ | 1 | MAY_CALL | 1 | — | — |
| 4 | `django__django-11138` | `django/db/backends/sqlite3/base.py` | `django/db/backends/mysql/operations.py` | 43 | ✓ | 2 | CALLS, CALLERS | 0 | — | — |
| 5 | `django__django-11138` | `django/db/backends/sqlite3/operations.py` | `django/db/backends/mysql/operations.py` | 62 | ✓ | 1 | MAY_CALL | 1 | — | — |
| 6 | `matplotlib__matplotlib-14623` | `lib/matplotlib/ticker.py` | `lib/matplotlib/axes/_base.py` | 58 | ✓ | 1 | MAY_CALL | 1 | — | — |
| 7 | `matplotlib__matplotlib-14623` | `lib/mpl_toolkits/mplot3d/axes3d.py` | `lib/matplotlib/axes/_base.py` | 7 | ✓ | 1 | MAY_CALL | 0 | — | — |
| 8 | `pydata__xarray-3305` | `xarray/core/variable.py` | `xarray/core/dataset.py` | 5 | ✓ | 1 | MAY_CALL | 0 | ✓ | ✓ |
| 9 | `pylint-dev__pylint-4551` | `pylint/pyreverse/diagrams.py` | — | — | — | — | — | — | — | — |
| 10 | `pylint-dev__pylint-4551` | `pylint/pyreverse/inspector.py` | — | — | — | — | — | — | — | — |
| 11 | `pylint-dev__pylint-4551` | `pylint/pyreverse/utils.py` | — | — | — | — | — | — | — | — |
| 12 | `pylint-dev__pylint-4551` | `pylint/pyreverse/writer.py` | — | — | — | — | — | — | — | — |
| 13 | `sphinx-doc__sphinx-10673` | `sphinx/environment/adapters/toctree.py` | `sphinx/directives/other.py` | 2 | ✓ | 2 | MAY_CALL, MAY_CALLED_BY | 0 | — | — |
| 14 | `sphinx-doc__sphinx-10673` | `sphinx/environment/collectors/toctree.py` | `sphinx/directives/other.py` | 313 | — | 2 | MAY_CALL, MAY_CALLED_BY | 1 | — | — |
| 15 | `sympy__sympy-16597` | `sympy/assumptions/ask_generated.py` | `sympy/assumptions/ask.py` | — | — | 1 | CALLS | 3 | ✓ | ✓ |
| 16 | `sympy__sympy-16597` | `sympy/core/assumptions.py` | `sympy/assumptions/ask.py` | — | — | 2 | MAY_CALL, MAY_CALLED_BY | 2 | — | — |
| 17 | `sympy__sympy-16597` | `sympy/core/power.py` | `sympy/assumptions/ask.py` | 270 | — | 1 | MAY_CALLED_BY | 1 | — | — |
| 18 | `sympy__sympy-16597` | `sympy/printing/tree.py` | `sympy/assumptions/ask.py` | — | — | 3 | CALLERS, MAY_CALL, MAY_CALLED_BY | 2 | — | — |
| 19 | `sympy__sympy-16597` | `sympy/tensor/indexed.py` | `sympy/assumptions/ask.py` | 110 | — | 2 | MAY_CALL, MAY_CALLED_BY | 1 | — | — |
| 20 | `astropy__astropy-8707` | `astropy/io/fits/card.py` | `astropy/io/fits/header.py` | 4 | ✓ | 1 | CALLS | 0 | ✓ | ✓ |
| 21 | `django__django-11734` | `django/db/models/fields/__init__.py` | `django/db/models/sql/query.py` | 57 | ✓ | 1 | MAY_CALL | 2 | — | — |
| 22 | `django__django-11734` | `django/db/models/fields/related_lookups.py` | `django/db/models/sql/query.py` | 1214 | — | 1 | MAY_CALLED_BY | 2 | — | — |
| 23 | `pydata__xarray-3993` | `xarray/core/dataarray.py` | `xarray/core/dataset.py` | 3 | ✓ | 1 | CALLERS | 0 | ✓ | ✓ |
| 24 | `pylint-dev__pylint-4604` | `pylint/constants.py` | `pylint/checkers/variables.py` | — | — | 1 | IMPORTS | 3 | — | — |
| 25 | `sphinx-doc__sphinx-8120` | `sphinx/application.py` | `sphinx/locale/__init__.py` | 20 | ✓ | 1 | MAY_CALLED_BY | 0 | — | — |
| 26 | `sympy__sympy-17318` | `sympy/simplify/radsimp.py` | `sympy/simplify/sqrtdenest.py` | 3 | ✓ | 1 | CALLERS | 0 | ✓ | ✓ |
| 27 | `django__django-11885` | `django/contrib/admin/utils.py` | `django/db/models/deletion.py` | 2 | ✓ | 1 | SUBCLASS | 1 | — | — |
| 28 | `pydata__xarray-6992` | `xarray/core/indexes.py` | `xarray/core/dataset.py` | 24 | ✓ | 1 | CALLS | 0 | ✓ | ✓ |
| 29 | `pylint-dev__pylint-6386` | `pylint/config/argument.py` | `pylint/config/arguments_manager.py` | — | — | 1 | IMPORTS | 3 | ✓ | ✓ |
| 30 | `pylint-dev__pylint-6386` | `pylint/config/utils.py` | `pylint/config/arguments_manager.py` | — | — | 1 | CALLS | 3 | ✓ | ✓ |
| 31 | `pylint-dev__pylint-6386` | `pylint/lint/base_options.py` | `pylint/config/arguments_manager.py` | — | — | 2 | MAY_CALLED_BY, CALLS | 3 | — | — |
| 32 | `sphinx-doc__sphinx-8548` | `sphinx/ext/autodoc/importer.py` | `sphinx/ext/autodoc/__init__.py` | 211 | — | 1 | CALLS | 2 | ✓ | ✓ |
| 33 | `sympy__sympy-20438` | `sympy/sets/handlers/comparison.py` | `sympy/core/relational.py` | 186 | — | 1 | CALLERS | 2 | — | — |
| 34 | `sympy__sympy-20438` | `sympy/sets/handlers/issubset.py` | `sympy/core/relational.py` | 775 | — | 1 | IMPORTED_BY | 1 | — | — |
| 35 | `django__django-12155` | `django/contrib/admindocs/views.py` | `django/contrib/admindocs/utils.py` | 3 | ✓ | 1 | CALLERS | 1 | ✓ | ✓ |
| 36 | `django__django-12325` | `django/db/models/base.py` | `django/db/models/options.py` | 77 | ✓ | 1 | CALLERS | 1 | ✓ | ✓ |
| 37 | `django__django-12741` | `django/core/management/commands/flush.py` | `django/db/backends/base/operations.py` | 6 | ✓ | 1 | MAY_CALLED_BY | 1 | — | — |
| 38 | `django__django-13195` | `django/contrib/messages/storage/cookie.py` | `django/http/response.py` | 106 | — | 1 | MAY_CALLED_BY | 1 | — | — |
| 39 | `django__django-13195` | `django/contrib/sessions/middleware.py` | `django/http/response.py` | 107 | — | 1 | MAY_CALLED_BY | 1 | — | — |
| 40 | `django__django-13212` | `django/core/validators.py` | `django/forms/fields.py` | 31 | ✓ | 1 | MAY_CALL | 1 | — | — |
| 41 | `django__django-13344` | `django/contrib/sessions/middleware.py` | `django/middleware/security.py` | 19 | ✓ | 2 | INHERITS, SUBCLASS | 0 | — | — |
| 42 | `django__django-13344` | `django/middleware/cache.py` | `django/middleware/security.py` | 38 | ✓ | 2 | INHERITS, SUBCLASS | 0 | ✓ | ✓ |
| 43 | `django__django-13512` | `django/forms/fields.py` | `django/contrib/admin/utils.py` | 553 | — | 2 | MAY_CALL, MAY_CALLED_BY | 2 | — | — |
| 44 | `django__django-14631` | `django/forms/forms.py` | `django/forms/boundfield.py` | 3 | ✓ | 1 | MAY_CALL | 0 | ✓ | ✓ |
| 45 | `django__django-16560` | `django/contrib/postgres/constraints.py` | `django/db/models/constraints.py` | 80 | ✓ | 1 | SUBCLASS | 0 | — | — |
| 46 | `django__django-16938` | `django/core/serializers/xml_serializer.py` | `django/core/serializers/python.py` | 83 | ✓ | 2 | MAY_CALL, MAY_CALLED_BY | 0 | ✓ | ✓ |

## Phụ lục B · Lệnh chạy

```bash
# Chẩn đoán 28 task (chạy từ bản sao ~/vgar-mf để builder_hash khớp cache):
cd ~/vgar-mf
bash spikes/multifile_diagnosis/run_wsl.sh \
  ~/rtmf/data/manifests/verified-c104f840cc67-dev-28.json \
  ~/rtmf/results/diagnosis.json
# run_wsl.sh: PYTHONPATH=src ~/.vgar-wsl/bin/python spikes/multifile_diagnosis/diagnose.py \
#             ~/rtmf <manifest> ~/rtmf/results/diagnosis.json
```

Graph cache được điền bằng một script tạm (không nằm trong deliverable) gọi `diagnose._ensure_tree`,
`diagnose.cache_identity` và `runner.load_or_build_graph(..., cache=True, builder_hash=..., layers=...)` cho từng task
còn thiếu, với `builder_hash` của `~/vgar-mf`; log ở `~/rtmf/results/build_missing.log`.
