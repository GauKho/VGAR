# TV2 · Đánh giá trên SWE-bench-Live, giai đoạn 1 (cập nhật 08/12/2026)

> Spec `docs/superpowers/specs/2026-12-06-swelive-500-evaluation-design.md` (duyệt 06/12, đăng ký trước) · plan
> `docs/superpowers/plans/2026-12-06-swelive-evaluation.md` · hướng dẫn chạy `docs/status/tv2_swelive_runs_2026-12-06.md`.
> Kết quả thô: `D:\kltn\swe-live\eval\results\stage1\` (R1, I1, thời gian) và `D:\kltn\swe-live\eval\results\trace_tsg\`
> (TR-1). Mỗi thư mục có `tasks/*.json`, `summary.json`, `summary.md`, `build_time.csv` và log.

## 0. Tóm tắt

**Mục tiêu.** Kiểm tra thuật toán hiện tại có dùng được trên nhiều task và nhiều bug mới (SWE-bench-Live), đặc biệt là
**bug phải sửa nhiều file**. Đây là đo offline, không chạy agent. Cấu hình đo là cấu hình server đang chạy, chốt trước
khi đo và không chỉnh sau khi thấy số liệu.

| Câu hỏi | Kết quả |
|---|---|
| Chạy được trên bao nhiêu task? | **183/185** (81 repo). 1 task quá giới hạn 1 giờ (repo 45.000 file), 1 task lỗi |
| Tìm đúng file cần sửa (R1)? | Top 5 file chứa **39%** số file cần sửa. Bug **một file 68%**, bug **nhiều file 34%** |
| Đủ mọi file cần sửa trong ngữ cảnh 4000 token? | Một file **82%**, nhiều file **18,5%**. Lên 12.000 token: nhiều file 33% |
| Bug nhiều file khó hơn ở đâu? | File đúng **đầu tiên** được tìm thấy sớm như nhau (MRR không khác). Cái thiếu là các file đúng **còn lại** |
| Chỉ đúng component liên quan tới issue (TR-1)? | Component xếp đầu đúng **58,5%** (ngẫu nhiên 12,5%, chọn component lớn nhất 44,3%) |
| Vùng ảnh hưởng bắt được test fail (I1)? | Graph bắt **31,9%** test F2P, chỉ nhìn diff bắt 22,1%. Đổi lại vùng ảnh hưởng lớn hơn khoảng 13 lần |
| Có "học thuộc" bộ dev không? | Không: repo đã gặp ở dev và repo mới cho kết quả như nhau |
| Nhanh không? | Build graph trung vị **71 s**, retrieval **1,4 s**. Repo tới 4.500 file build xong trong khoảng 7 phút |

**Điểm yếu chính:** với bug nhiều file, hệ thống thường tìm được một file đúng nhưng bỏ sót các file đúng còn lại.

## 1. Các lượt chạy

| Lượt | Ngày | Commit · `builder_hash` | Cấu hình | Dùng cho | Kết quả |
|---|---|---|---|---|---|
| Pilot (8 task) | 06/12 | `2e91a404` · `ee9d034…` | Server | Không dùng (đã bỏ) | Tìm ra lỗi: runner cho LSP chạy chồng lên SCIP. Đã sửa ở `f0b2a95e` |
| **Lượt chính** | 06/12 | `f0b2a95e` · `5e6c962a…` | Server: TSG + SCIP, LSP chỉ dự phòng | **R1, I1, độ bền, thời gian** | 183/185, 8,8 giờ |
| **Lượt đo trace** | 07–08/12 | `96dba380` · `4303b11…` | Graph chỉ có TSG | **TR-1** | 183/185, khoảng 6,3 giờ (gồm chạy lại 28 task lỗi mạng) |

**Dữ liệu.** SWE-bench-Live `verified`, revision `babb27e45e072219195db7a744bbf0d3c1a36e56`. Manifest
`swelive-babb27e45e07-stage1-185.json` (`sha256:4fc0c3c0…`):
- **157 task nhiều file**: toàn bộ task nhiều file của bộ dữ liệu;
- **28 task một file**: lấy từ mẫu `sample50`;
- tổng 185 task, 81 repo; 6 repo trùng với bộ dev.

**Cấu hình lượt chính.**
- Retrieval: cánh `task_trace` = `RetrievalConfig()`, đúng như `get_related_context` của server.
- Ngân sách ngữ cảnh: 4000 token (chính) và 12.000 token (phụ).
- Giới hạn: SCIP 600 s; LSP 30 s và 200 request; 3600 s mỗi task.
- Công cụ: tree-sitter-graph 0.12.0, scip-python 0.6.6, pyright.
- Máy: WSL Ubuntu, 16 nhân, RAM 11 GB, chạy tuần tự.

**Vì sao có lượt đo trace riêng.** Ở lượt chính, hàm chấm trace bị lỗi đếm trùng (mục 4.1). Đã sửa, nhưng file kết quả
cũ không đủ thông tin để chấm lại. Đo lại trên graph chỉ có TSG thì nhanh hơn, và đã kiểm rằng SCIP không làm đổi kết
quả trace (mục 4.2).

## 2. Cách đọc các metric

| Metric | Nghĩa |
|---|---|
| `file_recall@k` | Trong k file hệ thống xếp đầu, tìm được bao nhiêu phần số file thật sự cần sửa |
| `file_mrr` / `function_mrr` | File (hàm) đúng **đầu tiên** đứng ở thứ hạng nào. 1 là đứng đầu, 0,5 là thứ 2… |
| `file_all_gold@k` | Tỉ lệ task có **đủ tất cả** file cần sửa trong top k |
| `packed_…_in_context` | Sau khi cắt cho vừa ngân sách token, file (hàm) đúng còn nằm trong ngữ cảnh gửi cho agent không |
| `packed_all_gold_files_in_context` | Tỉ lệ task có **đủ mọi** file cần sửa trong ngữ cảnh |
| Precision (P) / Recall (R) của trace | P: trong các component hệ thống chỉ ra, bao nhiêu phần đúng. R: trong các component đúng, tìm được bao nhiêu phần |
| I1 recall F2P | Tỉ lệ test "đang fail, sửa đúng thì pass" (F2P) nằm trong vùng ảnh hưởng mà graph chỉ ra |
| `[a; b]` | Khoảng tin cậy 95% (bootstrap theo task, 2000 vòng) |

"Đúng" là nhãn xấp xỉ: những file, hàm và component mà **patch gốc** của bug đã sửa. Có thể tồn tại cách sửa đúng khác.

**Bảng chính** tính task lỗi là 0 điểm. **Bảng phụ** chỉ gồm task chạy được. Với 2/185 task lỗi, hai bảng chênh nhau
khoảng 0,002–0,006.

## 3. R1: tìm đúng file và hàm cần sửa (lượt chính, ngân sách 4000, bảng chính)

| Metric | Tất cả (185) | Nhiều file (157) | Một file (28) |
|---|---|---|---|
| file_recall@1 | 0,188 [0,15; 0,23] | 0,132 [0,10; 0,16] | 0,500 [0,32; 0,68] |
| **file_recall@5** | **0,393** [0,34; 0,45] | **0,342** [0,29; 0,39] | **0,679** [0,50; 0,86] |
| file_recall@10 | 0,535 [0,48; 0,59] | 0,478 [0,42; 0,53] | 0,857 [0,71; 0,96] |
| file_recall@20 | 0,640 [0,58; 0,69] | 0,594 [0,54; 0,65] | 0,893 [0,75; 1,00] |
| file_mrr | 0,503 [0,44; 0,56] | 0,484 [0,42; 0,54] | 0,607 [0,44; 0,76] |
| function_recall@5 | 0,146 [0,10; 0,19] | 0,124 [0,08; 0,16] | 0,277 [0,12; 0,46] |
| function_mrr | 0,238 [0,19; 0,29] | 0,237 [0,18; 0,30] | 0,243 [0,12; 0,39] |
| file_all_gold@5 | 0,195 [0,14; 0,25] | 0,108 [0,06; 0,16] | 0,679 [0,50; 0,86] |
| file_all_gold@10 | 0,319 [0,25; 0,38] | 0,223 [0,16; 0,29] | 0,857 [0,71; 0,96] |
| packed_gold_file_in_context | 0,495 [0,44; 0,55] | 0,437 [0,38; 0,49] | 0,821 [0,64; 0,96] |
| packed_gold_function_in_context | 0,174 [0,13; 0,22] | 0,144 [0,10; 0,19] | 0,346 [0,17; 0,54] |
| **packed_all_gold_files_in_context** | 0,281 [0,22; 0,35] | **0,185** [0,13; 0,24] | **0,821** [0,64; 0,96] |
| packed_frontier_in_context | 0,157 [0,12; 0,20] | 0,135 [0,10; 0,17] | 0,280 [0,13; 0,44] |

Metric hàm có n nhỏ hơn số task (178, 152, 26), vì có task mà patch gốc không sửa hàm nào.

### 3.1 Nhiều file so với một file

| Metric | Nhiều file − một file | CI95 | Khác biệt rõ? |
|---|---|---|---|
| file_recall@5 | −0,336 | [−0,505; −0,155] | Có |
| file_all_gold@10 | −0,634 | [−0,771; −0,491] | Có |
| packed_all_gold_files_in_context | −0,637 | [−0,780; −0,484] | Có |
| file_mrr | −0,124 | [−0,282; 0,042] | **Không** (CI chứa 0) |
| function_mrr | −0,006 | [−0,154; 0,132] | **Không** |

Dùng bootstrap không ghép cặp.

**Ý nghĩa:**
- Hệ thống tìm được file đúng **đầu tiên** sớm như nhau ở cả hai nhóm. Khó khăn của bug nhiều file nằm ở các file
  đúng **còn lại**: trung bình mỗi task có 3,5 file cần sửa, và chỉ 18,5% task nhiều file có đủ mọi file đó trong ngữ
  cảnh 4000 token.
- Đây là con số nên dùng khi nói về bài toán bug nhiều file: điểm yếu chính và hướng cải thiện tiếp theo.

### 3.2 Ngân sách 12.000 token

Thứ hạng không đổi, vì xếp hạng không phụ thuộc ngân sách. Chỉ phần ngữ cảnh đóng gói được nhiều hơn:

| Metric | Tất cả: 4000 → 12.000 | Nhiều file: 4000 → 12.000 |
|---|---|---|
| packed_gold_file_in_context | 0,495 → 0,642 | 0,437 → 0,597 |
| packed_all_gold_files_in_context | 0,281 → 0,416 | 0,185 → 0,331 |
| packed_gold_function_in_context | 0,174 → 0,247 | 0,144 → 0,214 |

### 3.3 Repo đã gặp ở dev và repo mới

20 task thuộc repo đã gặp ở dev, 165 task thuộc repo mới. Ví dụ file_recall@5 là 0,407 [0,27; 0,57] so với 0,392
[0,34; 0,45]. Mọi metric đều có CI chồng nhau, nên không có dấu hiệu thuật toán khớp riêng với bộ dev.

### 3.4 Đối chiếu với dev (chỉ để mô tả)

Ở dev (SWE-bench Verified, 50 task, chỉ 5 task nhiều file; `tv2_r1_scip_2026-11-18.md`): R@5 file 0,703, R@5 hàm
0,311, MRR hàm 0,249. Trên Live: R@5 file 0,393, R@5 hàm 0,146, MRR hàm 0,238.

R@5 thấp hơn khớp với việc Live có 85% task nhiều file, so với 10% ở dev. Hai bộ khác dữ liệu, khác cách chọn task và
có thể khác cấu hình resolver, nên không kiểm định sự khác biệt.

## 4. TR-1: liên kết từ issue tới component (lượt đo trace)

### 4.1 Vì sao phải đo lại

Ở lượt chính, hàm chấm `score_task` lấy **mọi** cạnh `TRACES_TO`, gồm cả cạnh Requirement → Component mà GT-1 thêm vào
ngày 17/11. Vì vậy một component đúng bị đếm nhiều lần, và recall lên tới 1,25 (vô lý). Ở dev (TR-1 ngày 10/11, trước
GT-1) không có lỗi này.

- **Đã sửa** ở commit `96dba380`: chỉ chấm cạnh của Issue, giống cách retrieval của server đọc (`retrieval.py:667`).
  Có test.
- R1 ở mục 3 không bị ảnh hưởng, vì retrieval vốn chỉ dùng cạnh của Issue.
- Ví dụ `instructlab-2004`: trước khi sửa có 4 cạnh, 4 cạnh đúng trên 2 component gold. Sau khi sửa: 2 cạnh, 2 đúng,
  2 gold.

### 4.2 Cách đo lại

- **Graph chỉ có TSG** (không SCIP/LSP), nên nhanh hơn khoảng 2 lần.
- **Kiểm trước khi chạy:** 4 task (crawlee-1181, arviz-2408, pipenv-6380, instructlab-2004) cho danh sách trace giống
  hệt nhau giữa graph đầy đủ (TSG + SCIP + LSP) và graph chỉ có TSG. Lý do: component lấy theo thư mục, anchor lấy từ
  node, còn SCIP chỉ thêm cạnh gọi hàm.
- **28 task lỗi mạng** (mất DNS, timeout tải archive) được chạy lại trên **cùng commit, không sửa code**, và đều thành
  công.
- **Kết quả:** 183/185. Không còn task nào có số cạnh đúng lớn hơn số component đúng (lượt chính có 12 task như vậy).

### 4.3 Kết quả

| Cách chọn component | Tất cả (183) | Nhiều file (155) | Một file (28) |
|---|---|---|---|
| **Component xếp đầu (top-1)** | **P 0,585** [0,49; 0,67] · R 0,198 [0,16; 0,25] | P 0,582 · R 0,180 | P 0,600 · R 0,429 |
| Mọi cạnh có confidence ≥ 0,7 (số chính như TR-1 dev) | P 0,384 [0,30; 0,48] · R 0,380 [0,29; 0,49] | P 0,414 [0,32; 0,52] · R 0,371 [0,27; 0,48] | P 0,230 [0,14; 0,42] · R 0,500 [0,32; 0,68] |
| Mọi cạnh | P 0,303 · R 0,602 | P 0,318 · R 0,584 | P 0,213 · R 0,821 |
| MRR | 0,663 | 0,656 | 0,702 |
| *Baseline:* luôn chọn component nhiều file nhất | P 0,443 · R 0,211 | P 0,445 · R 0,194 | P 0,429 · R 0,429 |
| *Baseline:* chọn ngẫu nhiên | P 0,125 | P 0,121 | P 0,145 |

Theo việc issue có traceback hay không:

| Nhóm | n | Top-1: P · R | ≥ 0,7: P · R | MRR |
|---|---|---|---|---|
| Có traceback | 21 | 0,650 · 0,419 | 0,225 · 0,742 | 0,800 |
| Không có traceback | 162 | 0,573 · 0,178 | 0,442 · 0,348 | 0,645 |

**Ý nghĩa:**
- Component xếp đầu đúng **58,5%**, cao hơn rõ so với chọn ngẫu nhiên (12,5%) và chọn component lớn nhất (44,3%).
- Recall top-1 thấp (0,198) là do cách đếm: task nhiều file có trung bình 2,3 component đúng, mà top-1 chỉ chọn được 1.
- Issue có traceback thì tìm được nhiều component đúng hơn (≥ 0,7: R 0,742), nhưng cũng kéo theo nhiều component sai
  hơn.
- Repo đã gặp ở dev và repo mới có CI chồng nhau (≥ 0,7: P 0,448 so với 0,379).
- Đối chiếu dev (31 task, chỉ mô tả): ≥ 0,7 P 0,45 · R 0,58; top-1 P 0,70 · R 0,50. Live có recall thấp hơn vì nhiều
  task nhiều file hơn.

## 5. I1: vùng ảnh hưởng có bắt được test fail không (lượt chính)

Câu hỏi: khi sửa code, graph có chỉ ra được các test sẽ bị ảnh hưởng không? Cụ thể là test F2P: test đang fail và sẽ
pass khi sửa đúng.

| | Tất cả | Nhiều file | Một file |
|---|---|---|---|
| Task đo được | 82 / 185 | 71 / 157 | 11 / 28 |
| Số test F2P đo được / tổng | 408 / 874 | 388 / 780 | 20 / 94 |
| **Recall (micro): dùng graph** | **0,319** | 0,312 | 0,450 |
| Recall (micro): chỉ nhìn diff | 0,221 | 0,222 | 0,200 |
| Recall (macro): graph / chỉ diff | 0,391 / 0,354 | 0,391 / 0,374 | 0,391 / 0,227 |
| Cỡ vùng ảnh hưởng (trung vị, số node): graph / chỉ diff | 108 / 8 | 131 / 8 | 33 / 3 |

- Dùng graph bắt thêm khoảng 10 điểm phần trăm số test, đổi lại vùng ảnh hưởng lớn hơn khoảng 13 lần.
- **Hơn nửa số task (93) không đo được**, vì test F2P của chúng là test mới do bản vá test thêm vào, không có trong mã
  gốc.
- 10 task lỗi I1:
  - 2 task không build được graph;
  - 4 task có patch gốc tạo file mới (`Diff must modify an existing a/b path`);
  - 4 task lỗi `Original hunk context/removal mismatch`.
- Ở dev (hướng B): 43,2% so với 29,5% khi chỉ nhìn diff. Live thấp hơn nhưng cùng chiều.

## 6. Độ bền: task nào lỗi, vì sao

### 6.1 Hai task không chạy được

| Task | Lượt chính | Lượt đo trace | Nguyên nhân | Loại lỗi |
|---|---|---|---|---|
| `Azure__azure-sdk-for-python-40487` | Timeout 3600 s | Timeout 3600 s | Monorepo **44.981 file `.py`** (696 MB). TSG xử lý tuần tự từng file nên sau 1 giờ graph vẫn chưa xong. RAM 6,4 GB | Giới hạn thật của hệ thống (mục 7.3) |
| `meta-llama__llama-stack-1105` | `Archive root does not match` | `ValueError: Invalid IPv6 URL` | Lượt chính: repo bị đổi tên trên GitHub thành `ogx-ai/ogx`, nên thư mục gốc trong archive khác tên (đã sửa ở `96dba380`). Lượt đo trace: archive đọc được, nhưng issue chứa đoạn log `http://['::',`, làm `urlsplit` ở `grounding.py:288` crash | Lượt chính: hạ tầng. Lượt đo trace: **lỗi code thật**, đã sửa sau lượt đo (mục 9) |

Lỗi ở `grounding.py:288` nằm trên đường chạy của server: `get_related_context` cũng crash với issue này. **Đã sửa**
sau lượt đo: link không hợp lệ được bỏ qua, có test. Số liệu trong báo cáo vẫn là của code trước khi sửa, nên task
này vẫn tính là lỗi.

Repo đổi tên còn ảnh hưởng tới `hiyouga/LLaMA-Factory` (giai đoạn 2), nhưng bản sửa ở `96dba380` đã xử lý trường hợp
này. Các repo chỉ đổi chủ sở hữu (starlette, mesa, dvc, fastmcp, torchtune, gitingest, datamodel-code-generator) không
bị ảnh hưởng.

### 6.2 SCIP lỗi ở 15 task, LSP dự phòng chạy thay

Cả 15 task vẫn chạy được: SCIP chạy được 168 task, LSP chạy thay 15 task, không task nào thiếu resolver. TSG chạy được
183/183, và 183/183 issue có ít nhất một anchor. Mỗi kiểu lỗi được kiểm bằng cách chạy lại một task và đọc
`stderr.log`:

| Kiểu lỗi | Số task | Nguyên nhân |
|---|---|---|
| Mã −6 | 11 (keras ×6, python-control ×5) | **Node hết heap** ở giới hạn 6144 MB (`JavaScript heap out of memory`). Repo nhỏ nhưng pyright phân tích cả thư viện phụ thuộc, RAM lên khoảng 6,7 GB |
| Mã 1 | 2 (Cirq, sympy) | **Pyright tràn ngăn xếp** (`Maximum call stack size exceeded`) khi suy luận kiểu, dù đã đặt `--stack-size=16000`. Lỗi của scip-python |
| Vượt 600 s | 2 (pvlib ×2) | **Phân tích thư viện phụ thuộc quá chậm**: 9 phút mới xong bước tìm phụ thuộc cho 166 file. RAM chỉ 0,9 GB |

### 6.3 Lỗi mạng (chỉ ở lượt đo trace)

28 task lỗi vì mạng rớt (mất DNS, timeout tải archive). Đây là lỗi hạ tầng, nên được chạy lại trên cùng commit và
không sửa code (spec §6). Cả 28 đều thành công.

## 7. Thời gian, bộ nhớ và cỡ repo build được (lượt chính)

### 7.1 Thời gian

| | Giá trị |
|---|---|
| Tổng | 8,8 giờ cho 185 task, trong đó 1 giờ là task Azure |
| Build graph | trung vị **71 s**, p90 325 s, lớn nhất 689 s (không tính Azure) |
| Retrieval | trung vị **1,35 s**, trung bình 2,3 s |
| Độ dốc log-log của thời gian build theo số file | 0,68 |
| RAM cao nhất | 6.791 MB |

Độ dốc nhỏ hơn 1 (build tăng chậm hơn số file) vì ở repo nhỏ, phần lớn thời gian là khởi động SCIP và pyright.

### 7.2 Repo cỡ nào build được graph

Có hai cách đếm:
- **file trong graph**: mọi file `.py` mà TSG xử lý, gồm cả test;
- **file nguồn**: file `.py` ngoài thư mục test/docs, là phần R1 dùng.

| | Nhỏ nhất | p25 | Trung vị | p75 | p90 | Lớn nhất | Trung bình |
|---|---|---|---|---|---|---|---|
| File trong graph | 23 | 166 | **365** | 785 | 1.264 | **4.541** | 642 |
| File nguồn | 14 | 82 | **177** | 365 | 881 | **2.488** | 384 |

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

**Ngưỡng thực tế:**

| Cỡ repo | Kết luận |
|---|---|
| Đến khoảng **4.500 file** (khoảng 120.000 node) | ✅ **Đã chứng minh:** build xong trong khoảng 7 phút, mới dùng khoảng 12% giới hạn 1 giờ |
| Khoảng 4.500–45.000 file | ❓ **Chưa đo:** không có repo nào cỡ này trong 185 task. Ngoại suy từ checkov (khoảng 0,1 s/file): khoảng 20.000–30.000 file có thể vẫn kịp 1 giờ, nhưng chưa biết RAM có đủ không |
| Khoảng **45.000 file** (Azure SDK) | ❌ **Không build được** trong 1 giờ |

Số node phụ thuộc lượng code hơn là số file. Ví dụ cfn-lint có khoảng 2.400 file nhưng chỉ khoảng 30.000 node, vì phần
lớn là file rule ngắn. Danh sách từng task nằm trong `stage1\build_time.csv`.

### 7.3 Chạy TSG song song (spike) và repo 45.000 file

**Vấn đề.** Code server chạy TSG tuần tự: `_collect_tsg_facts` (`builder.py:1680`) mở một tiến trình
`tree-sitter-graph` cho mỗi file, xong file này mới tới file sau. Vì vậy chỉ dùng 1 trên 16 nhân CPU.

**Spike** (`spikes/tsg_parallel/tsg_parallel.py`, chạy bằng `spikes/tsg_parallel/run_wsl.sh <task> <số luồng>`;
không sửa code server):
- thay vòng lặp bằng `ThreadPoolExecutor`, giữ nguyên thứ tự file và cách ghi lỗi;
- đo thời gian từng bước (tsg, scip, lsp, build tổng);
- so graph bằng digest sha256 của toàn bộ node và cạnh.

**Kết quả trên crawlee (156 file nguồn):**

| | Tuần tự | 16 luồng |
|---|---|---|
| TSG | 31 s | **5 s** |
| SCIP | 19 s | 19 s |
| Build tổng | 53 s | **27 s** |
| RAM | 888 MB | 902 MB |
| Graph, top 10, metric | | **Giống hệt** (cùng digest `457bc742…`) |

Song song không đổi kết quả. TSG nhanh khoảng 6 lần; build tổng nhanh khoảng 2 lần, vì SCIP không nhanh lên.

**Repo 45.000 file (Azure):**

| Lần chạy | Kết quả |
|---|---|
| Lượt chính (tuần tự) | Timeout ở 3600 s, RAM 6,4 GB. Ở phút 28 vẫn đang chạy TSG |
| Spike 16 luồng | **Bị dừng giữa chừng** vì máy Windows sắp hết RAM. Không có số liệu |
| Spike 8 luồng | Chưa chạy |

Câu hỏi còn mở: nút thắt của Azure là tốc độ TSG hay là RAM khi gộp graph 45.000 file?
- Cách kiểm: chạy trong terminal WSL
  `bash /mnt/d/kltn/vgar_mcp_mvp_demo/spikes/tsg_parallel/run_wsl.sh Azure__azure-sdk-for-python-40487 8 2>&1 | tee ~/rt1live/azure_par.log`,
  và mở thêm một terminal chạy `watch -n 10 free -g`.
- Nếu hết RAM: tăng `memory=` trong `%UserProfile%\.wslconfig`, chạy `wsl --shutdown`, rồi chạy lại.
- Muốn đưa TSG song song vào server thì phải: sửa `builder.py`, viết test so bản tuần tự với bản song song, commit
  mới, rồi chạy lại các lượt đo.

## 8. Giới hạn

1. Nhóm một file chỉ có 28 task, nên khoảng tin cậy rộng.
2. "Đúng" là những chỗ patch gốc đã sửa (nhãn xấp xỉ), không bao gồm mọi cách sửa đúng có thể có.
3. I1 chỉ đo được test F2P đã có trong mã gốc (408/874).
4. TR-1 đo trên graph chỉ có TSG. Kết luận "trace không phụ thuộc SCIP" mới kiểm trên 4 task.
5. `peak_rss_mb` là RAM lớn nhất của **một** tiến trình con hoặc cháu, không phải tổng RAM.
6. Chưa có baseline văn bản (BM25, grep, embedding): người dùng đã loại khỏi phạm vi.
7. Task lỗi bị tính 0 ở các metric hàm, kể cả khi nếu chạy được thì metric đó có thể không xác định. Ảnh hưởng nhỏ vì
   chỉ có 2 task.

## 9. Việc còn mở

| Việc | Ai làm | Ghi chú |
|---|---|---|
| ~~Sửa crash `grounding.py:288`~~ | Claude | ✅ Đã sửa, kèm test. Cùng commit: `run_layers()` tự đặt LSP chỉ dự phòng như server; `served_layers()` bị xoá |
| G1 component boundary: gán nhãn 60 component trong `~/rt1/g1/components/components.csv`, rồi `--lock` và `--score` | Người dùng | Để G1 đủ 5/5 metric |
| Spike Azure 8 luồng | Người dùng (tuỳ chọn) | Trả lời câu hỏi ở mục 7.3 |
| Giai đoạn 2 (315 task, đều là task một file) | Tuỳ chọn, ưu tiên thấp | Không thêm task nhiều file. Nếu chạy, phải chạy lại giai đoạn 1 trên cùng commit |

## Phụ lục: theo repo (lượt chính)

`stage1\summary.json` → `repos` có đủ 81 repo. 14 repo có file_recall@5 bằng 0. Các repo có nhiều task nhất:

| Repo | Số task | file_recall@5 |
|---|---|---|
| aws-cloudformation/cfn-lint | 17 | 0,167 |
| instructlab/instructlab | 7 | 0,631 |
| pdm-project/pdm | 7 | 0,155 |
| reflex-dev/reflex | 7 | 0,429 |
| conan-io/conan | 6 | 0,283 |
| keras-team/keras | 6 | 0,167 |
| matplotlib/matplotlib | 5 | 0,400 |
| pydata/xarray | 5 | 0,422 |
