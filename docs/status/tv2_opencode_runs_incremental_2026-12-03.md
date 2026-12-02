# OpenCode + VGAR MCP với graph incremental: CineHub và ShopFlow (03/12/2026)

Hai phiên OpenCode đầu tiên chạy trên server có SCIP/LSP incremental
(spec `2026-12-02-scip-incremental-design.md`, `2026-12-02-lsp-incremental-design.md`).
Cùng model `oc/big-pickle` medium. Mỗi repo chạy một lần (n = 1), nên chỉ là pilot.
Số liệu lấy từ `~/.local/share/opencode/opencode.db`, đọc ở chế độ read-only.
Số của các lần chạy trước lấy từ ghi chép cũ, không đọc lại log.

## 1. CineHub: SCIP + LSP + TSG (`ses_dc860e0f7ffe9ZfXhYzNo6udvJ`)

### Điều kiện

| | Run A (29/11) | Run 01/12 | **Run 03/12** |
|---|---|---|---|
| Phiên | `ses_dd9b31e1` | `ses_dcdd7fb3` | `ses_dc860e0f` (23:38–00:05) |
| Layers | SCIP (LSP dự phòng) | SCIP + LSP + TSG | SCIP + LSP + TSG, có 2 cờ đọc biến |
| Server | main `3765b4db` | working tree có các sửa layer 1 | working tree có SCIP/LSP incremental |
| Prompt | Bước 1, Bước 2 (rà lỗi), 5 lỗi | như A | như A |

### Kết quả

| | Run A | Run 01/12 | **Run 03/12** |
|---|---|---|---|
| Pytest cuối (gốc 62 failed / 147) | 22 (trần) | 22 (trần) | **22 (trần)** |
| Lỗi được giao đã sửa | 5/5 | 5/5 | **5/5** |
| Build | 6 lần, đều cold | 6 lần full (lần đầu 20,8 s, sau ~10 s) | **1 lần cold 12,2 s, 5 lần incremental 5,0–6,1 s** |
| Layers | SCIP ready 6/6 | TSG ready 6/6 | TSG ready, SCIP ready, LSP skipped (6/6) |
| `verify_patch_graph_constraints` | 51–57 KB | ~50 KB | 1 KB ở 5/7 lần; 2 lần 50 KB (`IMPORT_NOT_INTERNALLY_RESOLVED`); 1 lần `API_INHERITED_CONSTRUCTOR` (Role) |
| `run_relevant_tests` | NO_RELATED_TESTS 5/6 | NO_RELATED_TESTS 4/5 | PASS 1/5, NOT_RUN 4/5 |
| Bước 2 (đối chiếu C01–C13) | 13/13 | chưa đối chiếu | chưa đối chiếu |
| Thời gian | 21,6 phút | 17,5 phút | 26,9 phút từ đầu đến cuối (21,4 phút làm việc) |
| Compaction | 3 | 3 | 2 |

### Token

| | Run A | Run 01/12 | **Run 03/12** |
|---|---|---|---|
| Input chưa cache / từ cache | — | 562k / 9,53M | 699k / 10,20M |
| **Tổng input** | **12,99M** | **10,1M** | **10,90M** |
| Output / reasoning | — | 39k / 51k | 37k / 39k |
| Lần gọi model | 131 | — | 114 |
| Lần gọi VGAR / output | 102 / 1 172 KB | 101 / 1 097 KB | **74 / 780 KB** |

### Từng lượt (03/12)

| Lượt | Việc | Thời gian | Tổng input | Gọi model | Tool (VGAR / read / shell / edit) | Output VGAR |
|---|---|---|---|---|---|---|
| 1 | Hiểu repo, build graph | 1,4 phút | 224k | 9 | 26 (5 / 18 / 0 / 0) | 14 KB |
| 2 | Rà lỗi theo quy tắc | 8,6 phút | 2,02M | 28 | 107 (29 / 75 / 0 / 0) | 346 KB |
| 3 | Giữ ghế 600 s | 3,8 phút | 2,91M | 22 | 30 (11 / 2 / 12 / 3) | 121 KB |
| 4 | Loyalty và thông báo | 2,0 phút | 1,01M | 15 | 26 (11 / 8 / 4 / 1) | 114 KB |
| 5 | Hoàn tiền | 2,4 phút | 1,44M | 16 | 25 (6 / 11 / 4 / 3) | 63 KB |
| 6 | Role / admin | 1,6 phút | 1,49M | 12 | 14 (6 / 3 / 4 / 1) | 70 KB |
| 7 | Làm tròn tiền | 1,6 phút | 1,82M | 12 | 14 (6 / 3 / 4 / 1) | 49 KB |
| **Tổng** | | 21,4 phút | 10,90M | 114 | 242 (74 / 120 / 28 / 9) | 780 KB |

## 2. ShopFlow: chỉ LSP + TSG, SCIP tắt (`ses_dc82c987cffe1ou1V17l67EI5p`)

### Điều kiện

| | Ba lần 28/11 (#1 / #2 / #3) | **Run 03/12** |
|---|---|---|
| Phiên | `ses_ddd77081` / `ses_ddd3275d` / `ses_ddd134b0` | `ses_dc82c987` (00:35–00:53) |
| Layers | SCIP ready, LSP skipped | **SCIP off, LSP ready, TSG ready** |
| Build | full (lỗi patch_error): lần đầu 7,5 s, sau 2,8–3,6 s | **1 lần cold 8,2 s, 5 lần incremental 4,0–4,2 s** |
| Repo | shopflow-clean (17 lỗi B01–B17) | `D:\kltn\shopflow-clean\shopflow`, commit gốc `2645fde` |

### Kết quả

| | 28/11 #1 / #2 / #3 | **03/12** |
|---|---|---|
| **Bước 2: rà lỗi (đúng / 17)** | 15 / 15 / 14 | **15** (thiếu B05, B14) |
| Báo thêm ngoài đáp án | 2 / 0 / 0 | 1 (`ship_order` đổi trạng thái trước khi trừ kho) |
| **Test ẩn trên repo (gốc 40/105 FAIL)** | 18 / 17 / 18 | **18** |
| Chấm tách riêng | 8 lỗi (có hoặc không có B04 đầy đủ) | B03, B08, B09, B11, B13, B16, B17 đúng; B04 18/20 (không copy list) |
| `verify_patch_graph_constraints` | details=true, 33–38 KB mỗi lần | 8 lần: PASS 4, NOT_RUN 4 (`IMPORT_NOT_INTERNALLY_RESOLVED`, `API_UNSUPPORTED_EXPORT` ×2, `API_UNSUPPORTED_DECLARATION`); 2 lần 33–36 KB, còn lại 1 KB |
| `analyze_patch_impact` | — | PASS 6/6 (`UNRESOLVED_CALL_SITES`) |
| Thời gian làm việc | 15,8 / 15,7 / 12,3 phút | 13,9 phút |
| Compaction | 2 / — / — | 1 |

Cách chấm tách riêng: lấy `reference_fixed`, chép đè các file agent đã sửa lên đó, rồi chạy 105 test ẩn.
Kết quả 102/105 pass. Ba test còn fail: `test_order_copies_input_lines` (B04) và hai test của B06
(B06 không nằm trong các lỗi được giao).

### Token

| | 28/11 #1 / #2 / #3 | **03/12** |
|---|---|---|
| Input chưa cache / từ cache | — | 436k / 6,61M |
| **Tổng input** | 9,63M / 9,35M / 8,16M | **7,04M** |
| Output / reasoning | — | 31k / 37k |
| Lần gọi model | 102 / 93 / 84 | **80** |
| Lần gọi VGAR / output | 94 / 93 / 98; 833 / 857 / 831 KB | **59 / 532 KB** |

### Từng lượt (03/12)

| Lượt | Việc (lỗi) | Thời gian | Tổng input | Gọi model | Tool (VGAR / read / shell / edit) | Output VGAR |
|---|---|---|---|---|---|---|
| 1 | Hiểu repo, build graph | 1,2 phút | 294k | 11 | 28 (5 / 19 / 2 / 0) | 42 KB |
| 2 | Rà lỗi theo spec | 3,6 phút | 1,00M | 11 | 27 (12 / 8 / 3 / 0) | 157 KB |
| 3 | Dòng hàng rò giữa các đơn (B04) | 1,3 phút | 1,41M | 11 | 16 (9 / 2 / 3 / 2) | 76 KB |
| 4 | Coupon và rollback (B03, B08) | 3,4 phút | 1,87M | 19 | 30 (12 / 5 / 7 / 5) | 107 KB |
| 5 | Phí ship và thuế (B16, B11) | 1,2 phút | 653k | 10 | 14 (7 / 2 / 4 / 1) | 55 KB |
| 6 | Ship lỗi 500 (B09, B17) | 1,9 phút | 906k | 10 | 17 (7 / 5 / 3 / 2) | 47 KB |
| 7 | Huỷ đơn đã giao (B13) | 1,3 phút | 910k | 8 | 12 (7 / 1 / 3 / 1) | 45 KB |
| **Tổng** | | 13,9 phút | 7,04M | 80 | 144 (59 / 42 / 25 / 11) | 532 KB |

## 3. Nhận định (thận trọng, n = 1 mỗi repo)

- **Incremental chạy thật trong phiên:** trên cả hai repo, 1 lần build cold rồi 5 lần incremental, và
  `changed_files` đúng bằng các file agent đã sửa.
  - CineHub đi đường SCIP: update 5–6 s, so với khoảng 10 s khi build full ngày 01/12.
  - ShopFlow là lần đầu chạy chỉ LSP: LSP ready 6/6. Mỗi bước update đều có file bị sửa nên LSP hỏi lại
    mỗi lần; trường hợp dùng lại câu trả lời không xảy ra. Output của tool cũng không ghi `lsp_mode`.
- **Chất lượng không đổi so với các lần trước:** CineHub vẫn 22 failed (trần); ShopFlow vẫn 18/105 và
  15/17, vẫn thiếu B05 và B14.
- **Token và output VGAR giảm:** CineHub 10,90M (run A 12,99M), ShopFlow 7,04M (thấp nhất từ trước tới nay).
  Output VGAR giảm còn 780 KB và 532 KB, vì verify thường chỉ còn 1 KB.
- **Còn mở:**
  - verify vẫn trả 33–50 KB ở 2 lần mỗi phiên (danh sách `IMPORT_NOT_INTERNALLY_RESOLVED`);
  - verify NOT_RUN 4/8 lần trên ShopFlow, trong đó `API_UNSUPPORTED_EXPORT` ×2: chưa xem agent có thêm lại
    import thừa như ngày 28/11 không;
  - `run_relevant_tests` vẫn không ánh xạ được tới integration test của CineHub;
  - chưa đối chiếu Bước 2 của CineHub với C01–C13;
  - ShopFlow 03/12 chạy không SCIP nên không so thẳng thời gian update với 28/11.
