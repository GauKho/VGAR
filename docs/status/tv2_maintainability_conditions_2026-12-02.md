# Tối ưu code cho bảo trì lâu dài: dựa vào yếu tố nào, và coding agent cần điều kiện gì (02/12/2026)

Chế độ: phân tích (academic-paper, dạng research brief, chưa phải bản thảo chương). Đầu vào: báo cáo
`tv2_experiment_design_brief_2026-12-02.md` và mã nguồn hiện tại trên nhánh `tv2/batch6-scip-default`.
Mọi nhận định về hệ thống đều kèm vị trí trong code.

## 1. Trả lời ngắn

"Code tối ưu" để **bảo trì lâu dài** không có nghĩa là chạy nhanh nhất. Nó có nghĩa là bản sửa
(1) **đúng**, (2) **sửa đúng gốc** chứ không vá triệu chứng, (3) **không phá cấu trúc**: đúng kiến trúc,
giữ API, không tạo phụ thuộc vòng, và (4) **không làm code khó hiểu và khó sửa hơn**: không tăng độ phức tạp,
độ ghép nối hay code trùng lặp.

Một coding agent không cần đạt được điều này ngay lần sinh đầu tiên. Nó đạt được nếu harness cho nó
**tín hiệu phản hồi phân biệt được** bản tốt với bản xấu, kèm **ngân sách để thử lại**. Báo cáo trước
đã nói "hiệu quả = chi phí + chất lượng". Tài liệu này làm rõ phần **chất lượng của bản vá**.

Hệ thống VGAR đã có đủ khung vòng lặp: anchor → context → impact → verify → test → xếp hạng ứng viên.
Khung này đã đo được (1) và (3). Nó đo yếu (2), vì phụ thuộc chất lượng test. Nó **chưa đo (4)**:
lint và typecheck luôn ở trạng thái `NOT_RUN`, và chưa có metric phức tạp, ghép nối hay trùng lặp nào
đi vào `score(patch)`.

## 2. Tối ưu cho bảo trì dựa vào những yếu tố nào

### 2.1 Cơ sở lý thuyết

| Yếu tố | Nội dung | Nguồn |
|---|---|---|
| Năm đặc tính con của khả năng bảo trì | modularity, reusability, analysability, modifiability, testability | ISO/IEC 25010 |
| Định luật tiến hoá | phần mềm được dùng thì phải đổi liên tục, và độ phức tạp tăng dần nếu không có công sức chủ động để giảm | Lehman (1980) |
| Che giấu thông tin | chia module theo những quyết định dễ thay đổi, để một thay đổi chỉ chạm một module | Parnas (1972) |
| Nợ kỹ thuật | bản sửa "nhanh" hôm nay thành chi phí phải trả lãi ở các lần sửa sau | Cunningham (1992) |
| Đo được bằng metric | độ phức tạp chu trình (McCabe, 1976); ghép nối và kết dính (CBO, LCOM; Chidamber & Kemerer, 1994) | McCabe; C&K |
| Refactoring | đổi cấu trúc mà giữ hành vi, phân biệt rõ với sửa hành vi | Fowler (2018) |

### 2.2 Áp vào một bản vá do agent sinh ra

Từ các yếu tố trên, rút ra năm tiêu chí cho **một patch**. Mỗi tiêu chí đều kiểm được bằng máy:

| # | Tiêu chí của patch | Đặc tính ISO 25010 | Kiểm bằng gì |
|---|---|---|---|
| Q1 | Đúng hành vi: test đang fail chuyển sang pass, không có test nào hồi quy | (điều kiện tiên quyết) | test trước/sau |
| Q2 | Sửa ở gốc: sửa tại điểm chung mà mọi đường gọi lỗi đều đi qua, thay vì chèn điều kiện ở từng caller | modifiability, analysability | đồ thị gọi + impact |
| Q3 | Giữ ranh giới: không có import bị cấm, không tạo vòng phụ thuộc, không đổi public API, không mất Port | modularity | kiểm ràng buộc trên đồ thị |
| Q4 | Không tăng độ phức tạp hay ghép nối, không thêm code trùng lặp | analysability, reusability | metric delta trước/sau |
| Q5 | Giữ bất biến ngữ nghĩa ngoài phạm vi test | testability | invariant (Daikon, L5) |

Q2 gắn trực tiếp với **mục tiêu đa file** của đề tài. Vá triệu chứng thường chỉ sửa một file. Sửa gốc thì
thường phải nhìn nhiều file: callee chung và các caller bị ảnh hưởng.

## 3. Điều kiện cho coding agent, theo từng bước của pipeline

| Bước | Điều kiện cần | VGAR đang có | Trạng thái |
|---|---|---|---|
| C1. Từ issue tới symbol | issue phải neo được vào đúng symbol, không bị nhiễu | `find_task_anchors` (`src/vgar/mcp/servers/graph_server.py:205`) | có; nhiễu anchor từng là nguyên nhân recall bằng 0 (W5–W6) |
| C2. Đồ thị đúng và mới | đồ thị phản ánh code **sau mỗi lần sửa**; cập nhật incremental phải cho kết quả bằng build lại | `build_or_update_graph` (`graph_server.py:511`), TSG incremental, SCIP | có: 24/24 bằng nhau trên django (TSG); SCIP vẫn build lại toàn bộ |
| C3. Context đa file | context phải chứa **tất cả** file gold, kể cả các file chỉ nối qua caller/callee | `get_related_context`, `get_callers`/`get_callees`, `explain_dependency_path` | có công cụ, **chưa đo** trên tập đa file (min2), xem báo cáo trước §3 |
| C4. Oracle đúng | có test tái hiện lỗi; test đủ mạnh để loại bản vá sai | `run_relevant_tests` (`execution_server.py:98`) chạy trước/sau trên bản sao; `previously_failing_tests_fixed` | có, nhưng **test yếu là rủi ro thật** (xem bên dưới) |
| C5. Ràng buộc kiến trúc | phát hiện vi phạm schema, API, import bị cấm, vòng import, Port | `verify_patch_graph_constraints` (`graph_server.py:620`), `verification_provider.py:187-194` | có |
| C6. Đo chất lượng bảo trì | metric delta Q4 cho từng ứng viên | `arch_lift.py:389-390` tính cohesion/coupling theo component, nhưng **không đưa vào ranking** | **thiếu** |
| C7. Vòng lặp harness | nhiều ứng viên; phản hồi có cấu trúc; tiêu chí dừng; ngân sách | `rank_patch_candidates` (`graph_server.py:663`), cổng `eligible` (`ranking_provider.py:89`) | có khung; chính sách thử lại thuộc phía host/agent |

**Về C4 (test yếu).** Wang, Pradel và Liu (2026) cho thấy 29.6 % patch "plausible" trên SWE-bench Verified
có hành vi khác patch gốc, và tỉ lệ resolved bị thổi lên 6.2 điểm phần trăm. Nguyên nhân là chỉ chạy các file
test mà PR đã sửa. Aleithan et al. (2024) báo cáo 31.08 % patch pass là đáng ngờ do test yếu (theo arXiv v1).
Hệ quả cho VGAR: Q1 một mình **không đủ** làm tín hiệu tối ưu. Cần Q5 (invariant) và test của các caller do
đồ thị chỉ ra (`get_related_tests`).

## 4. Harness tìm "gốc" như thế nào (không cần đúng ngay lần đầu)

Ý của bạn là agent có thể sai ở lần đầu, miễn harness dẫn nó về gốc. Điều đó đúng khi phản hồi có ba tính chất:

1. **Phân biệt được.** Tín hiệu phải khác nhau giữa bản vá gốc và bản vá triệu chứng. Test đơn lẻ thường
   không phân biệt được hai bản này, vì cả hai đều pass. `analyze_patch_impact` + `get_callers` thì phân biệt
   được: bản vá triệu chứng để lại các caller khác vẫn đi qua đường lỗi. Bản vá gốc sửa ở callee chung, nên
   impact phủ được mọi caller.
2. **Định vị được.** Phản hồi phải chỉ ra *ở đâu*, không chỉ báo "fail". `verify_patch_graph_constraints` đã trả
   `reasons` cụ thể (`verification_provider.py:194`). AutoCodeRover (Zhang et al., 2024) cũng cho thấy dùng cấu
   trúc chương trình và định vị lỗi để dựng context làm tăng tỉ lệ giải được issue.
3. **Tích luỹ được.** Lỗi của lần trước phải được ghi lại và đưa vào lần sau. Đây là cơ chế của Reflexion
   (Shinn et al., 2023): phản hồi bằng lời, lưu trong bộ nhớ, không cần cập nhật trọng số.

Vòng lặp đề xuất (dùng các tool đã có):

```
issue → find_task_anchors → get_related_context (+ get_callers depth 2)
  → sinh K ứng viên
  → mỗi ứng viên: analyze_patch_impact → verify_patch_graph_constraints → run_relevant_tests
  → rank_patch_candidates (cổng eligible trước, score sau)
  → nếu không có ứng viên eligible: đưa reasons + caller chưa phủ vào lần sinh tiếp theo
  → dừng khi có ứng viên eligible VÀ (Q4 không tệ hơn) hoặc khi hết ngân sách
```

## 5. Khoảng trống trong code hiện tại

| # | Khoảng trống | Bằng chứng | Hệ quả |
|---|---|---|---|
| G1 | lint và typecheck không bao giờ được đo trong evidence | `src/vgar/repair/patch_evidence.py:337` `_NOT_MEASURED = ("static_typecheck_passed", "lint_passed", ...)`; không thấy nơi nào gán hai trường này trong `ranking_provider.py` | ruff/mypy đã có trong container (A2), nhưng không ảnh hưởng tới xếp hạng |
| G2 | không có metric Q4 trong `score(patch)` | `score_patch` (`patch_evidence.py:375-393`) chỉ cộng tests, schema, architecture, api, semantic, rồi trừ impact | hai bản vá cùng pass sẽ có điểm bằng nhau, dù một bản thêm nhánh `if` trùng lặp |
| G3 | rủi ro impact chỉ nhận 0 hoặc 1 | `_impact_risk` (`patch_evidence.py:396-398`): `port_check` FAIL → 1.0, PASS → 0.0 | không phân biệt bán kính ảnh hưởng nhỏ hay lớn |
| G4 | trọng số mới là tạm thời | `configs/mcp_server/ranking_weights.json`: "provisional, pending team decision" (tests 0.5, schema 0.15, arch 0.1, api 0.15, semantic 0.1, impact 0.2) | chưa có căn cứ thực nghiệm |
| G5 | đường legacy không có semantic | `patch_evidence.py` đặt `semantic_invariant_preserved` là NOT_RUN; chỉ `ranking_provider.combine_semantic` (L5) đo được | hai đường xếp hạng cho kết quả khác nhau |
| G6 | chưa đo context đa file | báo cáo trước §3 | chưa kiểm chứng được C3 |

## 6. Đề xuất tối thiểu (chưa cài đặt, cần nhóm quyết)

1. **Nối ruff/mypy vào evidence (G1).** Chỉ tính lỗi **mới** so với baseline, không tính tổng số lỗi.
   Hạ tầng đã có từ A2.
2. **Thêm Q4 làm tiêu chí phá hoà, không làm cổng (G2).** Q4 chỉ dùng để chọn giữa các ứng viên đã `eligible`:
   Δ độ phức tạp của các hàm bị sửa, Δ coupling theo component (dùng lại `arch_lift.py`), số dòng diff.
   Không đổi cổng `eligible`, để Q4 không thể đẩy một bản vá sai lên trên.
3. **Đo bán kính impact liên tục (G3).** Dùng số node trong kết quả `analyze_patch_impact` (đã có `max_nodes`)
   thay cho giá trị nhị phân.
4. **Thí nghiệm E6 (bổ sung cho bộ E1–E5).** Trên các task đa file, so sánh xếp hạng chỉ theo test với xếp hạng
   có Q2–Q5. Đo tỉ lệ bản vá được chọn mà tương đương hành vi với patch gốc (theo kiểu PatchDiff) và Δ metric.

## 7. Giới hạn

- Là phân tích dựa trên code và tài liệu, chưa chạy thí nghiệm mới.
- Chưa đọc hết mọi đường gọi của `ranking_provider`. Kết luận G1 dựa trên grep: không thấy chỗ gán.
- "Sửa ở gốc" (Q2) mới là tiêu chí định tính. Cần định nghĩa vận hành trước khi đo, ví dụ: patch chạm vào
  dominator chung của các đường gọi lỗi trên đồ thị.
- Số liệu của paper lấy từ abstract hoặc trang arXiv, chưa đối chiếu bảng trong PDF. Riêng SWE-Bench+,
  số liệu khác nhau giữa các phiên bản.

## 8. Tài liệu tham khảo (đã kiểm tra tồn tại, 02/12/2026)

- Aleithan, R., et al. (2024). SWE-Bench+: Enhanced coding benchmark for LLMs. arXiv:2410.06992.
  https://arxiv.org/abs/2410.06992
- Chidamber, S. R., & Kemerer, C. F. (1994). A metrics suite for object oriented design. *IEEE Transactions on
  Software Engineering, 20*(6), 476–493. https://doi.org/10.1109/32.295895
- Cunningham, W. (1992). The WyCash portfolio management system. *OOPSLA '92 Addendum (Experience Report)*.
  https://doi.org/10.1145/157709.157715
- Fowler, M. (2018). *Refactoring: Improving the design of existing code* (2nd ed.). Addison-Wesley.
- ISO/IEC. (2023). *ISO/IEC 25010:2023 Systems and software engineering — Systems and software Quality
  Requirements and Evaluation (SQuaRE) — Product quality model*.
- Lehman, M. M. (1980). Programs, life cycles, and laws of software evolution. *Proceedings of the IEEE, 68*(9),
  1060–1076. https://doi.org/10.1109/PROC.1980.11805
- McCabe, T. J. (1976). A complexity measure. *IEEE Transactions on Software Engineering, SE-2*(4), 308–320.
  https://doi.org/10.1109/TSE.1976.233837
- Parnas, D. L. (1972). On the criteria to be used in decomposing systems into modules. *Communications of the
  ACM, 15*(12), 1053–1058. https://doi.org/10.1145/361598.361623
- Shinn, N., et al. (2023). Reflexion: Language agents with verbal reinforcement learning. *NeurIPS 2023*.
  https://arxiv.org/abs/2303.11366
- Wang, Y., Pradel, M., & Liu, Z. (2026). Are "solved issues" in SWE-bench really solved correctly? An empirical
  study. *ICSE 2026*. https://arxiv.org/abs/2503.15223
- Zhang, Y., Ruan, H., Fan, Z., & Roychoudhury, A. (2024). AutoCodeRover: Autonomous program improvement.
  *ISSTA 2024*. https://doi.org/10.1145/3650212.3680384

Công bố AI: tài liệu được soạn với sự trợ giúp của Claude (Anthropic). Nguồn đã được tra cứu và kiểm tra
tồn tại. Nhóm cần đọc bản gốc trước khi trích dẫn trong luận văn. Các DOI kinh điển (Lehman, Parnas, McCabe,
C&K, Cunningham) được ghi theo hiểu biết sẵn có, chưa tra lại trong phiên này.
