# M2: làm sạch gold patch SWE-bench bằng GraphDiff `ast` (04/12/2026)

Câu hỏi: nhãn gold mà R1/I1 dùng để chấm có lẫn edit không thiết yếu (chỉ docstring, chỉ comment/định dạng) không,
và làm sạch thì số đo có đổi không? Đây là phép đo M2 trong danh sách 6 phép đo cho GraphDiff (Layer 4).

## Cách làm

- 50 task dev (`~/rt1/data/manifests/w10-dev-50-gold.json`), gold của R1 lưu trong `~/rt1/results/r1_hist_none/tasks`.
  Gold của R1 (`extract_gold`) là **mọi hàm/method có ít nhất một dòng thay đổi** trong file nguồn (`is_source`).
- File trước: `git show <base_commit>:<path>` từ các clone đầy đủ ở `D:\kltn\rt1-history`. File sau: áp gold patch
  bằng `patched_source` (cùng hàm R1 dùng).
- Mỗi hàm gold được phân loại bằng `diff_python_ast` (GraphDiff L4-4): `behaviour` (thân hoặc chữ ký đổi, hoặc bị xoá),
  `docstring` (chỉ docstring đổi), `cosmetic` (cây `ast` giống hệt: comment, dòng trống, định dạng).
  Gold đã làm sạch = chỉ giữ `behaviour`; file bị bỏ khi không còn hàm `behaviour` và code mức module không đổi.
- Chấm lại R1 (6 arm graph + bm25/grep/neighbor) với gold gốc và gold đã làm sạch.
- Script: `spikes/gold_cleaning/clean_gold.py`; kết quả: `spikes/gold_cleaning/gold_cleaning_r1_hist_none.json`.

## Kết quả

| | Số lượng |
|---|---|
| File trong 50 gold patch | 58, **tất cả là file nguồn** (SWE-bench tách test ra `test_patch` riêng) |
| Hàm gold | 70: **70 `behaviour`**, 0 `docstring`, 0 `cosmetic` |
| Task có hàm gold bị bỏ / file gold bị bỏ | **0 / 0** |
| Task không có hàm gold (chỉ đổi code mức module) | 1 |

Toàn bộ edit `ast` trong 58 file: 74 MODIFIED (64 chỉ thân, 5 chữ ký + thân, 1 chữ ký + docstring, 4 chỉ docstring),
5 ADDED, 1 REMOVED, 9 file đổi code mức module. 4 edit chỉ docstring đều là **docstring của class** (`RidgeCV`,
`RidgeClassifierCV`, `GridSearchCV`, `RandomizedSearchCV`); gold của R1 chỉ tính hàm/method nên chúng vốn không là gold.

Vì gold không đổi, mọi chỉ số R1 (và I1, vốn lấy hạt giống từ cùng gold patch) **giữ nguyên**.

**Tự kiểm:** chấm lại bằng gold gốc khớp số đã lưu ở `file_recall@5` và `function_recall@5` cho mọi task và arm.
17 lệch nhỏ chỉ ở `function_mrr` khi hàm gold ở hạng rất sâu (ví dụ 1/692 so với 1/690), do cách dựng lại danh sách
từ `rank_order`; không ảnh hưởng kết luận. Bộ phân loại được kiểm trên ví dụ dựng sẵn (ra đủ `docstring`,
`cosmetic`, `behaviour`, kể cả hàm lồng).

## Kết luận

1. **Không có nhiễu để làm sạch** trên 50 task dev: gold patch SWE-bench đã tối giản do cách bộ dữ liệu được tuyển
   chọn (test tách riêng, patch do người duyệt), và cách R1 gán gold (chỉ hàm/method sở hữu dòng đổi) đã loại phần
   docstring của class.
2. **M2 cho kết quả âm:** GraphDiff không giúp làm sạch dữ liệu đánh giá trên SWE-bench. Đồng thời đây là bằng chứng
   số đo R1/I1 hiện tại **không bị nhiễu bởi đáp án**.
3. Giá trị làm sạch dữ liệu của GraphDiff chỉ còn ở dữ liệu khai thác từ **commit thô** (lịch sử, như R1 history và
   bộ GD1), không phải ở gold patch đã tuyển chọn.

## Giới hạn

- Chỉ 50 task dev; chưa chạy trên tập held-out hay SWE-bench đầy đủ.
- `ast` không phân biệt "đổi tên hàm" với "xoá + thêm": 1 REMOVED và 5 ADDED được tính là hành vi.
  RefactoringMiner (cần Java) chưa chạy; với patch nhỏ như vậy khả năng có refactor thuần là thấp.
- Thay đổi comment nằm **trong** một hàm cũng có thay đổi hành vi không được tách riêng: hàm vẫn là gold (đúng).
