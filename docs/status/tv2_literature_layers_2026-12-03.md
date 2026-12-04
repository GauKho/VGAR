# Tổng quan tài liệu (2022–2026): các layer của VGAR-MCP có cần ghép cùng nhau không?

Ngày: 03/12/2026 · Chế độ: deep-research `lit-review` (narrative) · Ngôn ngữ thuật ngữ: giữ tiếng Anh.

## 0. Câu hỏi và cách trả lời

Proposal (`D:\kltn\proposal_vgar_mcp_final_corrected.md` §1, §4, §13.3) có 3 đóng góp chính:

1. **Arch-CPG** = (G_code, G_repo, G_arch, G_task, Lift, Trace, S, Evidence).
2. **GraphDiff**: lọc nhiễu commit history thành graph edits có confidence/provenance.
3. **Verified graph-guided repair**: retrieve context → impact → kiểm patch trước khi chấp nhận.

Câu hỏi: dựa trên tài liệu 2022–nay, các layer đó **có cần ghép cùng nhau** không? Mình tách thành 3 câu nhỏ:

- Q1. Trong Arch-CPG, layer nào có bằng chứng giúp các task cấp repository, và có bằng chứng nào rằng *ghép nhiều layer* tốt hơn dùng một layer không?
- Q2. GraphDiff có cần gắn vào vòng lặp sửa lỗi, hay là một pipeline riêng?
- Q3. Verification có cần ghép với graph (impact, kiểm cấu trúc), hay test là đủ?

**Cách tìm** (không phải systematic review): WebSearch (khoảng 30 truy vấn, ngày 03/12/2026) với các từ khóa: repository-level code graph, graph-guided localization/repair, code property graph + LLM, traceability link recovery + LLM/architecture, architecture recovery + LLM, tangled commits/untangling, AST diff refactoring-aware, history-augmented repair, SWE-bench patch validation, change impact analysis + LLM, MCP. Ưu tiên: hội nghị/tạp chí có bình duyệt (ICSE, FSE, ASE, ACL, NAACL, ICLR, ICML, NeurIPS, USENIX Security, EMSE, TOSEM); preprint arXiv được ghi rõ.

**Ký hiệu nguồn**: [P] có bình duyệt · [Pre] preprint chưa bình duyệt · [G] tài liệu xám (blog).
**Phạm vi đã đọc**: [abs] chỉ abstract/trích đoạn từ kết quả tìm kiếm · [abl] đã đọc phần ablation qua web-fetch (phần sau của trang là bản tóm tắt do model trích, **phải đối chiếu PDF trước khi đưa số vào luận văn**).

---

## 1. Danh mục có chú giải

### A. Graph cấp repository cho LLM/agent (liên quan G_repo, Trace, retrieval)

| # | Nguồn | Graph dùng | Kết quả chính liên quan câu hỏi |
|---|---|---|---|
| A1 | Chen et al. (2025). *LocAgent: Graph-Guided LLM Agents for Code Localization*. ACL 2025. [P][abl] https://arxiv.org/abs/2503.09089 | Node: directory/file/class/function. Edge: contain/import/invoke/inherit (§3.1) | Ablation (Table 6, Qwen2.5-7B ft; full: File Acc@5 88.32, Function Acc@10 71.53): bỏ TraverseGraph −2.19/−5.47; **chỉ giữ contain** −1.82/−5.11; 1 hop −1.46/−4.74; **bỏ SearchEntity (BM25)** −19.34/−18.25; bỏ BM25 index −13.14/−11.31. Không ablation riêng import/invoke/inherit. |
| A2 | Ouyang et al. (2025). *RepoGraph: Enhancing AI Software Engineering with Repository-level Code Graph*. ICLR 2025. [P][abl] https://arxiv.org/abs/2410.14684 | Line-level, chỉ 2 loại edge (invoke, contain), ego-graph | SWE-bench Lite: Agentless 27.33 → 29.67 (+2.34); AutoCodeRover 19.00 → 21.33; SWE-agent 18.33 → 20.33. Ablation hop (Table 4): **1-hop flatten 29.67 > 2-hop flatten 26.00** (token 2.3k vs 10.5k); 2-hop summarize 28.67. Không ablation loại edge/độ mịn. |
| A3 | CGM authors (2025). *Code Graph Model (CGM): A Graph-Integrated LLM for Repository-Level SE Tasks*. NeurIPS 2025. [P][abl] https://arxiv.org/abs/2505.16901 (tên tác giả chưa kiểm) | 7 loại node (REPO, PACKAGE, FILE, TEXTFILE, CLASS, FUNCTION, ATTRIBUTE), 5 loại edge (contains, calls, extends, imports, implements) | SWE-bench Lite 43.00%. Ablation (Table 10): bỏ Reranker 18.33, bỏ Retriever 31.67, bỏ cả 3 module R3 9.67, thay reader bằng FlatGraph 5.33. Ablation attention mask chỉ làm trên CrossCodeEval (Python EM 46.23 → 42.21 khi bỏ mask). |
| A4 | KGCompass authors (2025). *Enhancing Repository-Level Software Repair via Repository-Aware Knowledge Graphs*. arXiv 2503.21710 v3. [Pre][abl] | **Hai nhóm node: issue/PR (cấp task) + file/class/function**; edge contain/call/import/attribute; issue/PR nối vào code bằng regex | Bỏ KG: Claude-4 47.3% → 30.3%, Claude-3.5 36.0% → 28.3% (Table 6). Định vị (Table 5): **KG-only file 68.7% < LLM-only 77.3–81.0% < hybrid 84.3–91.0%**. 89.7% hàm gold cách issue ≥2 hop. Trong 156 node trung gian trên đường đi: issue 4.5%, PR 7.1%, file 72.4%, function 16.0%. **Không ablation bỏ node issue/PR.** Số liệu khác nhau giữa v1/v3. |
| A5 | Liu, X. et al. (2025). *CodexGraph*. NAACL 2025. [P][abs] https://aclanthology.org/2025.naacl-long.7/ | Graph database, schema task-agnostic, agent viết query | Đánh giá trên CrossCodeEval, SWE-bench, EvoCodeBench; một schema dùng cho nhiều task. |
| A6 | CoSIL authors (2025). *Issue Localization via LLM-Driven Iterative Code Graph Searching*. ASE 2025. [P][abs] https://arxiv.org/abs/2503.22424 | Module call graph → function call graph, dựng khi tìm (không index trước) | Top-1 43.3% Lite / 44.6% Verified (function-level, Qwen2.5-Coder-32B); đưa vào Agentless tăng resolve 2.98–30.5%. |
| A7 | Bairi et al. (2024). *CodePlan: Repository-level Coding using LLMs and Planning*. FSE 2024 (PACMSE). [P][abs] https://arxiv.org/abs/2309.12499 | Incremental dependency analysis + **change may-impact analysis** + adaptive planning | 5/7 repo qua validity check (build + edit đúng) so với 0 ở baseline cùng context nhưng không có planning. Gần nhất với "impact → verify" của proposal. |
| A8 | Liu, W. et al. (2024). *GraphCoder*. ASE 2024. [P][abs] https://arxiv.org/abs/2406.07003 | Code context graph cấp statement: control flow + data/control dependence (gần G_code) | Code completion: +6.06 EM code, +6.23 EM identifier; ít thời gian/bộ nhớ hơn. |
| A9 | Hu et al. (2026). *LARGER: Lexically Anchored Repository Graph Exploration and Retrieval*. arXiv 2605.16352. [Pre][abs] | Bắt đầu từ match lexical → anchor trên graph → mở rộng cục bộ có lọc confidence | LocBench file Acc@5 +11.8 đến +13.9 điểm so với baseline mạnh nhất. |
| A10 | Vogel et al. (2026). *Codebase-Memory: Tree-Sitter-Based Knowledge Graphs for LLM Code Exploration via MCP*. arXiv 2603.27277. [Pre][abs] | tree-sitter → SQLite, 14 tool MCP, cập nhật theo hash nội dung | 31 repo: chất lượng trả lời 83% vs 92% của agent đọc file, nhưng **ít hơn 10× token**, ít hơn 2.1× tool call. Rất gần kiến trúc VGAR-MCP. |
| A11 | GraphCodeAgent (2025, arXiv 2504.10046) [Pre]; GRACE (2025, arXiv 2509.05980) [Pre] — [abs, chỉ trích đoạn] | import/contain/inherit; graph đa mức folder→file→function | Ablation theo tool/thiết kế, **không theo loại edge**. |
| A12 | Gu et al. (2026). *What to Retrieve for Effective Retrieval-Augmented Code Generation?* ICSE 2026. [P][abs] https://arxiv.org/abs/2503.20589 | — | In-context code và API giúp rõ; **code tương tự lấy về thường là nhiễu, giảm tới 15%**. |
| A13 | Xia et al. (2025). *Agentless: Demystifying LLM-based Software Engineering Agents*. FSE 2025. [P][abs] https://arxiv.org/abs/2407.01489 | Không graph; localization phân cấp file→class/function→dòng + IR | 32.00% Lite (v2), pipeline cố định localize → repair → validate. Bằng chứng ngược: không cần graph vẫn cạnh tranh. |
| A14 | Martinez & Franch (2025). *Dissecting the SWE-Bench Leaderboards*. arXiv 2506.17208. [Pre][abs] | — | 80 cách tiếp cận; phần lớn chạy regression test + reproduction test để validate. |

### B. Code-level graph (G_code / CPG)

| # | Nguồn | Kết quả |
|---|---|---|
| B1 | Lekssays et al. (2025). *LLMxCPG: Context-Aware Vulnerability Detection Through Code Property Graph-Guided LLMs*. USENIX Security 2025. [P][abs] https://www.usenix.org/conference/usenixsecurity25/presentation/lekssays | LLM viết query Joern CPG để cắt slice; F1 +15–40% so với SOTA; slice giảm 68–91% code. Task là **phát hiện lỗ hổng**, không phải sửa issue. |
| (A8) | GraphCoder | Graph cấp statement giúp **completion**. |

### C. Layer kiến trúc và task/requirement (G_arch, G_task, Lift, Trace)

| # | Nguồn | Kết quả |
|---|---|---|
| C1 | Keim et al. (2024). *Recovering Trace Links Between Software Documentation and Code* (TransArC). ICSE 2024. [P][abs] https://doi.org/10.1145/3597503.3639130 | **Ghép tầng**: doc → architecture model (ArDoCo) → code (ArCoTL), nối bắc cầu. Architecture model là trung gian thu hẹp khoảng cách ngữ nghĩa. Bài sau báo F1 trung bình ~0.82 (P 0.87, R 0.81) trên 5 dự án. |
| C2 | Fuchß et al. (2025). *LiSSA: Toward Generic Traceability Link Recovery through RAG*. ICSE 2025. [P][abs] https://fuchss.org/conferences/icse25/ | Retrieve ứng viên rồi LLM phân loại cặp; tốt hơn retrieval-only về F1/F2 trung bình; requirements→code là một trong 3 task. |
| C3 | KIT group (2025). *Who's Who? LLM-assisted Software Traceability with Architecture Entity Recognition* (ExArch ICSA 2025 + ArTEMiS). arXiv 2511.02434. [Pre/P][abs] | LLM rút tên component từ doc + code để thay architecture model làm tay trong trace bắc cầu. |
| C4 | ArchAgent (2026). arXiv 2601.13007. [Pre][abs] | Phục hồi kiến trúc từ codebase legacy lớn bằng LLM + gom nhóm thích nghi. |
| (A4) | KGCompass | Node issue/PR có trong graph nhưng chỉ ~11.5% node trung gian, không có ablation. |

### D. Lọc nhiễu commit history (GraphDiff)

| # | Nguồn | Kết quả |
|---|---|---|
| D1 | Herbold et al. (2022). *A fine-grained data set and analysis of tangling in bug fixing commits*. EMSE 27(125). [P][abs] https://doi.org/10.1007/s10664-021-10083-5 | Gán nhãn từng dòng (4 người/dòng): tangling phổ biến; không gỡ rối thì **3–47% dữ liệu là nhiễu** tùy use case; ~11% dòng khó gán nhãn. Động lực trực tiếp cho GraphDiff. |
| D2 | Li, Wang & Nguyen (2022). *UTango*. ESEC/FSE 2022. [P][abs] https://doi.org/10.1145/3540250.3549171 | Gom cụm thay đổi bằng δ-PDG + context + clone detection; 1,612 commit C#, >14k commit Java. |
| D3 | Opu, Wang & Chowdhury (2025). *LLM-Based Detection of Tangled Code Changes for Higher-Quality Method-Level Bug Datasets*. arXiv 2505.08263. [Pre][abs] | Phân loại tangled ở mức method: F1 0.883 (CoT + few-shot), MLP embedding 0.906; kiểm tác động lên bug prediction ở 49 dự án. |
| D4 | ColaUntangle (2025). arXiv 2507.16395. [Pre][abs] | Multi-agent: phụ thuộc tường minh + ngầm + reviewer. |
| D5 | Alikhanifard & Tsantalis (2025). *A Novel Refactoring and Semantic Aware AST Differencing Tool and a Benchmark…*. TOSEM. [P][abs] https://arxiv.org/abs/2403.05939 | AST diff dựa trên RefactoringMiner; benchmark 800 commit sửa lỗi + 188 commit refactoring; nêu 5 hạn chế của AST diff kiểu GumTree. |
| D6 | Shi et al. (2025). *HAFix: History-Augmented LLMs for Bug Fixing*. arXiv 2501.09135. [Pre][abs]; *HAFixAgent* (2025) arXiv 2511.01047 [Pre][abs] | Dùng blame history: HAFix-Agg sửa được **nhiều hơn 45%** so với baseline. HAFixAgent: history có sẵn rộng trên Defects4J và BugsInPy; không tăng đáng kể số bước/token. |

### E. Xác minh patch và impact

| # | Nguồn | Kết quả |
|---|---|---|
| E1 | Aleithan et al. (2024). *SWE-Bench+*. arXiv 2410.06992. [Pre][abs] | 32.67% patch "thành công" có lời giải lộ trong issue; **31.08% patch qua test là đáng ngờ do test yếu**. |
| E2 | Wang, Pradel & Liu (2026). *Are "Solved Issues" in SWE-bench Really Solved Correctly?* ICSE 2026. [P][abs] https://arxiv.org/abs/2503.15223 | PatchDiff: 29.6% patch plausible khác hành vi với oracle; 7.8% qua kiểm của SWE-bench nhưng fail test suite của dev; tỉ lệ giải bị **thổi phồng 6.2 điểm %**. |
| E3 | *Validation Evidence in LLM Repair Agents: How Much of What Passes Actually Tests the Bug?* (2026). arXiv 2607.28871. [Pre][abs, trích đoạn] | 3,730 sự kiện validate: khoảng **một nửa kết quả pass không phân biệt được bug**; phản hồi kiểu bug-contrast giảm đóng-sai 7.8 điểm %. |
| E4 | Li et al. (2025). *PatchPilot*. ICML 2025. [P][abs] https://arxiv.org/abs/2502.02747 | 5 bước reproduce → localize → generate → validate → refine; thử formal verification (Z3). |
| E5 | Stengg, Macho & Pinzger (2025). *A Dataset and Preliminary Study of Using GPT-5 for Code-change Impact Analysis*. arXiv 2512.19481. [Pre][abs] | GPT-5/GPT-5-mini dự đoán thực thể bị ảnh hưởng **kém**; thêm diff hunk chỉ cải thiện nhẹ. |
| E6 | katIA (2026). *Hybrid Source Code Change Impact Analysis*. arXiv 2611.10958. [Pre][abs, trích đoạn] | Static CIA + LLM tinh chỉnh: F1 tốt nhất chỉ 22.4–27.0%. |
| (A7) | CodePlan | May-impact analysis + validity check: 5/7 vs 0. |

### F. MCP và bối cảnh benchmark

| # | Nguồn | Kết quả |
|---|---|---|
| F1 | Hou et al. (2025). *Model Context Protocol (MCP): Landscape, Security Threats, and Future Research Directions*. arXiv 2503.23278. [Pre][abs] | Vòng đời MCP server 4 pha/16 hoạt động; 16 kịch bản đe dọa. Dẫn cho §10.5 Security model. |
| F2 | *SWE-Bench Pro* (2025). arXiv 2509.16941. [Pre][abs, trích đoạn] | Khoảng cách giữa model lớn và nhỏ tăng khi task chạm >3 file. |
| F3 | Ganhotra (2025). Blog phân tích SWE-bench Verified. [G] | 429 single-file / 71 multi-file; agent top ~55% tổng nhưng ~21% ở multi-file. Chỉ dùng làm bối cảnh. |

---

## 2. Tổng hợp theo chủ đề

### Chủ đề 1 — G_repo là layer duy nhất có bằng chứng lặp lại, nhưng phải ghép với tìm kiếm lexical

Mọi hệ graph cho issue localization/repair trong 2024–2026 (A1–A6, A9–A11) đều xây **cùng một layer**: file/class/function với contain/import/call/inherit — tức G_repo của proposal. Không bài nào trong số này dùng G_arch, và chỉ KGCompass có node cấp task.

Lợi ích có thật nhưng vừa phải: RepoGraph +2.3 điểm resolve (A2); LocAgent bỏ traverse graph giảm 2–5 điểm, nhưng bỏ BM25 giảm 13–21 điểm (A1); KGCompass KG-only định vị file kém hơn LLM-only, chỉ hybrid là tốt nhất (A4); LARGER thắng nhờ **bắt đầu từ match lexical** rồi mới mở rộng graph (A9); Codebase-Memory rẻ hơn 10× nhưng chất lượng thấp hơn đọc file (A10).

→ Thứ cần ghép **trước tiên không phải layer graph với layer graph**, mà là **G_repo với retrieval văn bản** (BM25/embedding/LLM). Kết quả R1 của dự án (text baseline thắng graph một mình; RRF graph+text thắng text) khớp với xu hướng này.

### Chủ đề 2 — Thêm cấu trúc không tự động tốt hơn: noise và budget

- RepoGraph: 2-hop flatten (26.00) thấp hơn 1-hop (29.67) và tốn 4.5× token (A2).
- LocAgent: giảm xuống 1 hop thì mất 1.5–4.7 điểm (A1) → multi-hop có ích khi **agent tự chọn** hướng đi, có hại khi **đổ phẳng** vào context.
- KGCompass: 89.7% hàm gold cách ≥2 hop (A4), tức đường đi nhiều bước là cần, nhưng đường đi chủ yếu qua file/function.
- Gu et al.: context sai loại có thể giảm tới 15% (A12).

→ Ghép nhiều layer làm tăng số ứng viên; nếu không có ranking/reranking và budget (CGM: bỏ reranker 43.00 → 18.33, A3) thì layer thêm vào thành nhiễu. Đây là lập luận **chống** việc bật mọi layer cùng lúc mặc định.

### Chủ đề 3 — G_task: được dùng như *truy vấn/anchor*, hiếm khi như một layer graph

Hầu hết hệ thống (Agentless, CoSIL, LocAgent, LARGER) coi issue text là **câu truy vấn**, không dựng graph cho issue. KGCompass là ngoại lệ, nhưng issue/PR chỉ chiếm ~11.5% node trung gian và **không có ablation** (A4). Tài liệu traceability (C1, C2) làm requirements/doc → code, không làm issue → patch.

→ Bằng chứng hiện có ủng hộ G_task ở dạng **overlay theo task** (anchor, stack trace, failing test → node code), đúng như TaskOverlay hiện tại, hơn là một layer graph đầy đủ. Không có nguồn nào cho thấy G_task tạo lợi ích *riêng* cho repair.

### Chủ đề 4 — G_arch: bằng chứng ghép tầng mạnh nhưng ở task khác

Bằng chứng tốt nhất cho việc **ghép tầng** là TransArC (C1): doc → architecture model → code tốt hơn nối thẳng doc → code, vì model kiến trúc là cầu ngữ nghĩa. ExArch/ArTEMiS (C3) và ArchAgent (C4) làm cho G_arch rẻ hơn nhờ LLM. Nhưng **không có bài repair/localization nào (SWE-bench, LocBench…) ablate layer kiến trúc**. Lưu ý thêm: repo trong SWE-bench là thư viện Python (django, xarray…), không có service/port/connector, nên G_arch có ít thứ để nắm.

→ G_arch cần ghép với G_repo (qua Lift) **khi task đi từ tài liệu/requirement kiến trúc xuống code**. Với issue repair trên thư viện thì chưa có bằng chứng; nên coi là layer tùy chọn.

### Chủ đề 5 — G_code (CPG): có ích theo loại task

CPG/graph cấp statement giúp phát hiện lỗ hổng (B1, +15–40% F1) và completion (A8). Với issue repair, không bài nào chứng minh G_code thêm giá trị trên G_repo; CodePlan (A7) dùng dependency analysis ở mức khai báo/tham chiếu. Kết quả I1 của dự án (Layer 3 tắt, impact bỏ sót F2P chủ yếu vì không có đường tĩnh) không mâu thuẫn với tài liệu.

→ G_code là **backend theo nhu cầu** (dataflow, taint, slice), không phải phần bắt buộc phải ghép trong mọi truy vấn.

### Chủ đề 6 — Verification: đây là chỗ tài liệu ủng hộ "ghép" rõ nhất

Ba nghiên cứu độc lập cho thấy chỉ chấp nhận patch theo test là không đủ: 31.08% patch qua test là đáng ngờ (E1); 29.6% patch plausible khác hành vi oracle, thổi phồng 6.2 điểm % (E2); khoảng một nửa lần pass không phân biệt được bug (E3). CodePlan cho thấy ghép **may-impact analysis** vào vòng lặp tạo khác biệt lớn (5/7 vs 0, A7). Nhưng LLM tự làm impact analysis thì kém (E5), và static + LLM chỉ đạt F1 22–27% (E6).

→ Ghép **graph impact + kiểm cấu trúc + test** có cơ sở vững nhất trong 3 đóng góp. Điều kiện: phải đo precision/recall của impact (đúng như proposal §8.3 tự đặt), vì tài liệu cho thấy impact tĩnh hiện còn yếu.

### Chủ đề 7 — GraphDiff: pipeline dữ liệu độc lập, không cần gắn vào vòng lặp repair

Nhiễu do tangling là có thật và lớn (D1: 3–47%), có công cụ để gỡ (D2–D4), và AST diff kiểu refactoring-aware tốt hơn GumTree (D5) — khớp kết quả ast+RM của dự án (F1 0.94). History có thể giúp sửa lỗi (D6, +45%), nhưng HAFix dùng history **thô** (blame), không phải graph edit đã lọc; kết quả R1 history của dự án (none/raw/graphdiff không có lợi) cho thấy lợi ích đó không chuyển được sang retrieval trên tập này.

→ Tài liệu ủng hộ GraphDiff như **công cụ làm sạch dữ liệu đánh giá/huấn luyện** (đóng góp độc lập), không có nguồn nào yêu cầu nó phải chạy trong vòng repair.

### Mâu thuẫn và cách giải thích

| Mâu thuẫn | Giải thích |
|---|---|
| A4 "bỏ KG giảm 17 điểm" vs A13 "không graph vẫn 32%" | Khác model, khác pipeline; A4 đo trong khung của chính nó (fixed candidate list). Cả hai đúng: graph giúp *một pipeline cho trước*, nhưng không phải điều kiện cần. |
| D6 "history +45%" vs R1 dự án "history không lợi" | Khác task (sinh patch vs retrieval), khác dạng history (blame thô vs graph edit), khác benchmark (Defects4J/BugsInPy vs SWE-bench). Không so trực tiếp được. |
| A1 multi-hop có ích vs A2 2-hop có hại | A1: agent chọn hop; A2: flatten toàn bộ ego-graph vào prompt. Khác cách tiêu thụ graph. |

---

## 3. Trả lời câu hỏi: các layer có cần ghép cùng nhau không?

**Ngắn gọn: cần ghép ở mức schema và định danh, nhưng không cần (và tài liệu không ủng hộ) bật mọi layer cùng lúc. Tài liệu ủng hộ ghép theo cặp, có điều kiện:**

| Cặp ghép | Mức bằng chứng 2022–2026 | Nguồn |
|---|---|---|
| G_repo + retrieval văn bản | **Mạnh, lặp lại** | A1, A4, A9, A10, A12 |
| Graph impact + test (Evidence) | **Mạnh** (test-only không đủ; impact giúp lên kế hoạch sửa) | A7, E1, E2, E3; nhưng E5, E6 cho thấy impact còn yếu |
| G_task (overlay) + G_repo | **Trung bình**: issue làm anchor là phổ biến, layer task đầy đủ chưa được ablate | A4, C2 |
| G_arch + G_repo (Lift) | **Mạnh nhưng ở task traceability doc→code**, chưa có ở repair | C1, C3 |
| G_code + G_repo | **Theo task**: vuln detection/completion có; repair chưa có | B1, A8 |
| GraphDiff + repair loop | **Không có bằng chứng phải ghép**; GraphDiff là pipeline dữ liệu riêng | D1–D6 |
| Cả 4 layer cùng lúc | **Không có nghiên cứu nào** đánh giá hoặc ablate đồng thời | — |

Hệ quả cho proposal:

1. **Không có paper nào 2022–2026 thử nghiệm đồng thời cả 4 layer** (code + repo + arch + task). Đây là khoảng trống, và ma trận A0–A5 (§13.3) chính là thí nghiệm lấp nó. Câu trả lời "có cần ghép không" cho Arch-CPG vì vậy phải đến từ ablation của chính luận văn, không thể mượn từ tài liệu.
2. Dạng ghép phù hợp với tài liệu là **ghép lỏng (modular)**: chung schema S và ID node để Lift/Trace nối được khi cần; mặc định chỉ G_repo + text; G_task làm overlay theo task; G_arch, G_code bật theo loại task. Điều này khớp quyết định hiện tại của dự án (layer tắt mặc định, Layer 3 tắt).
3. **Verification** là đóng góp có bằng chứng ghép mạnh nhất; nên đặt trọng tâm thuyết phục hội đồng ở đây (graph check + test, so với test-only), kèm đo precision impact.
4. **GraphDiff** nên được trình bày là đóng góp độc lập về chất lượng dữ liệu đánh giá, không phải một layer phải chạy cùng repair.

### Phản biện (devil's advocate)

- **Không có bằng chứng ≠ bằng chứng là không có.** G_arch và G_task chưa được ablate vì benchmark phổ biến (SWE-bench, LocBench) là thư viện Python và issue ngắn; kết luận "không cần" có thể chỉ là hệ quả của benchmark.
- **Benchmark thiên về single-file**: 429/500 instance Verified là single-file (F3, nguồn xám). Layer có ích cho lỗi đa file (mục tiêu của dự án) sẽ bị pha loãng nếu đo trên toàn tập; cần báo cáo riêng tập multi-file.
- **Thiên lệch xác nhận**: kết luận trùng với kết quả nội bộ (R1, layer off). Mình đã cố tìm bằng chứng ngược (TransArC ủng hộ ghép tầng; KGCompass ủng hộ graph mạnh) và ghi lại ở trên.

---

## 4. Hạn chế

- Không phải systematic review: một công cụ tìm kiếm, khoảng 30 truy vấn, không có protocol đăng ký trước, một người lọc.
- Phần lớn nguồn chỉ đọc abstract/trích đoạn; các số ablation ở A1–A4 lấy từ HTML bị cắt và phần sau là bản tóm tắt do model trích → **đối chiếu PDF trước khi đưa vào luận văn**.
- Nhiều nguồn là preprint 2025–2026 (A4, A9, A10, D3, D4, D6, E1, E3, E5, E6, F1, F2) chưa bình duyệt. Số của KGCompass, Agentless, CoSIL khác nhau giữa các phiên bản arXiv.
- Tên tác giả chưa kiểm: CGM (A3), KGCompass (A4), CoSIL (A6), E3, E6, ArchAgent (C4).
- Phân bố nguồn lệch: phần lớn là Python/SWE-bench và từ 2024–2026; ít nguồn 2022–2023 ngoài D1, D2.

## 5. Ghi chú về việc dùng AI

Báo cáo được tổng hợp với sự hỗ trợ của AI (Claude, skill deep-research), dùng tìm kiếm web và đọc trang tự động. Mọi trích dẫn cần được người viết kiểm lại với bản gốc trước khi dùng chính thức.
