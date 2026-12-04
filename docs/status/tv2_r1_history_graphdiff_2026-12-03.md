# R1 với lịch sử commit: none / raw / graphdiff, 03/12/2026

Mục đích: lấy số cho tiêu chí 2 của Milestone 4 (proposal §14: GraphDiff "có lợi cho bước sau, hoặc ghi lại
trường hợp không có lợi"). Bước sau ở đây là retrieval của `get_related_context` (tín hiệu
`recent_change_frequency`, trọng số 0,1).

## Cách chạy

- 50 task dev (`~/rt1/data/manifests/w10-dev-50-gold.json`), arm `task_trace`, WSL, code của working tree hiện tại.
  Cờ: `--allow-fallback-counter --prune`, cửa sổ lịch sử 50 commit first-parent tính từ `base_commit`.
- Ba nhánh: `none` (không có tín hiệu lịch sử), `raw` (số commit chạm vào file), `graphdiff` (số commit có edit
  đã kiểm trên node: bỏ refactor, docstring, file test).
- Lịch sử: clone đầy đủ 12 repo ở `D:\kltn\rt1-history`. RefactoringMiner 3.2.0 chạy trước trên Windows
  (`spikes/graphdiff_history/precompute_rm.py`). RM chạy `-c` trên từng commit, vì cửa sổ first-parent
  gần như toàn commit merge của PR mà `-bc` bỏ qua: trên astropy, `-bc` chỉ khớp 3/50 commit.
  Kết quả: 1 586 commit có output, 3 commit lỗi do giới hạn của RM (NPE, quá 600 giây, hết bộ nhớ) nên
  rơi về `ast`. Trong WSL, `VGAR_REFACTORINGMINER_OUTPUT` trỏ vào thư mục này. Đã kiểm trên 12 task đầu:
  406/406 commit có sửa `.py` dùng detector `refactoringminer`.
- Cả ba nhánh: 50/50 SUCCEEDED. Kết quả ở `~/rt1/results/r1_hist_{none,raw,graphdiff}`.
  So sánh: `spikes/graphdiff_history/r1_history_compare.json` (`--compare-history`, cặp X − none) và
  `spikes/graphdiff_history/compare_gd_raw.py` (cặp graphdiff − raw, bootstrap 2 000 lần, seed 0).

## Kết quả

Trung bình (n = 50 task cho file, 49 cho hàm):

| Chỉ số | none | raw | graphdiff |
|---|---|---|---|
| file recall@1 | 0,337 | 0,297 | **0,357** |
| file recall@3 | 0,583 | **0,623** | 0,543 |
| file recall@5 / @10 | 0,723 / 0,818 | 0,723 / 0,818 | 0,723 / 0,818 |
| function recall@3 | 0,222 | **0,250** | 0,247 |
| function recall@5 | 0,311 | 0,311 | **0,335** |
| function recall@10 | 0,440 | 0,440 | 0,444 |
| file MRR | 0,512 | 0,508 | 0,513 |
| function MRR | 0,240 | 0,233 | 0,249 |

Chênh lệch theo cặp (khoảng tin cậy 95% bằng bootstrap, W/L = số task tốt hơn / kém hơn):

| Chỉ số | raw − none | graphdiff − none | graphdiff − raw |
|---|---|---|---|
| file recall@1 | −0,040 [−0,10; 0] 0/2 | +0,020 [0; +0,06] 1/0 | +0,060 [0; +0,14] 3/0 |
| file recall@3 | +0,040 [−0,04; +0,12] 3/1 | −0,040 [−0,10; 0] 0/2 | −0,080 [−0,18; 0] 1/5 |
| function recall@5 | 0 | +0,025 [0; +0,07] 2/0 | +0,025 [0; +0,07] 2/0 |
| file MRR | −0,003 [−0,04; +0,03] 9/5 | +0,002 [−0,02; +0,03] 2/7 | +0,005 [−0,04; +0,05] 7/11 |
| function MRR | −0,007 [−0,04; +0,02] 10/12 | +0,008 [−0,02; +0,04] 6/18 | +0,015 [−0,01; +0,05] 16/10 |

## Kết luận

1. **Không có lợi đo được trên 50 task dev.** Mọi khoảng tin cậy đều chứa 0. Mỗi chênh lệch chỉ đến từ 1–5 task.
   Lịch sử làm đổi thứ hạng ở 49–50/50 task, nhưng chỉ xáo trộn trong top 3–5: recall@10 và @20 gần như
   không đổi. Điều này khớp với trọng số 0,1 của tín hiệu.
2. **graphdiff so với raw:** đẩy file đúng lên hạng 1 ở 3 task, nhưng đẩy file đúng ra khỏi top 3 ở 5 task.
   MRR cộng lại gần bằng 0. Không thể nói làm sạch lịch sử bằng GraphDiff giúp retrieval.
3. **Tiêu chí 2 của Milestone 4: đóng theo nhánh "ghi lại trường hợp không có lợi".** Đóng góp GraphDiff chỉ còn
   dựa trên tiêu chí 1 (edit chính xác hơn: ast+RM F1 0,94 trên 68 commit, đo 14/11).
4. **Hệ quả cho các việc khác** (theo bảng quyết định đã thống nhất):
   - L4-3 (phát hiện commit lẫn lộn): làm ở mức đủ yêu cầu §7.3, đánh giá trên commit lẫn lộn nhân tạo, ưu tiên thấp.
     Không cần thêm lần R1 với `w3` bật.
   - `co_change` trong Lift: tín hiệu lịch sử yếu trên tập này, nên không ưu tiên.
   - Server MCP: giữ lịch sử tắt trong `get_related_context`. Demo không đổi vì repo demo chỉ có 1 commit.

## Ghi chú phụ

- graphdiff − raw: `native_context_items` −3,2 [−5,3; −1,2] và `native_frontier_in_context` −0,04 [−0,09; −0,01].
  Nghĩa là ngữ cảnh native gói ít item hơn. Có thể vì graphdiff đẩy hàm dài hơn lên đầu. Chưa kiểm.

## Giới hạn

- 50 task dev, một lần chạy, không hiệu chỉnh cho nhiều phép so sánh. Không phải tập held-out.
- Chỉ đo với trọng số 0,1 và cửa sổ 50 commit. Chưa thử trọng số khác hay cửa sổ dài hơn, và cũng không nên thử
  trên tập dev này rồi báo như kết quả chính.
- raw đếm theo file, graphdiff đếm theo node. Hai nhánh khác nhau ở cả việc làm sạch lẫn đơn vị đếm, nên chưa tách
  được nguyên nhân. Điều này không đổi kết luận, vì tổng hiệu ứng đã gần 0.
- Chế độ chạy RM trực tiếp (`_live`, `-bc` trong `src/vgar/graph/refactorings.py`) vẫn còn lỗi bỏ qua commit merge.
  R1 lần này không bị ảnh hưởng vì dùng output dựng sẵn.
