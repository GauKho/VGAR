# Đo lại evaluation metrics trên 500 task SWE-bench-Live `verified` (TV2), thiết kế 06/12/2026

## 1. Mục đích

Chứng minh **thuật toán hiện tại** (graph + retrieval + impact đúng như server MCP đang phục vụ) vẫn hoạt động trên nhiều
bug thật, nhiều repo mà nhóm chưa từng chỉnh tham số: 500 task của SWE-bench-Live `verified` (100 repo, issue 07/2024 –
04/2025). Trọng tâm là **bug sửa nhiều file**, mục tiêu của đề tài. Bộ dev cũ (50 task SWE-bench Verified, 12 repo) chỉ
có 5 task như vậy, còn Live có 157.

Câu luận văn cần trả lời: "Trên bug lạ, graph có đưa đúng chỗ cần sửa (kể cả mọi file của bug nhiều file) vào context
của agent, trong ngân sách có hạn, và impact có chạm được test liên quan không; chi phí thời gian bao nhiêu."

Người dùng chốt (06/12): cách A (đo offline: context, impact, thời gian; không chạy agent), **không so với embedding,
grep, BM25**. Tập task: lúc đầu chọn cả 500 task, sau khi xem ước lượng thời gian thì đổi sang **chia hai giai đoạn**
(mục 4): giai đoạn 1 bắt buộc (185 task), giai đoạn 2 nếu còn thời gian (phần còn lại của 500).

## 2. Mục tiêu, ngoài phạm vi, điều không được làm

**Mục tiêu**
- R1, G1 (phần không cần nhãn), I1, thời gian và độ bền trên các task của giai đoạn 1 (bắt buộc) và giai đoạn 2 (nếu
  còn thời gian), đúng cấu hình server, chạy một lần.
- Mọi số báo cáo theo nhóm: nhiều file / một file; repo đã gặp ở dev / repo mới.

**Ngoài phạm vi**
- Baseline text: embedding, grep, BM25 (người dùng loại). *Quyết định của Claude:* loại luôn `neighbor` và cánh trộn RRF,
  vì `neighbor` cũng là baseline text và RRF trộn với BM25 + neighbor.
- Chạy agent, resolved rate, A0–A5 (cách B).
- G1 call edge / symbol P/R, component boundary (cần nhãn mới). G1 incremental correctness (đã có 12/12 và các gate).
- R1 history / GraphDiff trên Live (độ phủ đã đo 04/12, để sau).
- Held-out của SWE-bench Verified và bản freeze R1: không đụng tới.

**Không được làm (làm thì kết quả mất giá trị dù code chạy)**
- Đổi cấu hình, ngưỡng hay code retrieval/impact **sau khi đã xem số trên Live**. Sửa lỗi crash được phép, nhưng phải ghi
  lại và chạy lại các task bị ảnh hưởng (mục 6).
- Bỏ task lỗi ra khỏi mẫu số mà không báo. Task build lỗi vẫn được tính (mục 5.3).
- Nới lỏng cơ chế bảo vệ held-out của SWE-bench Verified (`require_split`, `assert_heldout_unlocked`).
- Viết trong báo cáo rằng graph "hơn" BM25/embedding: lượt này không đo baseline.

## 3. Ràng buộc và hiện trạng (đã kiểm trong code)

- **Dữ liệu có sẵn:** `D:\kltn\swe-live\meta\verified.json` (500 dòng) chỉ có `repo, instance_id, base_commit, patch,
  created_at, difficulty, FAIL_TO_PASS`. **Thiếu `problem_statement`**, mà `validate_task`
  (`src/vgar/evaluation/retrieval/dataset.py:53`) bắt buộc phải có. Cũng thiếu `test_patch`, `PASS_TO_PASS`.
  46 clone đầy đủ của mẫu 50 ở `D:\kltn\swe-live\repos` (3,0 GB).
- **Đếm lại 06/12** theo đúng quy tắc của repo (`changed_source_files` trong `retrieval/dataset.py`: file `.py`, bỏ thư
  mục `tests/test/testing/docs/doc`, file `test_*` và `*_test`): 157 task sửa ≥ 2 file (62 repo), 331 task 1 file, 12 task không sửa
  file nguồn `.py`.
- **6 repo trùng với bộ dev:** matplotlib, flask, xarray, pylint, sphinx, sympy (task khác, commit mới hơn).
- **Cơ chế split chặn Live:** `require_split` tính lại split từ `instance_id` theo hàm băm của SWE-bench Verified
  (`split_of`). Áp vào ID của Live thì một phần task sẽ bị coi là "heldout" và bị chặn, phần còn lại bị gắn nhãn "dev" vô
  nghĩa. Live phải có nhãn dataset riêng; manifest Verified vẫn được kiểm như cũ.
- **Script dùng lại:**
  - R1: `ablation_matrix/run_r1_ablation.py` (`--arms task_trace` bỏ qua baseline text; `--scip-entry`, `--lsp-entry`,
    `--tsg-*`, `--budget-tokens`, `--prune`, `--resume`). Mã nguồn tại `base_commit` lấy qua codeload
    (`read_repository_sources`).
  - Trace link: `scripts/measure_trace_links.py` (`--manifest`, `--repositories`).
  - I1: `scripts/measure_patch_impact.py` (cần `--parquet`, `--task-inputs` mỗi task một file JSON, checkout tại
    `base_commit`, không áp `test_patch`). Hướng B (đi theo `MAY_CALL`, constructor, `NAMED_TEST`) đã nằm trong code
    mặc định.
- **Môi trường chạy:** WSL như các lượt R1/I1 trước. Claude viết code và lệnh, **người dùng chạy**. Lượt này không cần GPU.
- Đĩa từng bị đầy: mã nguồn mỗi task phải được xoá sau khi đo (`--prune`), không giữ cây của nhiều task cùng lúc.
- **Mỗi task build graph đúng một lần**, dùng chung cho R1, trace link và I1 (một cây mã nguồn, đo cả ba, rồi xoá).
  Đây là yêu cầu, không phải lựa chọn: nếu mỗi script tự build thì thời gian gần gấp đôi.

## 4. Các cách đã cân nhắc

| Cách | Tập task | Đánh đổi | Kết quả |
|---|---|---|---|
| Mẫu 50 | 50 task / 50 repo, 21 nhiều file | Rẻ, nhưng kết luận về bug nhiều file chỉ dựa trên 21 task | Không chọn |
| 157 nhiều file + 28 một file | 185 task | Tập trung vào bug nhiều file, khoảng 40% thời gian; không có đủ 100 repo | Thành giai đoạn 1 |
| Cả 500 một lần | 500 task / 100 repo | Đầy đủ nhất, nhưng ước lượng 40 giờ (R1) tới 80–100 giờ máy (nếu mỗi script tự build graph) | Chọn lúc đầu, rồi bỏ vì quá lâu |
| **Hai giai đoạn** | GĐ1: 185 task; GĐ2: 315 task còn lại | GĐ1 đủ một báo cáo cho câu về bug nhiều file; GĐ2 chạy tiếp bằng `--resume`, cùng code và cấu hình, không phí công | **Người dùng chọn (06/12)** |

Ước lượng thời gian dựa trên lượt R1 có SCIP trên dev (`tv2_r1_scip_2026-11-18.md`): 50 task mất 4,30 giờ, build
graph trung bình 207 s. Repo của Live nhỏ hơn dev nên thời gian thật có thể thấp hơn; pilot sẽ đo.

**Định nghĩa hai giai đoạn** (đếm 06/12 bằng `changed_source_files`):
- **Giai đoạn 1 (bắt buộc):** 157 task sửa ≥ 2 file nguồn + 28 task sửa đúng 1 file nguồn của mẫu 50 có sẵn
  (`sample50.json`, seed 0, mỗi repo một task) = **185 task, 81 repo**.
- **Giai đoạn 2 (nếu còn thời gian):** 315 task còn lại (303 task một file, 12 task không sửa file nguồn `.py`).
- Kết quả hai giai đoạn được cộng lại thành 500 task. Báo cáo GĐ1 ghi rõ nhóm một file chỉ là mẫu 28 task.

Về mức "giải quyết được": cách A (đo context/impact offline) được chọn thay vì cách B (agent sửa bug, tính resolved
rate), vì A thuộc phần TV2, rẻ, và trả lời câu "graph có tìm đúng chỗ trên bug lạ không".

## 5. Thiết kế

### 5.1 Cấu hình đo ("thuật toán hiện tại")

- Graph: TSG + SCIP, LSP làm dự phòng khi SCIP lỗi, đúng như `layer_config` của server (`import_roots=("src","lib")`).
  JARVIS và Joern tắt (server để tắt).
- Retrieval: cánh `task_trace` = `RetrievalConfig()` mặc định, đúng như `get_related_context` của server.
- Impact: code mặc định hiện tại (có hướng B).
- Truy vấn: chỉ `problem_statement`, không hint, không gold (`problem_statement_only_no_hints_or_gold`).
- Ngân sách context: **4000 token** (như server) là số chính, **12.000 token** là số phụ để đặt cạnh số dev.
- Ghi lại hash commit của code, phiên bản scip-python, pyright, tree-sitter-graph và revision của dataset trên Hugging Face.

### 5.2 Dữ liệu

1. Tải đủ các trường của 500 task (`problem_statement`, `test_patch`, `FAIL_TO_PASS`, `PASS_TO_PASS`, …) từ
   `SWE-bench-Live/SWE-bench-Live` split `verified`, **ghim theo commit của dataset**. Lưu ngoài repo, cạnh
   `D:\kltn\swe-live\meta`.
2. Tạo manifest Live mang nhãn dataset riêng. Guard của R1, trace link và I1 chấp nhận manifest Live mà không qua hàm
   split của Verified. Manifest Verified vẫn bị kiểm như cũ (có test chứng minh).
3. Gold: dùng `extract_gold` của R1 (file và hàm sở hữu dòng đổi, chỉ file nguồn). 12 task không có file nguồn `.py`:
   ghi số lượng, loại khỏi metric file và hàm (*quyết định của Claude*; giống cách dev đang làm).
4. Input của I1: sinh từ `FAIL_TO_PASS` của Live, cùng dạng với `configs/m3/w10_dev/tasks/<id>.json`.
   `measure_patch_impact.py` hiện đòi `--parquet` của SWE-bench Verified: phải cho nó đọc dữ liệu Live đã ghim ở bước 1.

### 5.3 Metric

| Nhóm | Metric | Ghi chú |
|---|---|---|
| R1 | `gold_file_recall@k`, `gold_function_recall@k` (k = 1, 3, 5, 10, 20), MRR file và hàm | Proposal dòng 1311–1317 |
| | `dependency_frontier_recall@B` theo `F*_approx` | Xấp xỉ, như dev |
| | context token cost (token thật trong gói) | Ở 4000 và 12.000 |
| | gold file / hàm nằm trong gói context | |
| | **Acc@k và "đủ mọi file gold trong gói context"** | Metric chính cho bug nhiều file |
| G1 (không nhãn) | trace link P/R (top-1 và ngưỡng ≥ 0,7) | Gold xấp xỉ bằng file của patch, như TR-1 |
| I1 | Recall của test F2P trong vùng impact: graph so với chỉ dùng diff; số node và số test trong vùng | Chỉ tính F2P đã có ở `base_commit`; báo số F2P đo được trên tổng |
| Thời gian | Thời gian cold build và RAM cao nhất theo kích thước repo; độ trễ retrieval | Ghi trong lượt R1, mỗi task một điểm. Độ trễ đo trên hàm retrieval của cánh `task_trace` chạy trong tiến trình, không qua MCP (*quyết định của Claude*) |
| Độ bền | Tỉ lệ build thành công; tỉ lệ task SCIP chạy được, LSP phải đỡ, cả hai lỗi; tỉ lệ issue có anchor vào graph | Trả lời câu "chạy được trên nhiều repo" |

**Cách tính mẫu số** (*quyết định của Claude*): task build lỗi hoặc hết giờ được tính recall bằng 0 trong bảng chính
(tính trên mọi task). Bảng phụ chỉ tính các task chạy được. Cả hai bảng đều ghi số task.

### 5.4 Thống kê và cách báo cáo

- Mỗi metric: trung bình và CI95 bootstrap theo task.
- Chia nhóm: nhiều file (157) / một file (GĐ1: 28; sau GĐ2: 331); repo đã gặp ở dev (6 repo) / repo mới. Hiệu giữa các nhóm kèm CI95
  (bootstrap không ghép cặp).
- Bảng theo repo để ở phụ lục (GĐ1: 81 repo; sau GĐ2: 100 repo).
- Đặt cạnh số dev cũ chỉ để mô tả. Không kiểm định vì hai tập task khác nhau.
- Đồ thị thời gian build theo số file `.py` hoặc số node (log-log), như SC-1/E1.
- Báo cáo: `docs/status/tv2_swelive500_eval_<ngày>.md`. Mỗi số kèm lệnh tái tạo và đường dẫn kết quả.

## 6. Quy trình chạy

1. **Đăng ký trước:** bản thiết kế này, sau khi người dùng duyệt, là bản đăng ký trước: cấu hình, metric, nhóm, cách tính
   mẫu số. Working tree hiện có thay đổi chưa commit ở `impact.py`, `live_build.py`, các server…: người dùng commit
   code (cả phần mới của lượt này) trước lượt chính, rồi ghi hash commit đó vào báo cáo.
2. **Pilot (5–10 task, lấy từ giai đoạn 1):** chỉ để kiểm pipeline chạy hết các bước và ước lượng thời gian. Không dùng
   số pilot để chỉnh gì. Pilot vẫn là một phần của giai đoạn 1 và được chạy lại trong lượt chính.
3. **Điểm dừng:** nếu ước lượng từ pilot cho thấy giai đoạn 1 quá **48 giờ máy**, Claude quay lại hỏi người dùng trước khi
   chạy (*ngưỡng do Claude đề xuất*).
4. **Giai đoạn 1:** chạy R1, trace link, I1 trên 185 task. Có `--resume`. Task lỗi giữ nguyên là lỗi. Viết báo cáo GĐ1.
5. **Giai đoạn 2 (nếu người dùng quyết chạy):** cùng commit, cùng cấu hình, chạy tiếp 315 task vào cùng thư mục kết quả
   bằng `--resume`, rồi cập nhật báo cáo thành 500 task. Nếu code đã đổi sau GĐ1 thì phải chạy lại cả GĐ1 trên commit
   mới, không trộn hai commit.
6. **Sửa lỗi giữa chừng:** chỉ sửa lỗi crash hoặc lỗi dữ liệu, không sửa cách xếp hạng. Mỗi lần sửa ghi lý do, commit,
   và các task phải chạy lại.
7. Tổng hợp và viết báo cáo.

## 7. Để người xây dựng tự quyết

- Đặt nhãn dataset cho manifest Live như thế nào, miễn thoả mục 5.2 bước 2.
- Có dùng lại 46 clone sẵn có thay codeload hay không.
- Thời gian timeout cho SCIP, LSP mỗi task (mặc định hiện tại: SCIP 900 s trong R1).
- Định dạng file kết quả trung gian và script tổng hợp.
