# Độ phủ lịch sử trên SWE-bench-Live (bước 1 trước khi đo lại GraphDiff, 04/12/2026)

Câu hỏi: tín hiệu lịch sử (Layer 4 GraphDiff) chỉ giúp retrieval khi **hàm gold vừa bị sửa gần đây**. Trên 50 task dev
(SWE-bench, 2023) điều này chỉ đúng ở 13/49 task (xem `tv2_r1_history_graphdiff_2026-12-03.md`, mục chẩn đoán). Dữ liệu
mới hơn (SWE-bench-Live) có độ phủ cao hơn không, có đáng chạy lại R1 history trên đó không?

## Cách làm

- Dữ liệu: `SWE-bench-Live/SWE-bench-Live`, split `verified` (500 task, 100 repo, issue 07/2024–04/2025), tải qua
  datasets-server của Hugging Face. Metadata và clone ở `D:\kltn\swe-live` (ngoài repo).
- Mẫu: 1 task / repo, seed 0, 50 repo. Bỏ 3 repo > 400 MB trên GitHub (haystack, azure-sdk-for-python, litellm) vì
  dung lượng ổ đĩa; 4 repo dùng lại clone có sẵn ở `D:\kltn\rt1-history`. 46 clone đầy đủ lịch sử, 3,0 GB.
- Gold: `extract_gold` của R1 (hàm sở hữu dòng đổi, chỉ file nguồn). "Hàm gold có phủ": trong cửa sổ first-parent N
  commit kết thúc ở `base_commit`, có commit đổi thân hoặc chữ ký hàm gold (diff `ast`, như `why_no_gain.py`).
- Script: `spikes/graphdiff_history/coverage_check.py`; kết quả `coverage_dev50.json`, `coverage_swelive50.json`.
- **Tự kiểm:** chạy lại trên 50 task dev ra đúng 29 (file) và 13 (hàm) như lần chẩn đoán trước.

## Kết quả (mẫu số = task có ít nhất một hàm gold: dev 49, Live 47; khoảng tin cậy Wilson 95%)

| | Dev (SWE-bench, 12 repo) | SWE-bench-Live (50 repo) | Fisher (hàm) |
|---|---|---|---|
| Hàm gold có phủ, cửa sổ 50 commit | 13/49 = 27% [16; 40] | **22/47 = 47% [33; 61]** | p = 0,056 |
| Hàm gold có phủ, cửa sổ 200 commit | 25/49 = 51% [37; 64] | **34/47 = 72% [58; 83]** | p = 0,038 |
| File gold có phủ, 50 / 200 commit | 59% / 84% | 85% / 91% | |
| Khoảng thời gian trung vị của cửa sổ 50 / 200 commit | 24 / 97 ngày | 79 / 303 ngày | |
| Task sửa nhiều file nguồn | 5/50 | **21/50** | |
| Hàm gold có phủ ở task nhiều file (cửa sổ 50) | 3/5 | 13/21 | |

Không task nào có ít hơn 50 commit trước `base_commit`.

## Đọc kết quả

1. **Độ phủ cao hơn nhưng chưa qua ngưỡng đề xuất.** Với cửa sổ 50 commit như R1, SWE-bench-Live đạt 47%, dưới ngưỡng
   50% đã đề xuất trước khi đo; chênh lệch với dev ở biên ý nghĩa (p = 0,056). Cửa sổ 200 commit đạt 72%.
2. Một phần chênh lệch đến từ **tốc độ commit**: repo trong Live nhỏ hơn và ít commit hơn, nên 50 commit trải 79 ngày
   thay vì 24. So theo commit là so hai khoảng thời gian khác nhau; cửa sổ theo thời gian sẽ công bằng hơn.
3. Cửa sổ rộng hơn tăng độ phủ nhưng cũng tăng số file "nóng" cạnh tranh với gold (yếu tố 2 của chẩn đoán), nên 72%
   không có nghĩa là R1 sẽ tốt hơn. Đây là điều R1 history trên Live phải đo, không suy ra được từ độ phủ.
4. **Phát hiện phụ quan trọng cho đề tài:** 21/50 task Live sửa nhiều file nguồn, so với 5/50 ở dev. Mục tiêu của VGAR
   là bug nhiều file; tập dev hiện tại gần như không đo được điều đó, còn Live thì có.

## Giới hạn

- 50 task, 1 task / repo, một lần lấy mẫu. Bỏ 3 repo lớn nên lệch về repo nhỏ.
- "Có phủ" dùng diff `ast`, chưa lọc refactor bằng RefactoringMiner như `graphdiff` thật.
- Độ phủ là điều kiện cần, không đủ: chưa chạy retrieval nào trên Live.
- Cửa sổ 200 commit được thêm như phân tích độ nhạy; không chọn cửa sổ dựa trên số này.
