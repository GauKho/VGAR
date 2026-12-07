# TV2 · SWE-bench-Live giai đoạn 1: kết quả (07/12/2026)

> Spec `docs/superpowers/specs/2026-12-06-swelive-500-evaluation-design.md` (đã duyệt 06/12, đăng ký trước), plan
> `docs/superpowers/plans/2026-12-06-swelive-evaluation.md`, hướng dẫn chạy `docs/status/tv2_swelive_runs_2026-12-06.md`.
> Kết quả thô: `D:\kltn\swe-live\eval\results\stage1\` (`tasks/*.json`, `summary.json`, `summary.md`, `build_time.csv`,
> `stage1.log`).

## 1. Đăng ký trước và điều kiện chạy

| Mục | Giá trị |
|---|---|
| Dữ liệu | SWE-bench-Live `verified`, revision `babb27e45e072219195db7a744bbf0d3c1a36e56` |
| Manifest | `swelive-babb27e45e07-stage1-185.json` (`sha256:4fc0c3c0…`): 157 task nhiều file + 28 task một file (mẫu `sample50`), 81 repo |
| Commit | `f0b2a95e`, `builder_hash sha256:5e6c962a…` (một hash duy nhất cho cả 185 task) |
| Cấu hình | Cấu hình server: TSG + SCIP, LSP chỉ dự phòng khi SCIP lỗi; cánh `task_trace` = `RetrievalConfig()`; ngân sách 4000 (chính) và 12.000 (phụ); SCIP 600 s, LSP 30 s / 200 request; giới hạn 3600 s mỗi task |
| Công cụ | tree-sitter-graph 0.12.0, scip-python 0.6.6, pyright (langserver) từ `~/vgar-tools`, Python `~/.vgar-wsl` |
| Máy | WSL Ubuntu, RAM 11 GB; chạy tuần tự, ngày 06/12 09:00 → 18:00 UTC (8,8 giờ) |

Không chỉnh tham số nào sau khi thấy số liệu Live. Pilot (8 task, commit `2e91a404`) cho thấy LSP vẫn chạy chồng lên SCIP
khi SCIP đã chạy được, trái spec §5.1. Lỗi này đã được sửa để runner khớp cấu hình server (`served_layers`, commit
`f0b2a95e`). Số pilot bị bỏ, và 8 task pilot được chạy lại trong giai đoạn 1.

## 2. Độ bền

| | Số task |
|---|---|
| Chạy được | **183 / 185** |
| Lỗi do thuật toán (độ bền) | 1: `Azure__azure-sdk-for-python-40487`, `TimeoutExpired` |
| Lỗi do hạ tầng | 1: `meta-llama__llama-stack-1105`, `Archive root does not match` |
| SCIP chạy được | 168 |
| SCIP lỗi, LSP dự phòng chạy được | 15 (11 SCIP bị dừng với mã −6, 2 vượt 600 s, 2 thoát với mã 1) |
| Không có resolver | 0 |
| TSG chạy được | 183 / 183 |
| Issue có ít nhất một anchor | 183 / 183 |

- **Azure SDK:** monorepo gồm 44.981 file `.py`, 696 MB. TSG chạy tuần tự, mỗi file một tiến trình
  (`builder.py:1680`), nên sau 3600 s graph vẫn chưa build xong. RAM cao nhất 6,4 GB. Đây là giới hạn thật của bản
  build full; hướng cải tiến là chạy TSG song song.
- **15 task SCIP lỗi** (LSP dự phòng chạy thay, cả 15 task vẫn SUCCEEDED). Tôi chạy lại một task cho mỗi kiểu lỗi
  ngày 07/12 để đọc `stderr.log`:
  - −6, 11 task (keras ×6, python-control ×5): Node hết heap ở giới hạn `--max-old-space-size=6144`
    (`FATAL ERROR: … JavaScript heap out of memory`). Repo nhỏ (131 file trong dự án của python-control) nhưng
    pyright phân tích cả các thư viện phụ thuộc, nên RSS vẫn lên khoảng 6,7 GB.
  - Mã 1, 2 task (Cirq, sympy): `RangeError: Maximum call stack size exceeded` trong bộ suy luận kiểu của pyright
    (`protocols.ts` / `typeEvaluator.ts`), dù đã chạy với `--stack-size=16000`. Đây là lỗi của scip-python.
  - Vượt 600 s, 2 task (pvlib ×2): RAM chỉ khoảng 0,9 GB. Riêng bước "Parse and search for dependencies" đã mất
    9 phút cho 166 file (đứng khoảng 6 phút ở file 100–126). Bước phân tích vừa bắt đầu thì hết giới hạn 600 s.
- **llama-stack:** GitHub đã đổi tên repo `meta-llama/llama-stack` thành `ogx-ai/ogx`. Codeload chuyển hướng sang repo
  mới, nên thư mục gốc trong archive là `ogx-<commit>/` thay vì `llama-stack-<commit>/`. Task dừng sau 2,5 s, trước
  khi build. Lỗi này không phụ thuộc thuật toán. Ở giai đoạn 2, `hiyouga/LLaMA-Factory` (đã đổi thành `LlamaFactory`)
  cũng sẽ gặp lỗi tương tự. Các repo chỉ đổi chủ sở hữu (starlette, mesa, dvc, fastmcp, torchtune, gitingest,
  datamodel-code-generator) không bị ảnh hưởng.

## 3. R1: ngữ cảnh truy hồi (ngân sách 4000, bảng chính, task lỗi tính 0)

Mỗi ô ghi trung bình, CI95 bootstrap theo task và n. Metric hàm có n nhỏ hơn vì có task mà patch gold không sửa hàm nào.

| Metric | Tất cả (185) | Nhiều file (157) | Một file (28) |
|---|---|---|---|
| file_recall@1 | 0,188 [0,15; 0,23] | 0,132 [0,10; 0,16] | 0,500 [0,32; 0,68] |
| file_recall@5 | **0,393** [0,34; 0,45] | **0,342** [0,29; 0,39] | 0,679 [0,50; 0,86] |
| file_recall@10 | 0,535 [0,48; 0,59] | 0,478 [0,42; 0,53] | 0,857 [0,71; 0,96] |
| file_recall@20 | 0,640 [0,58; 0,69] | 0,594 [0,54; 0,65] | 0,893 [0,75; 1,00] |
| file_mrr | 0,503 [0,44; 0,56] | 0,484 [0,42; 0,54] | 0,607 [0,44; 0,76] |
| function_recall@5 | 0,146 [0,10; 0,19] | 0,124 [0,08; 0,16] | 0,277 [0,12; 0,46] |
| function_mrr | 0,238 [0,19; 0,29] | 0,237 [0,18; 0,30] | 0,243 [0,12; 0,39] |
| file_all_gold@5 | 0,195 [0,14; 0,25] | 0,108 [0,06; 0,16] | 0,679 [0,50; 0,86] |
| file_all_gold@10 | 0,319 [0,25; 0,38] | 0,223 [0,16; 0,29] | 0,857 [0,71; 0,96] |
| packed_gold_file_in_context | 0,495 [0,44; 0,55] | 0,437 [0,38; 0,49] | 0,821 [0,64; 0,96] |
| packed_gold_function_in_context | 0,174 [0,13; 0,22] | 0,144 [0,10; 0,19] | 0,346 [0,17; 0,54] |
| packed_all_gold_files_in_context | 0,281 [0,22; 0,35] | 0,185 [0,13; 0,24] | 0,821 [0,64; 0,96] |
| packed_frontier_in_context | 0,157 [0,12; 0,20] | 0,135 [0,10; 0,17] | 0,280 [0,13; 0,44] |

**Bảng chỉ gồm task chạy được** (183 task): các giá trị chỉ cao hơn bảng chính khoảng 0,002–0,006, ví dụ
file_recall@5 tăng từ 0,393 lên 0,397. Hai task lỗi gần như không làm đổi kết luận.

**Ngân sách 12.000** (bảng phụ): các metric xếp hạng giữ nguyên vì không phụ thuộc ngân sách. Các metric đo phần ngữ cảnh
được đóng gói thì tăng:

| Metric | Tất cả, 4000 → 12.000 | Nhiều file, 4000 → 12.000 |
|---|---|---|
| packed_gold_file_in_context | 0,495 → 0,642 | 0,437 → 0,597 |
| packed_all_gold_files_in_context | 0,281 → 0,416 | 0,185 → 0,331 |
| packed_gold_function_in_context | 0,174 → 0,247 | 0,144 → 0,214 |

### Nhiều file − một file (4000, bảng chính, CI95 bootstrap không ghép cặp)

| Metric | Hiệu | CI95 |
|---|---|---|
| file_recall@5 | −0,336 | [−0,505; −0,155] |
| file_all_gold@10 | −0,634 | [−0,771; −0,491] |
| packed_all_gold_files_in_context | −0,637 | [−0,780; −0,484] |
| file_mrr | −0,124 | [−0,282; 0,042] |
| function_mrr | −0,006 | [−0,154; 0,132] |

Đọc kết quả:
- **Nhiều file khó hơn một file rõ rệt** ở mọi metric đòi đủ các file gold (recall@k, all_gold, phần đã đóng gói), và CI
  không chứa 0.
- **File gold đầu tiên được tìm thấy ở thứ hạng gần như nhau.** Với `file_mrr` và `function_mrr`, CI chứa 0. Thuật toán
  thường tìm được một file đúng sớm, nhưng ở task nhiều file (trung bình 3,5 file gold mỗi task trên cả bộ) thì phần còn lại nằm
  ngoài top-k: ở ngân sách 4000, chỉ 18,5% task nhiều file có đủ mọi file gold trong ngữ cảnh.
- **Dùng các số trên khi viết về bài toán bug nhiều file**. Đây là điểm yếu chính cần cải
  thiện.

### Đã gặp ở dev − mới (20 task / 165 task)

Tất cả các metric có CI chồng nhau, ví dụ file_recall@5 là 0,407 [0,27; 0,57] với repo đã gặp, so với 0,392
[0,34; 0,45] với repo mới. Không thấy dấu hiệu thuật toán khớp riêng với các repo của bộ dev.

### Đối chiếu với dev (chỉ mô tả, spec §5.4)

Ở dev (SWE-bench Verified, 50 task, 5 task nhiều file; `tv2_r1_scip_2026-11-18.md`, cánh `task_trace` có SCIP):
R@5 file 0,703, R@5 hàm 0,311, MRR hàm 0,249. Trên Live, R@5 file là 0,393 và R@5 hàm là 0,146, còn MRR hàm 0,238
gần bằng dev.

Phần chênh lớn ở R@5 khớp với tỉ lệ task nhiều file: 85% trên Live so với 10% ở dev. Hai bộ khác dữ liệu, khác cách
chọn task và có thể khác cấu hình resolver, nên không so sánh theo kiểm định.

## 4. Liên kết trace (TR-1): đo lại ngày 07/12, graph chỉ có TSG

### 4.1 Vì sao phải đo lại

Ở lượt chính, `score_task` lấy **mọi** cạnh `TRACES_TO`, gồm cả cạnh Requirement → Component do GT-1 thêm vào
(17/11). Vì vậy một component gold bị đếm nhiều lần, recall vượt 1. Retrieval phía server chỉ dùng cạnh của Issue
(`retrieval.py:667`), nên R1 không bị ảnh hưởng.

Đã sửa `score_task` để chỉ chấm cạnh của Issue (commit `96dba380`, có test). File kết quả của lượt chính không lưu nguồn
của từng cạnh, nên trace được đo lại trong một lượt riêng.

### 4.2 Cách đo lại

- **Lượt chạy:** commit `96dba380`, `builder_hash sha256:4303b11…`, kết quả ở
  `D:\kltn\swe-live\evalesults	race_tsg\`. Cùng manifest 185 task.
- **Graph chỉ có TSG**, không truyền SCIP/LSP, để rút thời gian từ 8,8 xuống khoảng 6 giờ.
- **Kiểm trước khi chạy:** trên 4 task (crawlee-1181, arviz-2408, pipenv-6380, instructlab-2004), danh sách trace giống
  hệt nhau giữa build đầy đủ (TSG + SCIP + LSP) và build chỉ có TSG. Lý do: component lấy theo thư mục, còn anchor lấy
  từ node; SCIP chỉ thêm cạnh gọi hàm. Kết luận "trace không phụ thuộc SCIP" là suy ra cho các task còn lại từ 4 task
  này.
- **Lỗi mạng:** 28 task lỗi vì mạng (mất DNS, timeout đọc), lỗi dồn quanh đoạn task 120–160. Cả 28 được chạy lại trên
  cùng commit, không sửa code, và đều thành công.
- **Kết quả:** 183/185 chạy được.
  - Azure: timeout, như lượt chính.
  - llama-stack: đọc được archive (bản sửa repo đổi tên có tác dụng), nhưng crash ở `grounding.py:288`. Issue có đoạn
    log `http://['::',`, và `urlsplit` ném `ValueError: Invalid IPv6 URL`. Đây là **lỗi độ bền thật trên đường chạy
    của server**: `get_related_context` cũng crash với issue này. Lỗi chưa sửa; cách sửa là bỏ qua link không hợp lệ.
- Không còn task nào có số cạnh đúng lớn hơn số component gold (lượt chính có 12 task như vậy).

### 4.3 Kết quả TR-1 (183 task; đáp án xấp xỉ = component chứa file mà patch gold sửa; CI95 bootstrap theo task)

| Cách chọn cạnh | Tất cả (183) | Nhiều file (155) | Một file (28) |
|---|---|---|---|
| confidence ≥ 0,7 (số chính, như TR-1 dev) | **P 0,384** [0,30; 0,48] · **R 0,380** [0,29; 0,49] | P 0,414 [0,32; 0,52] · R 0,371 [0,27; 0,48] | P 0,230 [0,14; 0,42] · R 0,500 [0,32; 0,68] |
| Top-1 mỗi issue | P 0,585 [0,49; 0,67] · R 0,198 [0,16; 0,25] | P 0,582 · R 0,180 | P 0,600 · R 0,429 |
| Mọi cạnh | P 0,303 · R 0,602 | P 0,318 · R 0,584 | P 0,213 · R 0,821 |
| MRR | 0,663 | 0,656 | 0,702 |
| Baseline: component nhiều file nhất | P 0,443 · R 0,211 | P 0,445 · R 0,194 | P 0,429 · R 0,429 |
| Baseline: chọn ngẫu nhiên (precision) | 0,125 | 0,121 | 0,145 |
| Issue → file code được nhắc tới | P 0,069 · R 0,538 | P 0,074 · R 0,527 | P 0,037 · R 0,786 |

Theo traceback:

| Nhóm | n | ≥ 0,7: P · R | Top-1: P · R | MRR |
|---|---|---|---|---|
| Có traceback | 21 | 0,225 · 0,742 | 0,650 · 0,419 | 0,800 |
| Không có traceback | 162 | 0,442 · 0,348 | 0,573 · 0,178 | 0,645 |

Repo đã gặp ở dev (20 task) và repo mới (163 task) có CI chồng nhau (≥ 0,7: P 0,448 so với 0,379).

Đọc kết quả:
- **Precision top-1 0,585 cao hơn rõ baseline ngẫu nhiên** (0,125) và cao hơn baseline component lớn nhất (0,443).
- **Recall top-1 thấp (0,198)** vì task nhiều file có trung bình khoảng 2,3 component gold (356/155), trong khi top-1 chỉ chọn 1.
  Ở ngưỡng ≥ 0,7, recall lên 0,380.
- **Có traceback thì recall cao hơn nhiều** (≥ 0,7: 0,742), nhưng precision thấp hơn vì traceback kéo thêm nhiều
  component.
- MRR và top-1 giống hệt lượt chính, vì cạnh xếp đầu luôn là cạnh của Issue. Chỉ các số tính trên mọi cạnh và ở ngưỡng
  ≥ 0,7 thay đổi: ở lượt chính, ngưỡng ≥ 0,7 cho P 0,52, R 0,70, tức bị thổi phồng.
- **Đối chiếu dev** (TR-1 ngày 10/11, 31 task, chỉ mô tả): ≥ 0,7 P 0,45 · R 0,58; top-1 P 0,70 · R 0,50. Trên Live,
  recall thấp hơn, vì 85% task sửa nhiều file nên có nhiều component gold hơn.

## 5. I1: vùng ảnh hưởng chứa test F2P

| | Tất cả | Nhiều file | Một file |
|---|---|---|---|
| Task có test F2P đo được | 82 / 185 | 71 / 157 | 11 / 28 |
| Test F2P đo được / tổng | 408 / 874 | 388 / 780 | 20 / 94 |
| Recall micro: graph (diff + impact) | **0,319** | 0,312 | 0,450 |
| Recall micro: chỉ diff | 0,221 | 0,222 | 0,200 |
| Recall macro: graph / chỉ diff | 0,391 / 0,354 | 0,391 / 0,374 | 0,391 / 0,227 |
| Trung vị vùng ảnh hưởng (số node): graph / chỉ diff | 108 / 8 | 131 / 8 | 33 / 3 |

- 93 task không có test F2P nào đo được. Lý do: các test F2P của chúng do `test_patch` thêm mới, nên không tồn tại
  trong graph dựng từ mã gốc.
- 10 task bị lỗi I1:
  - 2 là hai task build lỗi ở mục 2;
  - 4 lỗi `Diff must modify an existing a/b path`, vì patch gold tạo file mới;
  - 4 lỗi `Original hunk context/removal mismatch`.
- Graph tăng recall micro thêm khoảng 0,10 so với chỉ dùng diff, đổi lại vùng ảnh hưởng lớn hơn khoảng 13 lần.
- Ở dev, sau hướng B: 43,2% so với 29,5% khi chỉ dùng diff. Live thấp hơn nhưng cùng chiều.

## 6. Thời gian và bộ nhớ

| | Giá trị |
|---|---|
| Tổng thời gian | 8,8 giờ cho 185 task (trong đó 1 giờ là task Azure) |
| Build graph | trung vị 71 s, p90 325 s, lớn nhất 689 s (không tính Azure) |
| Retrieval | trung vị 1,35 s, trung bình 2,3 s |
| Số file nguồn mỗi repo | trung vị 177, lớn nhất 2.488 (không tính Azure) |
| Độ dốc log-log của thời gian build theo số file | 0,68 |
| RAM cao nhất | 6.791 MB |

Độ dốc nhỏ hơn 1 vì phần chi phí cố định (khởi động SCIP và pyright) chiếm phần lớn ở các repo nhỏ. Monorepo cỡ
45.000 file vượt giới hạn 1 giờ (mục 2).

### 6.1 Kích thước graph đã build được (183 task thành công)

Mục này cho biết repo cỡ nào build được graph với cấu hình đã chạy (TSG chạy tuần tự, giới hạn 1 giờ mỗi task,
WSL 11 GB RAM).

Có hai cách đếm file:
- **file trong graph**: mọi file `.py` mà TSG xử lý, gồm cả test (`tools.tsg.file_count`);
- **file nguồn**: file `.py` ngoài thư mục test/docs (`source_file_count`), là phần R1 dùng.

| | Nhỏ nhất | p25 | Trung vị | p75 | p90 | Lớn nhất | Trung bình |
|---|---|---|---|---|---|---|---|
| File trong graph | 23 | 166 | **365** | 785 | 1.264 | **4.541** | 642 |
| File nguồn | 14 | 82 | **177** | 365 | 881 | **2.488** | 384 |

Tổng cộng 117.527 file trong 183 graph.

| File trong graph | Số task | Build (trung vị) | Node (trung vị) | Cạnh (trung vị) |
|---|---|---|---|---|
| < 100 | 24 | 14 s | 6.679 | 13.207 |
| 100–250 | 54 | 37 s | 19.407 | 38.835 |
| 250–500 | 38 | 61 s | 28.437 | 56.706 |
| 500–1.000 | 33 | 123 s | 71.250 | 142.470 |
| 1.000–2.000 | 19 | 136 s | 37.015 | 70.514 |
| 2.000–4.000 | 11 | 212 s | 29.911 | 55.259 |
| ≥ 4.000 | 4 | 434 s | 117.022 | 241.928 |

Các graph lớn nhất đã build xong:

| Task | File trong graph | File nguồn | Node | Cạnh | Build |
|---|---|---|---|---|---|
| bridgecrewio__checkov-7002 | 4.541 | 2.488 | 119.130 | 246.350 | 436 s |
| bridgecrewio__checkov-6933 | 4.536 | 2.488 | 118.447 | 245.013 | 435 s |
| bridgecrewio__checkov-6657 | 4.465 | 2.448 | 115.597 | 238.844 | 430 s |
| bridgecrewio__checkov-6612 | 4.454 | 2.442 | 115.174 | 237.833 | 434 s |
| aws-cloudformation__cfn-lint-4116 | 2.422 | 2.025 | 31.201 | 57.516 | 221 s |

**Ngưỡng thực tế trong lượt này:**
- **Đã chứng minh:** repo đến khoảng **4.500 file `.py`** (khoảng 2.500 file nguồn, khoảng 120.000 node,
  250.000 cạnh) build xong trong khoảng **7 phút**. Mức này mới dùng khoảng 12% giới hạn 1 giờ, và RAM cao nhất của cả
  lượt là 6,8 GB.
- **Chưa build được:** repo cỡ **45.000 file** (Azure SDK, gấp khoảng 10 lần mức trên). Sau 1 giờ vẫn chưa xong, RAM
  đã lên 6,4 GB.
- **Chưa biết:** khoảng 4.500–45.000 file không có repo nào trong 185 task nên chưa đo được. Ngoại suy tuyến tính từ
  checkov (khoảng 0,1 s mỗi file) cho thấy repo khoảng **20.000–30.000 file** có thể vẫn kịp 1 giờ về thời gian, nhưng
  RAM là giới hạn chưa đo.
- Số node phụ thuộc vào lượng code hơn là số file. Ví dụ cfn-lint có khoảng 2.400 file nhưng chỉ khoảng 30.000 node,
  vì phần lớn là các file rule ngắn.
- Danh sách từng task nằm trong `D:\kltn\swe-live\eval\results\stage1\build_time.csv`.

Spike TSG song song và tình trạng repo 45.000 file: xem §6.2.

### 6.2 TSG song song và task 45.000 file (Azure SDK)

#### Vấn đề

Code server chạy TSG tuần tự. `_collect_tsg_facts` (`src/vgar/graph/builder.py:1680`) gọi
`tsg_extractor.run_file` lần lượt cho từng file, và mỗi lần gọi là một `subprocess.run` mở một tiến trình
`tree-sitter-graph` mới. Vì vậy thời gian TSG tăng tuyến tính theo số file và chỉ dùng 1 nhân CPU, trong khi WSL có
16 nhân.

#### Cách chạy song song (spike, không sửa code server)

File `spikes/tsg_parallel/tsg_parallel.py`:
- **Cách làm:** thay `PythonGraphBuilder._collect_tsg_facts` bằng một bản dùng `ThreadPoolExecutor(max_workers=N)`.
  Mỗi luồng gọi đúng `self._run_tsg_file(root, path)` như code gốc.
  - Dùng thread là đủ, vì việc nặng chạy trong tiến trình con `tree-sitter-graph`, Python chỉ chờ kết quả.
  - `pool.map` giữ nguyên thứ tự file, và `TsgError` vẫn được ghi vào `failed_files`, nên báo cáo TSG và các fact giống
    bản gốc.
- **Đo thời gian từng bước:** bọc `_collect_tsg_facts` (tsg), `_prepare_scip` (scip), `_resolve_lsp` (lsp) và
  `load_or_build_graph` (build_total) để lấy thời gian.
- **Kiểm graph có giống nhau không:** tính digest sha256 của toàn bộ node và cạnh sau khi sắp xếp.
- **Phần còn lại chạy y như giai đoạn 1:** gọi `run_swelive_eval.evaluate_live_task`, cùng cấu hình server, cùng
  manifest. Xong thì ghi `~/rt1live/results/tsg_parallel/<task>-w<N>.json` gồm thời gian từng bước, digest, số node và
  cạnh, metric ở ngân sách 4000, và top 10 xếp hạng.
- `--workers 0` giữ vòng lặp tuần tự của server, dùng làm baseline. Spike **không** có giới hạn 1 giờ.

Lệnh chạy trong WSL (wrapper `spikes/tsg_parallel/run_wsl.sh <task> <số luồng>` chạy đúng lệnh này):

```bash
cd ~/vgar-live; ulimit -s 65536; export NODE_OPTIONS="--max-old-space-size=6144"; T=~/vgar-tools
PYTHONPATH=src ~/.vgar-wsl/bin/python spikes/tsg_parallel/tsg_parallel.py ~/rt1live \
  ~/rt1live/data/manifests/swelive-babb27e45e07-stage1-185.json <task> --workers <N> \
  --out ~/rt1live/results/tsg_parallel/<task>-w<N>.json \
  --node $T/node-big --scip-entry $T/node_modules/@sourcegraph/scip-python/index.js \
  --lsp-entry $T/node_modules/pyright/langserver.index.js \
  --tsg-executable ~/tsg/bin/tree-sitter-graph --tsg-tree-sitter-dir ~/tsg/config
```

#### Kết quả trên crawlee (`apify__crawlee-python-1181`, 156 file nguồn)

| | Tuần tự (`--workers 0`) | 16 luồng |
|---|---|---|
| TSG | 31 s | **5 s** |
| SCIP | 19 s | 19 s |
| Build tổng | 53 s | **27 s** |
| Cả task | 70 s | 45 s |
| RAM cao nhất | 888 MB | 902 MB |
| Digest graph | `457bc742…` | `457bc742…`, **giống hệt** |
| Node / cạnh | 16.778 / 33.653 | 16.778 / 33.653 |
| Top 10 xếp hạng, metric 4000 | | **giống hệt** |

Kết luận: chạy song song không đổi kết quả. TSG nhanh khoảng 6 lần; build tổng nhanh khoảng 2 lần, vì SCIP không đổi
và chiếm phần còn lại.

#### Task 45.000 file: `Azure__azure-sdk-for-python-40487`

| Lần chạy | Cấu hình | Kết quả |
|---|---|---|
| Giai đoạn 1 (06/12) | Server, TSG tuần tự, giới hạn 3600 s | `FAILED / TimeoutExpired` ở 3600 s, RAM 6,4 GB. Ở phút 28 vẫn đang chạy TSG. Chưa tới bước retrieval |
| Spike (07/12) | 16 luồng, không giới hạn thời gian | **Bị dừng giữa chừng**: Claude Code dừng tiến trình nền vì máy Windows sắp hết RAM (WSL dùng gần hết 11 GB). Không có số liệu. WSL sau đó trống, không còn tiến trình sót |
| Spike 8 luồng | Đề xuất | **Chưa chạy** |

- **Kích thước repo:** 44.981 file `.py`, 696 MB, gấp khoảng 10 lần repo lớn nhất đã build xong (checkov, 4.541 file,
  436 s).
- **Còn bỏ ngỏ:** nút thắt của Azure là tốc độ TSG hay RAM khi gộp graph 45.000 file?
  - Ngoại suy từ crawlee: TSG tuần tự khoảng 1,5 giờ, chạy song song có thể còn khoảng 15 phút.
  - Nhưng trích AST, SCIP (rất có thể lỗi rồi chuyển sang LSP) và bước nối cạnh trên khoảng 1,2 triệu node có thể vẫn
    vượt 1 giờ hoặc vượt 11 GB.
- **Cách kiểm:**
  - Chạy spike Azure 8 luồng **trực tiếp trong terminal WSL** (để Claude Code không dừng tiến trình), mở thêm một
    terminal chạy `watch -n 10 free -g`:
    `bash /mnt/d/kltn/vgar_mcp_mvp_demo/spikes/tsg_parallel/run_wsl.sh Azure__azure-sdk-for-python-40487 8 2>&1 | tee ~/rt1live/azure_par.log`
  - Nếu hết RAM, tăng `memory=` trong `%UserProfile%\.wslconfig`, chạy `wsl --shutdown`, rồi chạy lại.
  - Cách đọc kết quả:
    - chạy xong: so `build_total` với 3600 s;
    - bị kill vì hết RAM: nút thắt là bộ nhớ, TSG song song không đủ.
- **Muốn đưa TSG song song vào server** thì phải:
  - sửa `_collect_tsg_facts` trong `builder.py` (và kiểm bản incremental dùng cùng hàm);
  - viết test so sánh bản tuần tự với bản song song;
  - commit mới, rồi chạy lại cả giai đoạn đo, vì `builder_hash` đổi.

## 7. Giới hạn

1. Nhóm một file chỉ có 28 task, lấy từ `sample50`, nên CI rộng.
2. Nhãn gold là các file và hàm mà patch gold sửa (nhãn xấp xỉ), không phải mọi vị trí sửa đúng có thể có.
3. I1 chỉ đo được test F2P đã có sẵn trong mã gốc (408/874).
4. `peak_rss_mb` là RSS lớn nhất của một tiến trình con hoặc cháu, không phải tổng RSS.
5. TR-1 đo trên graph chỉ có TSG. Kết luận trace không phụ thuộc SCIP mới kiểm trên 4 task (mục 4.2).
6. Chưa có baseline văn bản (embedding/grep/BM25): người dùng đã loại khỏi phạm vi.
7. Các metric hàm tính 0 cho task lỗi, trong khi nếu task chạy được thì có thể là None. Ảnh hưởng nhỏ vì chỉ có 2 task.

## 8. Phụ lục: theo repo

`summary.json` → `repos` có đủ 81 repo. 14 repo có file_recall@5 bằng 0. Các repo có nhiều task nhất:

| Repo | n | file_recall@5 |
|---|---|---|
| aws-cloudformation/cfn-lint | 17 | 0,167 |
| instructlab/instructlab | 7 | 0,631 |
| pdm-project/pdm | 7 | 0,155 |
| reflex-dev/reflex | 7 | 0,429 |
| conan-io/conan | 6 | 0,283 |
| keras-team/keras | 6 | 0,167 |
| matplotlib/matplotlib | 5 | 0,400 |
| pydata/xarray | 5 | 0,422 |

## 9. Bước tiếp theo (người dùng quyết định)

- **Đã làm:** sửa `score_task` và sửa đọc archive khi repo đổi tên (`96dba380`); đo lại TR-1 (mục 4).
- **Còn mở:**
  - Sửa crash `grounding.py:288` (URL không hợp lệ trong issue), kèm test.
  - G1 component boundary: người gán nhãn 60 component (`~/rt1/g1/components/components.csv`), rồi `--lock` và
    `--score`.
- **Giai đoạn 2 (315 task, đều là task một file):** ưu tiên thấp. Nếu chạy, phải chạy lại giai đoạn 1 trên cùng commit.
