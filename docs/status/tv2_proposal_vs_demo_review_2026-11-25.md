# Đối chiếu proposal với code đang chạy demo MCP (25/11/2026)

**Phạm vi:** proposal `D:\kltn\proposal_vgar_mcp_final_corrected.md` (§4–§15) so với code trên nhánh
`tv2/batch5-smaller-output`, gồm cả đợt 6 (SCIP mặc định, chưa commit lúc viết). "Demo MCP" là 3 server
`vgar-graph`, `vgar-execution`, `vgar-repository` chạy bằng `python -m vgar.mcp.servers.*`, như các lượt OpenCode trên ShopFlow.

**Ký hiệu:** ✅ đã làm, chạy trong demo · 🟡 có code nhưng tùy chọn hoặc một phần · ❌ chưa làm · 🔁 làm khác proposal (xem §4).
Số liệu lấy từ các báo cáo trong `docs/status/` (tên file ghi ở từng dòng); số đánh dấu "(25/11)" đo khi viết báo cáo này.

---

## 1. Tóm tắt

| Mục proposal | Trạng thái | Một dòng |
|---|---|---|
| §4 Arch-CPG `(G_code, G_repo, G_arch, G_task, Lift, Trace, S, Evidence)` | ✅ / 🟡 | Đủ 8 thành phần; `G_code` (Joern) tùy chọn, `G_task` + `Trace` dựng theo từng task |
| §5 Stack open-source | 🟡 | Layer 1, 2, 6 chạy mặc định; Layer 3, 4, 5 có code, tùy chọn hoặc offline |
| §6 Construction pipeline | ✅ 🔁 | Đủ 7 bước; `G_task` thành overlay theo task thay vì dựng trong `build` |
| §7 GraphDiff | 🟡 🔁 | ast + RefactoringMiner; không GumTree, không UTango; chạy offline, không trong MCP |
| §8 Lý thuyết | 🟡 | Đo được một phần điều kiện §8.3; `F*` dùng bản xấp xỉ |
| §9 Workflow | ✅ 🔁 | Đủ tool + prompt; vòng lặp do agent bên ngoài (OpenCode, Claude Code) điều phối |
| §10 MCP (resources, tools, prompt, security) | ✅ 🔁 | 8/8 resource, 11/11 tool lõi, 1 prompt; tách 3 server; tên/chữ ký vài tool đổi |
| §11 Incremental | 🟡 | Parse lại theo Δ, nhưng link lại toàn repo; tắt khi có SCIP |
| §12 Verification | 🟡 | Schema, cấu trúc, API, Port, test: có; fanout, typecheck/lint, invariant: chưa trong MCP |
| §13 Evaluation | 🟡 | R1, G1, U1 trên dev; held-out, I1, agent-level A0–A5 chưa có |
| §14 Milestones | 🟡 | M1 gần đạt; M2–M5 dựng xong, chưa đủ kết quả theo tiêu chí |

### Sơ đồ layer đang dùng trong demo MCP

Chỉ gồm những gì chạy thật khi host khởi động `python -m vgar.mcp.servers.*` với cấu hình mặc định (như lượt OpenCode
`ses_df1ad49d`: `layers` = `scip: ready`, `lsp: skipped`, các layer khác `off`).

```mermaid
flowchart TB
    REPO[(Repository Python)]
    AGENT["Coding agent<br/>OpenCode · Claude Code"]

    subgraph L1["Layer 1 · Syntax"]
        TS["tree-sitter<br/>File, Module, Class, Function,<br/>Method, CallSite, Import, Test"]
    end

    subgraph L2["Layer 2 · Symbol resolution"]
        SCIP["SCIP (scip-python 0.6.6)"]
        LSP["LSP (pyright 1.1.414)<br/>chỉ khi SCIP lỗi"]
        STATIC["Resolver tĩnh + MAY_CALL<br/>khi cả hai lỗi"]
        SCIP -->|không ready| LSP -->|không ready| STATIC
    end

    subgraph BUILD["Arch-CPG (mỗi lần build_or_update_graph)"]
        GREPO["G_repo<br/>CONTAINS, IMPORTS, INHERITS,<br/>CALLS, MAY_CALL"]
        GARCH["G_arch (Lift)<br/>Component, Port, Connector,<br/>DEPENDS_ON, EXPOSES / CONSUMES_PORT"]
        SCHEMA["Kiểm schema S"]
        GREPO --> GARCH --> SCHEMA
    end

    subgraph L6["Layer 6 · Storage & serving"]
        DB[("SQLite<br/>graph + mã nguồn đã lưu")]
        GS["vgar-graph<br/>11 tool · 9 resource · 1 prompt"]
        ES["vgar-execution<br/>run_relevant_tests · run_pytest"]
        RS["vgar-repository<br/>read_file"]
    end

    subgraph TASK["Theo từng task"]
        GTASK["G_task + Trace<br/>find_task_anchors<br/>Issue · MENTIONS · TRACES_TO"]
        CTX["get_related_context<br/>budget 4000 · ≤ 32 KiB"]
    end

    subgraph L5["Layer 5 · Evidence"]
        VERIFY["verify_patch_graph_constraints<br/>schema · cấu trúc · API · vòng import · Port"]
        IMPACT["analyze_patch_impact"]
        TESTS["run_relevant_tests<br/>pytest trước / sau patch"]
    end

    REPO --> TS --> GREPO
    SCIP & LSP & STATIC -->|CALLS| GREPO
    SCHEMA --> DB
    DB --> GS & ES
    REPO --> RS
    GS --> GTASK --> CTX
    GS --> VERIFY & IMPACT
    ES --> TESTS
    GS & ES & RS -->|MCP stdio| AGENT
```

Không có trong demo MCP (tắt mặc định hoặc chỉ offline): tree-sitter-graph, JARVIS, Joern (Layer 3), GraphDiff (Layer 4),
Daikon và mypy/ruff (Layer 5). Sơ đồ đầy đủ có các phần này ở ngay dưới.

### Sơ đồ layer theo code hiện tại

Nét liền: chạy mặc định trong demo MCP. Nét đứt: có code, bật bằng biến môi trường (tùy chọn) hoặc chỉ chạy offline qua script.

```mermaid
flowchart TB
    REPO[(Repository Python<br/>+ issue / failing tests)]

    subgraph L1["Layer 1 · Syntax extraction"]
        TS["tree-sitter<br/>(PythonGraphBuilder)"]
        TSG["tree-sitter-graph<br/>HAS_METHOD, REFERENCES<br/>VGAR_TSG_*"]:::opt
    end

    subgraph L2["Layer 2 · Symbol resolution (§6.4)"]
        SCIP["SCIP · scip-python 0.6.6<br/>mặc định khi có runtime"]
        LSP["LSP · pyright 1.1.414<br/>chỉ khi SCIP lỗi"]
        STATIC["Resolver tĩnh + MAY_CALL<br/>dự phòng cuối"]
        JARVIS["JARVIS (Docker)<br/>VGAR_JARVIS=1"]:::opt
        SCIP -->|không ready| LSP -->|không ready| STATIC
    end

    subgraph L3["Layer 3 · Deep static (G_code)"]
        JOERN["Joern pysrc2cpg (Docker)<br/>CFG / CDG<br/>VGAR_JOERN=1"]:::opt
    end

    subgraph ARCH["Arch-CPG trong một lần dựng"]
        GREPO["G_repo<br/>File, Module, Class, Function,<br/>Method, CallSite, Import, Test"]
        GARCH["G_arch (Lift)<br/>Component, Port, Connector,<br/>ExternalSystem"]
        SCHEMA["Schema S<br/>validate_graph_document"]
        GREPO --> GARCH --> SCHEMA
    end

    subgraph L4["Layer 4 · Diff / history (offline)"]
        GD["GraphDiff: ast + RefactoringMiner (Java)<br/>scripts/graphdiff.py, R1 --history"]:::opt
    end

    subgraph L6["Layer 6 · Storage & serving"]
        DB[("SQLite<br/>graph + mã nguồn đã lưu")]
        LIVE["LiveGraphBuilder<br/>build_or_update_graph"]
        subgraph MCP["MCP SDK 2.2 · stdio"]
            GS["vgar-graph<br/>11 tool, 9 resource, 1 prompt"]
            ES["vgar-execution<br/>run_relevant_tests, run_pytest"]
            RS["vgar-repository<br/>read_file"]
        end
    end

    subgraph TASK["Theo từng task (find_task_anchors)"]
        GTASK["G_task overlay<br/>Issue, FailingTest, Requirement, …"]
        TRACE["Trace<br/>MENTIONS, TRACES_TO, REPRODUCES"]
        GTASK --> TRACE
    end

    subgraph L5["Layer 5 · Evidence"]
        VERIFY["verify: schema, cấu trúc, API,<br/>vòng import, Port"]
        TESTS["pytest trước / sau patch"]
        DAIKON["Daikon + invariant Python<br/>Docker: NOT_RUN"]:::opt
        LINT["mypy / ruff<br/>chỉ ở đường repair cũ"]:::opt
    end

    AGENT["Coding agent<br/>OpenCode · Claude Code"]

    REPO --> TS --> GREPO
    TS -.-> TSG -.-> GREPO
    SCIP --> GREPO
    LSP --> GREPO
    STATIC --> GREPO
    JARVIS -.-> GREPO
    REPO -.-> JOERN -.-> GREPO
    REPO -.->|lịch sử commit| GD
    SCHEMA --> LIVE --> DB
    DB --> GS
    DB --> ES
    REPO --> RS
    GS --> GTASK
    TRACE --> GS
    GS --> VERIFY
    ES --> TESTS
    TESTS -.-> DAIKON
    GS & ES & RS -->|stdio| AGENT

    classDef opt stroke-dasharray: 5 5,color:#666
```

Ghi chú cho sơ đồ:
- Layer 2 là chuỗi dự phòng của đợt 6: SCIP chạy được thì LSP bị bỏ qua (`layers.lsp = skipped`); cả hai không chạy được thì
  dùng resolver tĩnh, và lời gọi không xác định giữ cạnh `MAY_CALL` confidence thấp (§6.4).
- Có SCIP (hoặc bất kỳ layer tùy chọn nào) thì mỗi lần `build_or_update_graph` dựng lại đầy đủ; không có thì cập nhật từng phần.
- `G_task` và `Trace` không nằm trong graph lưu trong SQLite: chúng được dựng theo `task_id` mỗi khi agent gọi `find_task_anchors`.
- `verify` và `run_relevant_tests` chạy trên bản sao mã nguồn đã lưu của graph, dựng graph ứng viên bằng đúng resolver của graph gốc.

---

## 2. Đối chiếu theo từng mục

### 2.1 §4 Arch-CPG và schema `S`

| Thành phần | Proposal | Code | Trạng thái |
|---|---|---|---|
| `G_code` | AST_CHILD, CFG_NEXT, DATA_DEPENDS_ON, CONTROL_DEPENDS_ON (Joern/tree-sitter) | Đủ 4 loại cạnh trong schema; Joern (frontend Python `pysrc2cpg`) qua `joern_runner.py`, `code_graph.py` | 🟡 tùy chọn (`VGAR_JOERN=1`) |
| `G_repo` | Module, File, Class, Function, Method, Field, GlobalVariable, TestCase, ConfigEntry, Route, Schema; CONTAINS, IMPORTS, CALLS, INHERITS, IMPLEMENTS, REFERENCES, TESTS, CONFIGURES | Đủ loại node trong schema (`Test` thay `TestCase`, thêm `CallSite`, `Import`, `Identifier`, `Repository`); Field/GlobalVariable/REFERENCES từ tree-sitter-graph | ✅ (Field/REFERENCES 🟡 khi bật tsg) |
| `G_arch` | Component, Port, Connector, Service, Module, DeploymentUnit, ExternalSystem; DEPENDS_ON, EXPOSES_PORT, CONSUMES_PORT, COMMUNICATES_WITH, CONTAINS_COMPONENT, DEPLOYS_TO | Đủ trong schema; `arch_lift.py` sinh Component (có `cohesion`, `coupling`), Port, Connector, ExternalSystem; Service/DeploymentUnit/Route/ConfigEntry khi repo có tín hiệu (config, deployment, route) | ✅ |
| `G_task` | Issue, BugReport, Requirement, UserStory, AcceptanceCriterion, FailingTest, ErrorMessage, StackTraceFrame, Constraint, Actor; MENTIONS, TRACES_TO, TESTS, DEPENDS_ON, CONFLICTS_WITH, REPRODUCES | Đủ 10 loại node (`task_overlay.py`), MENTIONS, TRACES_TO, REPRODUCES, DEPENDS_ON, CONFLICTS_WITH (`task_graph.py`) | ✅ 🔁 overlay theo task |
| `Lift` | heuristic theo package, import/call density, ... | `arch_lift.py`; `DEPENDS_ON` có `weight`, `call_count`, `import_count` | ✅ |
| `Trace` | task → component/code/test | `trace_links.py`; TR-1: top-1 P 0,70 / R 0,50; ngưỡng ≥ 0,7: P 0,45 / R 0,58 (31 task dev; `tv2_tr_1_trace_links_run_2026-11-10.md`) | ✅ |
| `S` | TN, TE, beta, delta, Gamma; kiểm `G ⊨ S` | `src/vgar/contracts/schema.py` (NODE_TYPES, EDGE_ENDPOINTS, thuộc tính); `validate_graph_document` chạy ở mọi lần dựng và trong `verify` | ✅ |
| `Evidence` | bundle 9 trường (§8.5) | `patch_evidence.py`: 6 trường đo được, 3 trường `NOT_RUN` (typecheck, lint, semantic invariant); `score(patch)` dạng khoảng | 🟡 |

### 2.2 §6 Construction pipeline

| Bước §6.1 | Code | Trạng thái |
|---|---|---|
| [1] Parse | `PythonGraphBuilder.build`, tree-sitter 0.25 + `tree_sitter_python` | ✅ |
| [2] `G_code`, `G_repo` | `_extract_file`, `_link_imports`, `_link_inheritance`; `_run_joern` khi bật | ✅ / 🟡 |
| [3] Nối symbol giữa file (§6.4) | SCIP → LSP (chỉ khi SCIP lỗi) → resolver tĩnh → MAY_CALL (đợt 6); mỗi cạnh có `confidence`, `provenance.source_tool` | ✅ (từ 24/11) |
| [4] Lift `G_arch` (§6.5) | `_lift_architecture` | ✅ |
| [5] `G_task` (§6.6) | `TaskOverlayBuilder` + `grounding.py`, gọi từ `find_task_anchors` | ✅ 🔁 |
| [6] Trace | `trace_links.py` (cùng overlay) | ✅ 🔁 |
| [7] Serve qua MCP | `LiveGraphBuilder` → SQLite → `graph_server.py` | ✅ |

### 2.3 §9 Workflow và §10 MCP

| Mục | Proposal | Code | Trạng thái |
|---|---|---|---|
| §9.1 vòng agent | `search_task_anchors` → `get_context_subgraph` → callers/callees/path → sửa → verify/test/impact | `find_task_anchors` → `get_related_context` (hoặc resource `vgar://graph/subgraph/{id}?k=2`) → tool cùng tên; vòng lặp do OpenCode/Claude Code chạy | ✅ 🔁 |
| §9.2 `extract_context_graph` | k=2, 6 feature, `budget_tokens=12000` | `retrieval.py`: 6 feature (task_similarity 0,5; graph_distance 0,2; failing_test_proximity 0,2; edge_confidence 0,1; recent_change_frequency 0,1; public_api_risk 0); budget mặc định **4000**, trần 12000 | ✅ 🔁 |
| §9.3 impact | đi ngược CALLS, IMPORTS, TESTS, DEPENDS_ON, Port; risk features | `impact.py`, `port_check.py`; IM-1 ĐẠT (`tv2_im_1_impact_run_2026-11-09.md`) | ✅ |
| §10.2 resources | 8 URI | đủ 8 (thêm biến thể `subgraph/{id}` không `?k=2`) | ✅ |
| §10.3 tools | 11 tool lõi | đủ 11 (10 ở `vgar-graph`, `run_relevant_tests` ở `vgar-execution`); thêm `get_related_tests`, `run_pytest`, `read_file`, `health` | ✅ 🔁 |
| §10.4 prompt | `repair_with_graph_context`, 7 bước | `src/vgar/mcp/proposal/prompts.py`, đúng 7 bước | ✅ |
| §10.5 security | path jail, read-only mặc định, write tách riêng, allowlist lệnh, timeout, không lộ secret, audit, chống prompt injection | `leased_root`/`inside`/`_same_repository`; chỉ `build_or_update_graph` ghi; `VGAR_ALLOWED_SELECTORS`; pytest 120 s, output 12 KB, đọc file ≤ 64 KiB, build 900 s, context ≤ 12000 token và ≤ 32 KiB; `scrub_secrets`/`redact`; audit JSONL mọi lời gọi (chỉ ghi hash của diff); `metadata.untrusted` | ✅ (typecheck/lint không có trong allowlist vì chưa nối vào MCP) |

### 2.4 §11 Incremental update

| | Proposal | Code / kết quả | Trạng thái |
|---|---|---|---|
| Thuật toán | parse lại file đổi, relink phần bị ảnh hưởng, O(Δ + Fanout(Δ)) | `IncrementalGraphBuilder`: parse lại theo Δ (cache hit ≥ 98,7%), **link lại toàn repo** (O(N)) | 🟡 |
| Đo U1 | cold, warm, changed files, affected nodes, cache hit | 4 repo, 12/12 kịch bản trùng build lại, nhanh hơn 3,2–11,1 lần (django 3,3×) (`tv2_u1_incremental_2026-11-11.md`) | ✅ đo |
| Khi có SCIP/LSP/layer | – | mọi lần là dựng lại đầy đủ (ShopFlow khoảng 3 s); `changed_files` tính bằng hash (đợt 6) | 🔁 |

### 2.5 §12 Verification checks (`verify_patch_graph_constraints`, `run_relevant_tests`)

| Check | Proposal | Code | Trạng thái |
|---|---|---|---|
| §12.1 schema | type, endpoint, property, anchor | `validate_graph_document` trên graph ứng viên | ✅ |
| §12.2 cycle mới so với baseline | có | `structural_check.py` (IMPORTS cycle tương đối baseline), `source_imports` | ✅ |
| §12.2 layer rule, forbidden import | có | subcheck `forbidden_imports`, layer policy do host khai báo | ✅ (khi host có rule) |
| §12.2 xoá public port | có | `port_check` (`lost`, `removed_api`) | ✅ |
| §12.2 fanout tăng | có | luôn `NOT_RUN` ("fanout increase is not measured") | ❌ |
| §12.3 API | signature, symbol bị xoá, route/schema field, caller | `api_check.py`: signature và symbol public bị đổi/xoá, có `callers_in_repo`; route/OpenAPI field: không | 🟡 |
| §12.4 invariant ngữ nghĩa | Daikon-style | `invariants.py`, `daikon.py`; spike bắt được mutant; trong Docker trả `NOT_RUN` (chưa lấy trace ra) (`l5_invariants_run_2026-11-14.md`) | 🟡 tắt |
| §12.5 test | fail → pass, regression, broader suite, coverage | `run_patch_tests`: trước/sau, `previously_failing_fixed`, `regressions`; `broader_suite`, `coverage` = `NOT_RUN` | 🟡 |
| §8.5 typecheck/lint | `static_typecheck_passed`, `lint_passed` | có ở đường repair cũ (`repair/executor.py`); trong evidence MCP = `NOT_RUN` | 🟡 |

### 2.6 §13 Evaluation và §14 Milestones

| Kết quả | Trạng thái | Số chính |
|---|---|---|
| R1 retrieval (50 task dev Verified) | ✅ dev, ❌ held-out | Embedding mạnh nhất (R@1 file 0,412, MRR hàm 0,425); cấu hình server đang dùng là `task_trace` (A2, `RetrievalConfig()` mặc định, `may_call_factor` 1,0): R@1 file 0,337, MRR hàm 0,253; biến thể tốt nhất `task_trace_rt1` (`may_call_factor` 0,5, chưa đặt làm mặc định): 0,377 / 0,270; graph không hơn BM25/embedding có ý nghĩa; task trace có ích (A2 − A1 R@5 hàm +0,131, p Holm 0,024); graph+bm25+neighbor hơn bm25+neighbor R@1 file +0,140 (`tv2_r1_embedding_frontier_2026-11-17.md`) |
| G1 chất lượng graph (150 lời gọi gán nhãn) | ✅ 4/5 metric | CALLS P 1,000 / R 0,418; CALLS+MAY_CALL P 0,486 / R 0,609; trace link như §2.1; component boundary: chưa (`tv2_g1_graph_quality_2026-11-17.md`) |
| U1 incremental | ✅ | như §2.4 |
| I1 impact so với đọc diff | ❌ | có script (`measure_patch_impact.py`, `ablation_matrix/run_i1_multifile.py`), chưa thấy báo cáo kết quả |
| GD1 GraphDiff | 🟡 | benchmark 68 commit dựng sẵn có số (§3); nhãn tay trên lịch sử thật chưa có |
| V1 verification, RP1 repair, M1 usability, AB A0–A5 | ❌ / phần TV1, TV3 | A0–A5 mức retrieval có A1, A2, A3; mức agent chỉ có A0 vs full qua OpenCode |
| Held-out (sau freeze) | ❌ | bản freeze R1 còn nháp |
| Milestones | – | M1 gần đạt (U1 + T1); M2 chưa đạt tiêu chí (graph không hơn BM25/embedding trên dev); M3, M4 thiếu kết quả đo; M5 gần đạt (với SCIP: recall CALLS 0,418 → 0,527, precision CALLS + MAY_CALL 0,486 → 0,687, precision riêng CALLS 1,000 → 0,967; dự phòng chạy được) |

---

## 3. Tools của proposal: tích hợp, kết quả và lý do

| Layer | Tool | Trong code | Chạy trong demo MCP? | Kết quả thực nghiệm | Lý do quyết định |
|---|---|---|---|---|---|
| 1 | tree-sitter | ✅ | **Có**, luôn | mọi graph | Lõi bắt buộc §5.4 |
| 1 | tree-sitter-graph | ✅ `tsg_extractor.py` | Tùy chọn | CALLS không hơn resolver gốc (R 0,418); REFERENCES P 0,978 / R 0,333; build chậm 3,6–5,3× | Không cải thiện retrieval, cần binary Rust → tắt |
| 2 | SCIP (scip-python 0.6.6) | ✅ `scip_resolver.py` | **Có, mặc định từ đợt 6** | G1: CALLS R 0,418 → 0,527, P 0,967; R1: MRR hàm −0,021, 41/50 task chạy được (`tv2_r1_scip_2026-11-18.md`); ShopFlow: CALLS 87 → 136, MAY_CALL 67 → 5, 2,9 s/lần dựng; OpenCode: 6/6 lần dựng `ready` | §5.4 xếp vào lõi bắt buộc; chất lượng graph tăng; thêm khoảng 3 s mỗi lần dựng |
| 2 | LSP (pyright 1.1.414) | ✅ `lsp_resolver.py` | **Có, dự phòng** khi SCIP lỗi | ShopFlow: một mình cho đúng cùng 136 CALLS như SCIP; chạy cùng SCIP không thêm cạnh, tốn +1,9 s | §5.4 "SCIP hoặc LSP"; §6.4 chuỗi SCIP/LSP/analyzer |
| 2 | PyCG | ❌ | – | không chạy xong xarray, cần vá cho Windows (08/11) | Thay bằng JARVIS |
| 2 | JARVIS | ✅ `jarvis_runner.py` (Docker) | Tùy chọn | fixture: CALLS R 0,237 → 0,441, P 1,0; R1: lỗi 9/50 task (AttributeError, timeout 120 s), không cải thiện | Cần Docker, lỗi nhiều, không lợi cho retrieval → tắt |
| 2 | ts-morph, SootUp/WALA | ❌ | – | – | Cho TypeScript/Java; demo chỉ Python |
| 3 | Joern (`pysrc2cpg`) | ✅ `joern_runner.py` (Docker) | Tùy chọn | `G_code`: 332/332 guard clause đúng sau khi adapter cắt cạnh `raise` sai; R1: không cải thiện, timeout 1/50 (sympy, 900 s) (`tv2_l3_1_g_code_run_2026-11-09.md`) | Retrieval không dùng `G_code`; proposal M5 ghi "optional"; cần Docker |
| 3 | CodeQL, Glean, Kythe | ❌ | – | – | Chưa làm |
| 2+3 | Bật cùng tsg + JARVIS + Joern | – | – | R1: không cấu hình nào tốt hơn; build ×19 (12 s → 202 s), 1,3 h → 5,6 h (`tv2_r1_full_layers_2026-11-16.md`) | Giữ tắt mặc định |
| 4 | RefactoringMiner | ✅ `refactorings.py` (Java) | Không (offline, R1 `--history graphdiff`) | ast + RM F1 0,94; ast 0,86 (benchmark 68 commit dựng sẵn); PyRef chính thức P 0,997 / R 0,998 (`graphdiff_ast_vs_proposal_tools_2026-11-14.md`) | GraphDiff xử lý lịch sử, không xử lý patch của agent; §10 không có tool cho nó; không có Java thì dùng `ast` |
| 4 | GumTree / DAT-GumTree | ❌ (chỉ trong benchmark) | – | GumTree + RM F1 0,81 (tính cả thay đổi comment/format), chậm khoảng 100× | Đo rồi loại |
| 4 | UTango | ❌ có chủ đích | – | – | Bản chính thức chỉ C#/Java, không parser; làm cho Python phải dựng lại GNN, mà proposal đã bỏ GNN (§0 mục 2, §16) |
| 5 | Daikon | ✅ `daikon.py` + bộ suy Python | Tắt | spike: bắt mutant trên demo-shop; trong Docker `NOT_RUN` | Chưa lấy được trace ra khỏi container |
| 5 | pytest | ✅ | **Có** | `run_relevant_tests`, `run_pytest` | Lõi §5.4 |
| 5 | mypy, ruff | ✅ ở đường repair cũ | Không | (25/11) trên ShopFlow gốc: mypy chỉ ra B09 (`email_address`), B12 (`None.to_dict`), dòng của B10; ruff `B006` chỉ ra B04 → 4/17 lỗi | Chưa nối vào evidence MCP; ứng viên mở rộng rẻ nhất |
| 6 | SQLite | ✅ | **Có** | – | §5.4 cho phép thay Kùzu |
| 6 | Kùzu / Neo4j | ❌ | – | – | SQLite đủ cho MVP |
| 6 | MCP SDK | ✅ SDK 2.2.0 | **Có** | 3 server, stdio, chế độ `2026-07-28` và legacy | – |

---

## 4. Thay đổi so với proposal và lý do

| # | Thay đổi | Proposal | Code | Lý do |
|---|---|---|---|---|
| 1 | `G_task`/`Trace` là overlay theo task | `build(repo_path, task)` | graph repo dựng một lần; overlay theo `task_id` khi gọi `find_task_anchors` | Một graph phục vụ nhiều task, không dựng lại |
| 2 | Tên và chữ ký tool | `search_task_anchors(issue)`, `get_context_subgraph(anchor, k=2)`, `get_related_context(anchor_ids, budget_tokens)` | `find_task_anchors(issue_text, graph_version, task_id, …)`, `get_related_context(anchor_ids, graph_version, task_id, budget_tokens=4000, …)` | Gắn mỗi lời gọi với đúng snapshot (`graph_version`), từ chối version đã cũ (đợt 4) |
| 3 | `diff` tùy chọn | `verify_patch_graph_constraints(diff)`, `run_relevant_tests(diff)` | `diff=""` → server tự tính diff giữa thư mục làm việc và mã nguồn đã lưu của graph | Agent gõ lại diff hay sai (lượt OpenCode 22/11), đợt 3 |
| 4 | Tách 3 server | "MCP server" | graph / execution / repository | Tách quyền: đọc graph, chạy test, đọc file (§10.5) |
| 5 | Budget mặc định 4000 | `budget_tokens=12000` (§9.2) | mặc định 4000, trần 12000 (§10.5), response ≤ 32 KiB | Output > 50 KB bị OpenCode cắt, agent đọc lại, nén ngữ cảnh nhiều lần (đợt 5) |
| 6 | Hình dạng output | không quy định | `vgar.context.agent.v1`, JSON gọn, `verify` trả bản tóm tắt, `status` ngoài cùng là kết luận | Output VGAR 1.485 → 595 KB, số lần bị cắt 11 → 0; agent hết báo nhầm NOT_RUN thành PASS (đợt 5) |
| 7 | Cạnh lời gọi | `CallSite --RESOLVES_TO--> Method`, `Function --CALLS--> Function` | `CallSite --CALLS--> Function/Method`; `HAS_METHOD`/`HAS_CALLSITE` chỉ có khi bật tsg (mặc định dùng `CONTAINS`) | Giữ một loại cạnh cho retrieval và impact |
| 8 | Resolver tự viết | không có | resolver tĩnh + MAY_CALL làm tầng dự phòng cuối | Có graph dùng được khi SCIP/LSP không chạy (§6.4 cho phép MAY_CALL confidence thấp) |
| 9 | Incremental | relink phần bị ảnh hưởng | link lại toàn repo; tắt khi có SCIP | Đơn giản, đúng (12/12); SCIP lập chỉ mục cả repo |
| 10 | GraphDiff | RefactoringMiner/GumTree/UTango | ast + RefactoringMiner, offline | GumTree thua và chậm; UTango cần GNN |
| 11 | Evidence | 9 trường, score một số | 6 trường đo + 3 `NOT_RUN`; score là khoảng `(lower, upper)` | Không giả số cho trường chưa đo (§8.5: evidence, không phải proof) |
| 12 | `public_api_risk` | feature xếp hạng | trọng số 0 trong cấu hình hiện tại | – |
| 13 | Vòng điều phối §9.1 | agent hỏi MCP | do coding agent có sẵn chạy; repo không tự điều phối (phần agent LangChain cũ đã gỡ 12/11) | §10.1: MCP là lớp triển khai chính |
| 14 | Đa ngôn ngữ (RQ1) | đa ngôn ngữ | chỉ Python | Phạm vi 2 tuần, benchmark SWE-bench là Python |

### 4.1 Trong demo, vai trò của Layer 3 và Layer 4 do phần nào đảm nhận

| Layer proposal | Vai trò trong proposal | Trong demo MCP do phần nào làm | Mất gì so với proposal |
|---|---|---|---|
| **3 · `G_code` (Joern/CodeQL)** | CPG chi tiết: CFG, dataflow, control dependence; impact và verification chính xác hơn | §6.2 cho phép "lightweight AST/call graph": node `CallSite` + cạnh `CALLS`/`MAY_CALL` từ SCIP/LSP/tĩnh. Impact đi ngược `CALLS`, `IMPORTS`, `TESTS`, `DEPENDS_ON`, Port (`impact.py`). API check dùng module `ast` của Python so symbol public trước/sau (`api_check.py`). Vòng import tính từ cạnh `IMPORTS` và từ mã nguồn (`structural_check.py`, `source_imports.py`) | Không có dataflow/control dependence: impact theo lời gọi và import, không theo luồng dữ liệu; cờ `narrow_with_dataflow` (cần Joern) chưa đo |
| **4 · GraphDiff (lịch sử commit)** | Làm sạch commit (tách refactor, format khỏi sửa lỗi) cho học/đánh giá và feature `recent_change_frequency` | Patch của agent: `resolve_diff`/`worktree_diff` so thư mục làm việc với mã nguồn đã lưu (diff kiểu `git diff`, `difflib`); symbol bị đổi lấy từ dòng thay đổi (`impact.py`, `baseline_changed_lines`) và so cây `ast` (`api_check._changed_scope`). Lịch sử commit: **server không dùng** (`get_related_context` chạy với `use_history=False`), nên `recent_change_frequency` luôn nằm trong `unavailable_features` | Retrieval không có feature lịch sử; GraphDiff chỉ dùng trong thí nghiệm R1 `--history graphdiff` |

### 4.2 Công thức trong proposal và cách hiện thực

| Công thức (proposal) | Hiện thực trong code | Khác ở đâu |
|---|---|---|
| §6.4 cạnh có `confidence` + `provenance` (ví dụ 0,86, `source_tool`) | `builder._resolve_calls`: SCIP 0,98; LSP 0,95; constructor 0,95 (0,60 nếu chỉ khớp tên duy nhất); import chính xác 0,95; gọi qua dấu chấm 0,90; tham số có annotation 0,85; `self.` 0,80; khớp tên duy nhất 0,60. `provenance` có `rule_id`, `source_tool`, `source_tool_version`, `source_revision` | Proposal không cho giá trị; nhóm đặt bảng giá trị cố định theo loại liên kết |
| §6.4 `MAY_CALL[confidence=0.42]` | `may_call.confidence = min(0,50; 0,6·tool_precision + 0,2·type_match + 0,2·import_coherence)`, `type_match` luôn 0, tool tên = 0,5; bỏ lời gọi có > 5 ứng viên; JARVIS: một đích = 0,75, cộng dồn trọng số 0,6 | Công thức do nhóm đặt (L2-2, 08/11) |
| §6.5 `cohesion = internal / (internal + external + ε)`, `coupling = external / max(1, n_entities)` | `arch_lift.py:389-390` đúng công thức | Giữ nguyên |
| §6.5 `DEPENDS_ON(c1, c2, weight)` | `weight = call_count + import_count` giữa hai component | Giữ ý, chi tiết hoá trọng số |
| §7.4 `confidence = w1·agreement + w2·coherence + w3·(1 − tangle_risk) + w4·test_relevance + w5·trace_relevance` | `graphdiff.score_edit`: w1 0,3; w2 0,2; **w3 0** (không có UTango, `tangle_risk = None`); w4 0,25; w5 0,25; chuẩn hoá lại theo các số hạng có giá trị (số hạng `None` bị bỏ khỏi tử và mẫu) | Bỏ số hạng tangle; chuẩn hoá khi thiếu số hạng |
| §8.2 `Recall@B = \|C ∩ F*\| / \|F*\|` | `F*_approx` = hàm gold + các hàm có tên xuất hiện trên dòng được thêm của patch gold và chỉ có một định nghĩa (`evaluation/retrieval/frontier.py`); thêm Hit@k, Acc@k, MRR để so với bài báo | `F*` thật cần gán nhãn; dùng bản xấp xỉ |
| §8.4 kiểm `G ⊨ S` trong `O(\|V\| + \|E\|)` | `validate_graph_document`: kiểm loại node, endpoint cạnh, thuộc tính bắt buộc, một lượt qua node và cạnh | Có script `scripts/bench_schema_validation.py`; mình chưa kiểm lại số đo thời gian |
| §8.5 `score = Σ w·score − w_risk·impact_risk` | `score_patch` trả **khoảng** `(lower, upper)`: `lower` = tổng trọng số các trường PASS, `upper` cộng thêm trường chưa đo; trừ `w_risk·impact_risk` (chưa đo thì trừ cả `w_risk` ở `lower`). Trọng số tạm (`configs/mcp_server/ranking_weights.json`): tests 0,5; schema 0,15; API 0,15; architecture 0,1; semantic 0,1; impact_risk 0,2. Patch có check bắt buộc FAIL không được xếp trên patch đủ điều kiện | Proposal không cho trọng số; điểm là khoảng để không giả số cho trường chưa đo |
| §9.2 `rank_by(task_similarity, graph_distance, edge_confidence, failing_test_proximity, recent_change_frequency, public_api_risk)`, `budget_tokens=12000` | `retrieval._WEIGHTS`: 0,5 / 0,2 / 0,1 / 0,2 / 0,1 / 0,0; feature thiếu dữ liệu bị bỏ và ghi `unavailable_features`; token = byte UTF-8 / 4; budget mặc định 4000, trần 12000, response ≤ 32 KiB | Proposal không cho trọng số; đổi budget mặc định (đợt 5) |
| §9.3 `Impact_k` = node đến được từ `Touched` qua CALLS⁻¹, IMPORTS⁻¹, TESTS, DEPENDS_ON, CONSUMES/EXPOSES_PORT | `impact.py`: đúng tập cạnh, `max_hops` 1–5 (mặc định 2), `max_nodes` ≤ 1000 (mặc định 200), `min_confidence` 0,6 | Thêm giới hạn để tool không chạy quá lâu |
| §11.3 incremental `O(Δ + Fanout(Δ))` | parse lại O(Δ) (cache hit ≥ 98,7%), link lại O(N) | Chưa đạt; đo được nhanh 3,2–11,1 lần |

---

## 5. Kết quả thực nghiệm với agent thật (OpenCode, ShopFlow 17 lỗi, 105 test ẩn)

Chi tiết: `docs/status/tv2_opencode_ab_shopflow_2026-11-22.md`.

| Lượt | Mô hình | Server | FAIL / 105 | Bước 2 / 17 | Input + cache |
|---|---|---|---|---|---|
| B-en big-pickle medium (không MCP) | big-pickle medium | – | 17 | 14 | 4,57 triệu |
| A-en big-pickle medium | big-pickle medium | đợt 4 | 18 | 15 | 8,56 triệu |
| A-en big-pickle medium | big-pickle medium | đợt 5 | 18 | 15 | 13,27 triệu |
| A-en big-pickle medium | big-pickle medium | đợt 6 (SCIP) | 18 | 15 | 13,13 triệu |

(Không tính bước rerun. Các lượt nemotron cũ có FAIL 18–28, xem tài liệu A/B.)

Những gì các lượt này cho thấy:
- **Chất lượng:** có và không có VGAR ngang nhau (17–18 FAIL); ShopFlow chạm trần của phạm vi 5 prompt.
- **Bước 2 (rà lỗi):** nhánh VGAR tìm đúng 15/17, nhánh không VGAR 14/17; cả hai sót B05, B14.
- **Chi phí:** với big-pickle, nhánh VGAR tốn hơn ×1,9–2,9 token (với nemotron có lượt nhánh VGAR rẻ hơn, vì nhánh B đọc
  file rất nhiều). Nguyên nhân thay đổi theo đợt: output quá lớn (đã sửa ở đợt 5), rồi đến số lần gọi mô hình và cách mô hình
  gọi tool (song song hay từng tool một; chênh tới 6 triệu token giữa các lượt cùng cấu hình).
- **SCIP (đợt 6):** chạy ổn định trong phiên thật (6/6 lần dựng `ready`, khoảng 3 s), nhưng không đổi chất lượng hay token trên ShopFlow.
- **Các đợt sửa sinh ra từ thực nghiệm:** đợt 1 (README, kịch bản), đợt 2 (lỗi nhỏ, thông báo), đợt 3 (kiểm patch trên mã nguồn
  đã lưu, diff tùy chọn), đợt 4 (chặn version cũ, kiểm trước khi dựng lại, grounding tốt hơn), đợt 5 (thu nhỏ output, `status` là
  kết luận), đợt 6 (SCIP mặc định, LSP dự phòng, `verify` theo resolver của graph).

### 5.1 Diễn biến qua các đợt: vấn đề agent gặp → thay đổi → kết quả lượt sau

Mỗi đợt sửa sinh ra từ lỗi quan sát được trong log của lượt trước (trừ đợt 6, sinh ra từ yêu cầu của proposal). Số FAIL là
trên 105 test ẩn; "Bước 2" là số lỗi rà đúng trên 17. Chi tiết từng lượt: `tv2_opencode_ab_shopflow_2026-11-22.md`.

| Giai đoạn | Lượt (mô hình) | Server | Kết quả | Vấn đề thấy trong log | Thay đổi ở đợt kế tiếp |
|---|---|---|---|---|---|
| 22/11 sáng | lượt đầu `ses_e009` (my-combo), repo buggy cũ | trước đợt 1 | tìm 12/16 chỗ lỗi; cả 4 lần kiểm patch đều hỏng | agent **gõ lại diff** (mất dòng ngữ cảnh, sai đường dẫn, lẫn cả chữ giải thích); `search_symbols("Decimal")` báo INVALID_ARGUMENT; tool kiểm patch đòi thư mục làm việc phải trùng snapshot (phải `git stash`); cache `verify` trả kết quả cũ khi file đã đổi | **Đợt 1:** README thứ tự làm việc, kịch bản bản 2. **Đợt 2:** `search_symbols` bỏ qua module ngoài, gợi ý khi anchor rỗng, lỗi `SOURCE_DIFFERS_FROM_SNAPSHOT` nêu tên file, không cache kết quả ERROR |
| 22/11 trưa | clean run 1–2 (my-combo), ShopFlow 17 lỗi | đợt 2 | sửa đúng B03, B08, B11, B16; lần đầu `verify` PASS thật (sau stash) | vẫn gõ lại diff (hunk sai, thiếu header); để quên bản sửa trong `git stash`; `core.autocrlf=true` làm file thành CRLF nên graph báo khác snapshot | **Đợt 3:** kiểm patch trên **mã nguồn lưu trong DB**; `diff` tùy chọn, server tự tính từ thư mục làm việc; `checked_diff`, `NOT_CHECKED` cho file mới/xoá |
| 22–23/11 | A-vi 26 / B-vi 21 FAIL; A-en ① 22 / B-en ① 18 (nemotron) | đợt 3 | nhánh VGAR **kém** nhánh không VGAR; Bước 2: A 5–8, B 7 | agent **dựng lại graph trước khi kiểm** → `analyze` ERROR, `verify` NOT_RUN mà agent báo PASS; grounding khớp tên nguyên văn → anchor sai (ví dụ `Customer` ở 4/5 lỗi), đề tiếng Việt không có anchor; `search_symbols` nhiều từ trả 0 kết quả (19/19); server phục vụ version đã bị xoá và báo "rebuild graph" | **Đợt 4A:** tool đọc dùng mã nguồn đã lưu; `build_or_update_graph` kiểm thay đổi chưa kiểm trước khi dựng lại (`checks_before_update`); từ chối `graph_version` cũ; `search_symbols` nhận nhiều tên. **Đợt 4B:** grounding tách tên ghép, bắt thông báo lỗi trong câu văn, dự phòng tìm theo nội dung code |
| 23–24/11 | A-en ② 28 / B-en ② 25 (nemotron); big-pickle high 18 / 18; big-pickle medium 18 / 17 | đợt 4 | với big-pickle, chất lượng **ngang nhau**, Bước 2 A 15 / B 14; nhưng A tốn ×2,0 thời gian, ×2,4 token (high) | `get_related_context` trung bình 60,6 KB, **8/12 lần vượt 50 KB bị OpenCode cắt**; `verify` 48 KB (29 KB là 114 dòng chẩn đoán import thư viện chuẩn); JSON thụt lề dài thêm 14–31%; nén ngữ cảnh 3 lần; nemotron báo PASS khi kết luận là NOT_RUN (2/3 lượt) vì vỏ ngoài luôn `status: PASS` | **Đợt 5:** JSON gọn; mục context gọn, budget mặc định 4000, response ≤ 32 KiB; `verify` trả bản tóm tắt; `status` ngoài cùng là kết luận |
| 24/11 | big-pickle medium (Lượt lặp 5) | đợt 5 | 18 FAIL, Bước 2 15 (không đổi) | output 1.485 → 595 KB, bị cắt 11 → 0, `verify` khoảng 1 KB, agent báo đúng "NOT checked"; nhưng token **tăng** (13,6 triệu) vì Bước 2 có 59 lần gọi mô hình, mỗi lần 1 tool | Không sửa server (nguyên nhân ở cách mô hình gọi tool). **Đợt 6** đến từ RQ1/§5.4: SCIP mặc định, LSP dự phòng, `verify` theo resolver của graph |
| 24/11 | big-pickle medium (Lượt lặp 6) | đợt 6 | 18 FAIL, Bước 2 15 (không đổi) | SCIP `ready` 6/6 lần dựng, khoảng 3 s/lần, graph đủ cạnh (136 CALLS); token 13,9 triệu, không giảm | – |

**Cách đọc diễn biến:**
- **Độ tin cậy của tool tăng rõ qua các đợt:** từ "4/4 lần kiểm patch hỏng" (lượt đầu) đến kiểm chạy được không cần agent tự
  gõ diff (đợt 3), không còn kết luận sai do dựng lại graph trước khi kiểm (đợt 4), không còn output bị cắt và kết luận được
  báo đúng (đợt 5), và tool open-source chạy thật trong MCP (đợt 6).
- **Chất lượng sửa lỗi không tăng theo đợt** vì hai lý do:
  (1) với mô hình yếu (nemotron), kết quả dao động mạnh giữa các lượt (A 22–28, B 18–25) và phụ thuộc vào việc agent có theo đúng
  quy trình không;
  (2) với mô hình mạnh (big-pickle), cả hai nhánh đều đạt 17–18 FAIL, tức trần của phạm vi 5 prompt (17 FAIL còn lại thuộc các lỗi
  không có trong prompt), nên không còn chỗ để VGAR tạo khác biệt trên ShopFlow.
- **Chi phí thay đổi theo nguyên nhân khác nhau ở từng đợt:** trước đợt 5, chủ yếu do output tool quá lớn (bị cắt → đọc lại → nén
  ngữ cảnh). Sau đợt 5, output nhỏ và không bị cắt, nhưng token do **số lần gọi mô hình** quyết định: cùng cấu hình, Bước 2 có lượt
  tốn 0,5 triệu (gọi song song) và có lượt tốn 6,7 triệu (gọi từng tool). SCIP (đợt 6) làm graph tốt hơn nhưng không đổi chi phí.
- **Nhánh không VGAR cũng cải thiện** khi kịch bản được sửa (ví dụ đề lỗi 5 được viết rõ hơn sau 22/11), nên so sánh chỉ có nghĩa
  giữa hai nhánh của cùng một giai đoạn.

---

## 6. Chưa làm và giới hạn cần ghi trong báo cáo

1. Held-out R1 sau freeze; số task sửa ≥ 2 file trong Verified chưa đếm (bộ dev `min1`: 5/50 task nhiều file).
2. I1 (impact so với đọc diff), V1, GD1 (nhãn tay), component boundary của G1.
3. Ablation A0–A5 ở mức agent; baseline "agent default exploration" của §13.1.
4. Fanout check, typecheck/lint trong evidence MCP, invariant ngữ nghĩa khi chạy Docker.
5. Incremental theo phần bị ảnh hưởng (§11.2); incremental khi có SCIP.
6. CodeQL/Glean/Kythe, Kùzu/Neo4j, UTango, đa ngôn ngữ.
7. Retrieval: graph chưa hơn BM25/embedding trên dev; dự phòng text/embedding trong `get_related_context` (§15) chưa có.
8. Kết quả agent: mỗi cấu hình 1 lượt trên một repo đã chạm trần; cần lặp ≥ 3 lượt và benchmark khó hơn.
