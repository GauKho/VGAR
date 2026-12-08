# Thiết kế: mở rộng vòng hai cho bug nhiều file (08/12/2026)

> Trạng thái: **bản nháp, chờ duyệt**. Nguồn: kết quả SWE-bench-Live giai đoạn 1
> (`docs/status/tv2_swelive_stage1_2026-12-07.md`), review retrieval 22/11 (`docs/status/tv2_retrieval_review_2026-11-22.md`),
> protocol freeze R1 (`docs/protocol_freeze_r1_heldout.md`, chưa ký, chưa tag).

## 1. Mục đích và lý do

Đề tài nhắm tới **bug phải sửa nhiều file**. Trên Live, với 149 task nhiều file có ít nhất 2 file gold:
- file gold **đầu tiên** đứng ở thứ hạng trung vị **2** (tốt);
- các file gold **còn lại** (479 file):
  - chỉ 49 file nằm trong top 5;
  - **215 file (45%) không có trong 100 mục đầu** (100 mục này phủ khoảng 33 file);
  - 87 file nằm sau hạng 20;
- 140/215 file bị sót nằm khác thư mục với file gold đầu tiên;
- chỉ 18,5% task nhiều file có đủ mọi file gold trong ngữ cảnh 4000 token.

Kết quả Live chỉ lưu 100 mục đầu, trong khi retrieval giữ tới 6000 ứng viên (`max_candidates`). Vì vậy chưa biết file bị
sót **không có trong danh sách ứng viên** (đi 2 bước từ anchor, `max_hops=2`, không tới) hay **có nhưng bị xếp thấp**.
Bước 1 phải tách được hai trường hợp này. Giả thuyết: các file gold còn lại nằm **gần file gold đầu tiên** trên
graph, chứ không gần anchor. Vì vậy, đi tiếp từ các kết quả tốt nhất sẽ với tới chúng.

Review 22/11 không còn đòn bẩy lớn: R1 đã bị bác, R2 đã sửa (lợi nhỏ), R3 chỉ ảnh hưởng phần đóng gói.

## 2. Mục tiêu, ngoài phạm vi, điều không được xảy ra

**Mục tiêu:** tăng `file_all_gold@10` và `packed_all_gold_files_in_context` của nhóm nhiều file, đo trên held-out R1.

**Ngoài phạm vi:**
- tìm kiếm văn bản (BM25/embedding) làm thành phần xếp hạng: người dùng đã loại;
- sửa phần đóng gói (R3 của review 22/11);
- đổi cấu hình server mặc định trước khi có kết quả held-out.

**Không được xảy ra (dù số nhiều file có tăng):**
- Chỉnh trên dữ liệu held-out, hoặc chỉnh theo số Live.
- Nhóm một file của dev giảm rõ: CI của hiệu chứa toàn số âm.
- Khi cờ tắt, `ranking_config_hash` và kết quả các cánh cũ thay đổi.

## 3. Ràng buộc

- **Dữ liệu (người dùng chọn a1):**
  - Chỉnh trên **28 task nhiều file của split dev** (208 task dev, luật `sha256_instance_id_first8hex_mod100_lt40_dev_v1`).
    Trong 28 task này có 5 task thuộc dev 50.
  - Kiểm "không hỏng nhóm một file" trên dev 50.
  - Chấm trên **42 task nhiều file của held-out R1**, trong lượt held-out duy nhất.
  - Theo repo, 28 task gồm: django 13, xarray 3, pylint 3, sphinx 3, sympy 3, astropy 2, matplotlib 1.
- **Freeze R1 phải được sửa trước khi ký**, gồm: thêm cánh mới, thêm chỉ số chính cho nhóm nhiều file, ghim lại
  `builder_hash` và `ranking_config_hash`.
  - Giá trị `7af65aa5…` trong bản nháp đã cũ, vì code builder đã đổi sau 17/11 (TSG mặc định, sửa grounding). Phải ghim
    lại khi tag, dù có làm thiết kế này hay không.
  - **Việc ký là của nhóm.**
- Build graph giống freeze: không bật layer. Ngân sách 12.000 (chính trong freeze), báo thêm 4000.
- Tuân theo quy tắc MCP build-server: không in ra stdout, mỗi module một logger, docstring có Args.

## 4. Các cách đã cân nhắc

| Cách | Trạng thái | Lý do |
|---|---|---|
| 1. Chẩn đoán: file gold bị sót nối với file gold đầu / anchor qua cạnh nào, mấy bước | **Làm, bước đầu tiên** | Chọn loại cạnh dựa trên dữ liệu thay vì đoán; là điều kiện dừng của bước 2 |
| 2. Mở rộng vòng hai từ các kết quả đầu bảng | **Làm** (người dùng chọn) | Khớp hiện tượng file đầu trúng sớm; cùng ý với CoSIL/LocAgent |
| 3. Bật các cờ RT-1 có sẵn (`use_component_dependents`, `use_variable_references`, `use_trace_component`), `max_hops=3` | **Làm, làm nhánh đối chứng** | Không viết code; cho biết lợi ích đến từ "đi từ kết quả tốt nhất" hay chỉ từ "đi xa hơn" |
| 4. Kết hợp BM25/embedding bằng RRF | Bỏ | Ngoài phạm vi; làm nhạt đóng góp của graph |

## 5. Thiết kế

### 5.1 Bước 1: chẩn đoán (script phân tích, không sửa server)

- Tạo manifest 28 task: `prepare_manifest.py --split dev --min-source-files 2 --count 28`. Build graph đúng cấu hình
  freeze, chạy cánh `task_trace` hiện tại.
- Với mỗi task, gọi **G1** là file gold có thứ hạng tốt nhất. Với mỗi file gold khác (file bị sót hoặc đứng thấp), ghi:
  - thứ hạng (theo file) trong **toàn bộ danh sách ứng viên** (`RetrievalResult.candidates`, không chỉ 100 mục đầu), hoặc
    "không phải ứng viên";
  - khoảng cách ngắn nhất trên graph từ một node của G1 tới một node của file đó, cùng các loại cạnh trên đường đi. Đo
    theo hai hướng, tối đa 3 bước, gồm CALLS, IMPORTS, MAY_CALL, kế thừa, READS/đọc chung biến, CONTAINS;
  - khoảng cách tương tự từ tập anchor;
  - có cùng component hay cùng thư mục hay không.
- Task không có file gold nào trong danh sách thì không có G1. Với các task này, chỉ đo khoảng cách từ anchor, và báo số
  task như vậy riêng (lựa chọn của Claude).
- Đầu ra: `docs/status/tv2_multifile_diagnosis_2026-12-XX.md`, gồm bảng phân bố khoảng cách và loại cạnh. Script đặt
  trong `spikes/multifile_diagnosis/`.
- **Điều kiện dừng:** nếu dưới **30%** file gold bị sót nằm trong 1–2 bước từ G1 thì dừng, báo người dùng, không làm
  bước 2.
- **Điểm quyết định:** nếu phần lớn file gần G1 **đã là ứng viên nhưng bị xếp thấp**, thì chỉ thêm node mới (5.2) không
  giúp được. Khi đó, vòng hai phải **cộng điểm** cho các ứng viên cũ nằm cạnh các kết quả đầu bảng. Claude báo kết quả và
  xin người dùng chọn cách nào trước khi làm bước 2.

### 5.2 Bước 2: cờ mở rộng vòng hai

- Thêm vào `RetrievalConfig`:
  - `use_result_expansion: bool = False`;
  - `expansion_seeds: int` (số mục đầu bảng dùng làm điểm xuất phát mới);
  - `expansion_relations`: tập loại cạnh, lấy từ kết quả bước 1.
- Ghi các giá trị tắt vào `RT1_FLAG_DEFAULTS`, để hash của các cấu hình cũ không đổi.
- Luồng chạy, trong `retrieve()`:
  1. Chấm điểm và xếp hạng như hiện tại.
  2. Lấy `expansion_seeds` mục đầu bảng làm điểm xuất phát.
  3. Đi 1 bước theo `expansion_relations`.
  4. Node mới có `confidence` = confidence của seed × confidence của cạnh × hệ số giảm, kèm rationale
     `RESULT_EXPANSION`. Nếu điểm quyết định ở 5.1 chọn cách cộng điểm, thì ứng viên cũ nằm cạnh seed cũng được nâng
     `confidence` lên mức đó (lấy giá trị lớn hơn).
  5. Gộp với các ứng viên cũ, rồi chấm điểm lại bằng chính công thức hiện tại.
- Số ứng viên vẫn bị chặn bởi `max_candidates`, không thêm giới hạn mới.
- Giá trị `expansion_seeds` và hệ số giảm được chọn trên **28 task dev**, trong một lưới nhỏ (tối đa 6 cấu hình) khai báo
  trước khi chạy.

### 5.3 Bước 3: các nhánh đối chứng (cùng lượt chạy trên 28 task dev và dev 50)

| Nhánh | Cấu hình |
|---|---|
| `task_trace` | Hiện tại, là baseline |
| `task_trace_hops3` | `max_hops=3` |
| `task_trace_rt1_flags` | `use_component_dependents`, `use_variable_references`, `use_trace_component` bật |
| `task_trace_expand` | Cờ mới, giá trị chọn ở 5.2 |

Thêm các nhánh vào `retrieval_variants.GRAPH_ARM_SPECS` và chạy qua `run_r1_ablation.py`, như các cánh hiện có.

### 5.4 Chấm điểm

- **Trên dev (dùng để chọn):**
  - nhóm nhiều file: `file_all_gold@10`, `packed_all_gold_files_in_context`, `file_recall@10`;
  - dev 50: kiểm không hỏng (`file_recall@5`, `function_mrr`).
- **Đưa vào freeze R1 (lượt held-out):**
  - thêm cánh `task_trace_expand` với đúng cấu hình đã chọn;
  - họ kiểm định mới "nhiều file" gồm 2 cặp × 2 metric trên 42 task nhiều file: `task_trace_expand` − `task_trace`, với
    `file_all_gold@10` và `packed_all_gold_files_in_context`;
  - dùng bootstrap ghép cặp và Holm trong họ này. Họ chính 24 phép kiểm của freeze giữ nguyên.
- **Live:** chỉ để tham chiếu mô tả, và ghi rõ Live đã được dùng để chẩn đoán.

## 6. Người dùng đã quyết

- Hướng làm: 1 → 2, kèm 3 làm đối chứng.
- Dữ liệu theo phương án a1: chỉnh trên 28 task dev nhiều file, chấm trên held-out R1.
- Không dùng tìm kiếm văn bản.

## 7. Các lựa chọn của Claude (người dùng kiểm khi đọc)

- Ngưỡng dừng 30% ở bước 1.
- Lưới chọn tham số tối đa 6 cấu hình.
- Họ kiểm định "nhiều file" tách riêng khỏi 24 phép kiểm cũ, có Holm riêng.
- Kiểm không hỏng trên dev 50, không trên cả 208 task dev, vì graph của dev 50 đã có sẵn.
- Ngân sách 12.000 là chính, theo freeze.
- Task không có G1 thì chỉ đo khoảng cách từ anchor.

## 8. Để người thực hiện quyết

- Vị trí chính xác trong `retrieve()` và cách tái dùng `_walk` cho vòng hai.
- Hệ số giảm mặc định khi khai báo lưới.
- Định dạng bảng chẩn đoán.

## 9. Rủi ro

- 28 task là ít, nên tham số chọn ra có thể không tổng quát. Lưới nhỏ và đánh giá held-out là để giới hạn rủi ro này.
- Mở rộng làm tăng số ứng viên, có thể đẩy file gold đầu tiên xuống. Theo dõi `file_mrr`.
- Ghim lại `builder_hash` khi tag freeze làm cho các số R1 dev cũ (tính trên hash `7af65aa5…`) không còn cùng hash với
  lượt held-out. Cần chạy lại dev trên commit tag trước khi chạy held-out, như freeze đã yêu cầu.
