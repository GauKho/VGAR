# Thiết kế phần so sánh thực nghiệm: thời gian xử lý và độ hiệu quả (research brief, 02/12/2026)

Chế độ: deep-research `quick`. Đầu vào: proposal `D:\kltn\proposal_vgar_mcp_final_corrected.md` (§2.2 RQ1–RQ5,
§13 Evaluation plan), các báo cáo đo đã có trong `docs/status/`, góp ý hội đồng "so sánh về thời gian xử lý".

## 1. Trả lời ngắn

Thời gian xử lý là **chi phí**, không phải **hiệu quả**. Một thuật toán nhanh hơn nhưng tìm sai file vẫn kém hơn.
Vì vậy phần thực nghiệm nên trả lời hai câu cùng lúc, trên cùng tập task và cùng máy:

1. **Tốn bao nhiêu?** thời gian (build, update, mỗi tool call, cả task), bộ nhớ, token.
2. **Được bao nhiêu?** độ đúng của graph, độ đúng của retrieval/impact, và kết quả sửa lỗi cuối cùng.

Rồi trình bày dưới dạng **đánh đổi thời gian – chất lượng** (mỗi cấu hình là một điểm), có kiểm định thống kê
ghép cặp. Đây đúng là khung mà proposal §13 đã liệt kê (baselines §13.1, metrics §13.2, ablation §13.3); việc cần
làm là chọn tập con đo được và đo cho đúng phương pháp.

## 2. Phần thời gian xử lý (đề xuất của hội đồng): đo gì, so với gì, đo thế nào

### 2.1 Bốn mức thời gian cần tách riêng

| Mức | Đại lượng | Vì sao cần | Đã có số trong repo? |
|---|---|---|---|
| T1 Build graph lần đầu (cold) | giây theo kích thước repo (số file, LOC, node, edge) | chi phí cài đặt một lần; RQ1 | có: django TSG tắt 44 s / bật 310 s; SCIP ~16× (18/11) |
| T2 Cập nhật sau mỗi lần sửa (incremental) | giây theo số file đổi Δ; speedup so với rebuild | agent build lại sau mỗi edit; proposal §11 | có: U1 4 repo, speedup 3.2–11×, 12/12 bằng rebuild (11/11); chỉ resolver tĩnh |
| T3 Mỗi tool call (retrieve, impact, verify) | p50 / p95 ms | RQ5 "latency"; agent gọi hàng chục lần | một phần: cProfile retrieve (21/11), audit log `duration_ms` các run OpenCode |
| T4 Cả task (end-to-end) | wall time agent + số tool call + token | RQ5; điều người dùng thật cảm nhận | có nhưng chưa A/B sạch: CineHub ~17–22 phút, 10–13 M token |

### 2.2 So với cái gì (baseline)

Thời gian chỉ có nghĩa khi đặt cạnh một phương án khác **giải cùng bài toán**. Theo proposal §13.1:

- Retrieval: grep/ripgrep, BM25, file-neighbor, (embedding) — cùng một truy vấn, đo T3 và chất lượng.
- Graph: AST-only → + symbol graph → + architecture → + task trace → full (mỗi tầng thêm bao nhiêu giây T1/T2,
  đổi lại thêm bao nhiêu chất lượng).
- Incremental vs full rebuild (T2) — so sánh nội bộ quan trọng nhất cho "thuật toán incremental" (Alg 2).
- Agent: có MCP vs không MCP (A0 vs A5), cùng model, cùng effort (T4).

### 2.3 Đo thế nào cho hội đồng chấp nhận

- **Lặp lại và báo cáo phân tán**, không báo một con số: chạy mỗi phép đo nhiều lần (ví dụ ≥ 10 cho T1–T3),
  bỏ lần khởi động (warm-up), báo **trung vị + khoảng tin cậy 95 %** hoặc p50/p95. Georges, Buytaert và Eeckhout
  (2007) chỉ ra phương pháp đo hiệu năng thiếu thống kê có thể dẫn tới kết luận sai; Kalibera và Jones (2013) cho
  cách chọn số lần lặp và báo cáo tỉ lệ thời gian kèm khoảng tin cậy.
- **Cố định môi trường**: CPU, RAM, OS (Windows hay WSL), phiên bản Python/TSG/SCIP, ổ đĩa; không chạy song song
  việc khác. Ghi các thông số này trong bảng.
- **Đo theo kích thước** để thấy độ phức tạp thực nghiệm: vẽ log-log thời gian theo N (file hoặc node+edge) trên
  nhiều repo (ShopFlow, CineHub, xarray, django, sympy); hệ số góc ≈ 1 nghĩa là tuyến tính. Repo đã có mẫu này cho
  validate schema (slope 1.086, R² 0.9993, SC-1 10/11) — làm tương tự cho T1 và T2.
- **Tách thành phần** (profile) để giải thích con số: ví dụ build django có TSG 374 s thì 312 s là TSG CLI mỗi file
  (spec 01/12). Hội đồng thường hỏi "chậm ở đâu".

## 3. Thời gian chưa đủ: các yếu tố cần thêm để nói "hiệu quả"

| Chiều | Metric (proposal §13.2) | Trả lời RQ | Trạng thái |
|---|---|---|---|
| Độ đúng của graph | precision/recall cạnh CALLS, REFERENCES, trace link; incremental == full build | RQ1 | có một phần: G1 SCIP CALLS R 0.418→0.527 P 0.967; TR-1; REFERENCES P≈100 % R 0.997 (django 01/12) |
| Chất lượng retrieval | Hit@k / Recall@k file & function, MRR, `dependency_frontier_recall@B`, token của context | RQ2 | có trên 50 dev (R1): text baseline thắng graph đơn lẻ ở function; RRF graph+text thắng text (file R@1 +0.140, CI loại 0) |
| **Đa file** (mục tiêu chính đề tài) | tỉ lệ task có **tất cả** file gold trong context; impact chạm tới các file gold còn lại | RQ2, RQ3 | thiếu: dev 50 chỉ 5 task đa file → cần tập đa file riêng (min2) |
| Impact của patch | recall/precision vùng ảnh hưởng so với diff thuần | RQ3 | thiếu (I1) |
| Verification | false accept / false reject, phát hiện vi phạm schema/API | RQ4 | thiếu (V1); mypy/ruff bắt 4/17 bug ShopFlow |
| Kết quả cuối | resolved rate (pass test ẩn), số vòng lặp, token, chi phí | RQ5 | có run OpenCode nhưng chưa A/B cùng model |
| Tài nguyên | RAM đỉnh, dung lượng graph | RQ5 | rời rạc (sympy RSS 5.1 GB, django JSON 57.6 MB) |

Ghi chú: Hit@k (≥ 1 gold trong top-k) và recall phân số **không so trực tiếp** với nhau; khi so với paper phải dùng
đúng định nghĩa của paper (đã rút ra 17/11). Các hệ thống graph cho agent cùng loại đều báo **cả độ đúng lẫn chi
phí**: LocAgent báo độ chính xác định vị file 92.7 % và giảm khoảng 86 % chi phí (Chen et al., 2025); Agentless báo
27.33 % SWE-bench Lite với $0.34 mỗi issue (Xia et al., 2024); RepoGraph báo mức tăng khi cắm vào 4 framework trên
SWE-bench (Ouyang et al., 2025); CodexGraph đánh giá trên CrossCodeEval, SWE-bench và EvoCodeBench (Liu et al.,
2025). Báo chỉ thời gian sẽ lệch khỏi chuẩn báo cáo của nhóm công trình này.

## 4. Cách trình bày để so sánh được

1. **Biểu đồ đánh đổi**: trục x = thời gian (hoặc token), trục y = chất lượng (ví dụ file Hit@5 hay resolved rate);
   mỗi cấu hình (grep, BM25, AST-only, …, full, RRF) là một điểm. Cấu hình "tốt" nằm trên đường biên Pareto. Cách
   này dùng luôn được góp ý của hội đồng mà vẫn nói được hiệu quả.
2. **Thống kê ghép cặp**: mỗi task chạy mọi cấu hình → so cặp (Wilcoxon signed-rank hoặc bootstrap khoảng tin cậy
   của hiệu), báo **effect size** (ví dụ Vargha–Delaney Â12) và hiệu chỉnh nhiều phép so (Holm/Bonferroni), theo
   hướng dẫn của Arcuri và Briand (2011) cho thuật toán có yếu tố ngẫu nhiên — áp dụng thẳng cho agent LLM (mỗi lần
   chạy khác nhau).
3. **Cỡ mẫu**: với độ lệch ghép cặp đo trên dev, phát hiện chênh 0.05 ở function R@5 cần khoảng 200 task, file R@1
   khoảng 386 task (ước tính 15/11). 50 task dev chỉ đủ để thấy chênh lớn — phải nói rõ điều này.
4. **Tách tầng đa file**: báo riêng kết quả nhóm task đa file (min2), vì đó là mục tiêu của đề tài.
5. **Cố định trước**: các metric và tập held-out được chốt trước khi chạy (protocol freeze R1 đã có bản nháp 17/11).

## 5. Bộ thí nghiệm tối thiểu đề xuất cho Chương 4

| # | Thí nghiệm | So sánh | Đo | Chi phí chạy |
|---|---|---|---|---|
| E1 | Thời gian build theo kích thước | 5 repo × {static, +TSG, +SCIP, +TSG+SCIP} | T1, RAM, node/edge; log-log | CPU, không GPU |
| E2 | Incremental vs rebuild | chuỗi sửa cố định trên 3 repo | T2, speedup, document bằng nhau | CPU |
| E3 | Retrieval: chất lượng + latency | grep, BM25, neighbor, graph tầng, RRF trên held-out | Hit@k, MRR, frontier@B, T3 p50/p95, token | CPU (WSL) |
| E4 | Đa file / impact | task min2 | all-gold-in-context, impact recall | CPU |
| E5 | Agent có / không MCP | A0 vs A5 (thêm A2 nếu kịp), cùng model, ≥ 3 lần mỗi task | resolved, T4, token, tool calls | model thật (nhóm tự chạy) |

E1–E2 trả lời trực tiếp góp ý "thời gian xử lý"; E3–E5 bổ sung "hiệu quả". Nếu thiếu thời gian, ưu tiên E1, E2,
E3 (đã có hạ tầng: `ablation_matrix/`, `scripts/bench_schema_validation.py`, báo cáo U1), rồi E5 nhỏ.

## 6. Giới hạn của bản tóm tắt này

- Là gợi ý phương pháp, chưa chạy thí nghiệm mới; các con số trích từ báo cáo nội bộ đã có (ngày ghi kèm).
- Số liệu của các paper lấy từ abstract/README/trang hội nghị, chưa đối chiếu bảng trong PDF.
- Cỡ mẫu ở §4.3 dựa trên độ lệch đo trên 50 task dev; held-out có thể khác.
- So sánh với paper chỉ hợp lệ khi cùng benchmark và cùng định nghĩa metric.

## 7. Tài liệu tham khảo (đã kiểm tra tồn tại và nơi công bố, 02/12/2026)

- Arcuri, A., & Briand, L. (2011). A practical guide for using statistical tests to assess randomized algorithms in
  software engineering. *ICSE 2011*. https://doi.org/10.1145/1985793.1985795
- Chen, Z., et al. (2025). LocAgent: Graph-guided LLM agents for code localization. *ACL 2025*, 8697–8727.
  https://aclanthology.org/2025.acl-long.426
- Georges, A., Buytaert, D., & Eeckhout, L. (2007). Statistically rigorous Java performance evaluation.
  *OOPSLA 2007*, 57–76. https://doi.org/10.1145/1297027.1297033
- Jimenez, C. E., et al. (2024). SWE-bench: Can language models resolve real-world GitHub issues? *ICLR 2024*.
  https://arxiv.org/abs/2310.06770
- Kalibera, T., & Jones, R. (2013). Rigorous benchmarking in reasonable time. *ISMM 2013*, 63–74.
  https://doi.org/10.1145/2464157.2464160
- Liu, X., et al. (2025). CodexGraph: Bridging large language models and code repositories via code graph
  databases. *NAACL 2025*, 142–160. https://aclanthology.org/2025.naacl-long.7/
- Ouyang, S., et al. (2025). RepoGraph: Enhancing AI software engineering with repository-level code graph.
  *ICLR 2025*. https://arxiv.org/abs/2410.14684
- Xia, C. S., et al. (2024). Agentless: Demystifying LLM-based software engineering agents. arXiv:2407.01489
  (FSE 2025). https://arxiv.org/abs/2407.01489

Công bố AI: bản tóm tắt được soạn với trợ giúp của Claude (Anthropic); nguồn được tra và kiểm tra tồn tại bằng tìm
kiếm web, nhóm cần đọc lại bản gốc trước khi trích trong luận văn.
