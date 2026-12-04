# L4-3: phát hiện commit lẫn lộn kiểu UTango, không dùng GNN (03/12/2026)

Trạng thái: **bản nháp, chờ duyệt.**

Căn cứ:
- Proposal §7.3 bước [2] "UTango-style clustering / dependency + textual coherence", §7.4 thành phần
  `w3·(1 − tangle_risk)`, §7.5 (đánh giá).
- Plan 2 tuần, dòng L4-3.
- Nghiên cứu: `docs/status/tv2_utango_research_2026-12-03.md`.

Spec này sửa lại mục "Out of scope: L4-3" của `2026-11-14-layer4-graphdiff-design.md`. Lý do: §7.3 yêu cầu **phương
pháp kiểu UTango** (gom cụm theo phụ thuộc + độ gần về chữ), chứ không yêu cầu chạy model GNN của UTango.

## 1. Mục đích

GraphDiff hiện để `is_tangled_risk = null` và `w3 = 0`. Vì vậy, một commit "Fix X" có kèm refactor hay đổi việc khác
vẫn cho mọi edit cùng một mức tin cậy. L4-3 tách các edit của một commit thành cụm. Edit nằm ngoài cụm chính bị gắn
rủi ro "lẫn lộn", nên confidence của nó thấp đi.

## 2. Mục tiêu / không làm / tránh

- **Mục tiêu:**
  - `is_tangled_risk` (bool) cho từng edit và `tangle_risk` ∈ [0, 1] trong `confidence_terms`;
  - bật `w3`;
  - đo chất lượng tách cụm trên commit lẫn lộn nhân tạo của repo Python.
- **Không làm:**
  - GNN hay model học;
  - đưa ra MCP (GraphDiff vẫn chạy offline);
  - đổi schema graph;
  - ngôn ngữ khác Python;
  - tách ở mức dòng hay hunk (đơn vị là edit/entity, như GraphDiff hiện tại).
- **Tránh:**
  - một tín hiệu yếu (ví dụ cùng package) nối mọi edit thành một cụm duy nhất;
  - kết quả phụ thuộc thứ tự duyệt (phải tất định);
  - làm GraphDiff chậm rõ rệt (mục tiêu: thêm < 10% thời gian `run_graphdiff`).

## 3. Các cách đã xét

| Cách | Mô tả | Đánh đổi | Quyết định |
|---|---|---|---|
| A. Voter theo cặp + gộp nhóm kiểu agglomerative, liên kết max, dừng theo ngưỡng (Herzig & Zeller 2013) | Mỗi cặp edit có điểm = max các voter; gộp nhóm khi điểm ≥ ngưỡng | Có trong tài liệu, giải thích được, tất định. Liên kết max + dừng theo ngưỡng **tương đương thành phần liên thông** của đồ thị "cặp có điểm ≥ ngưỡng", nên cài đặt bằng union-find là đủ | **Chọn** |
| B. Chỉ dùng phụ thuộc trong graph (CALLS/REFERENCES), bỏ chữ và lịch sử | Đơn giản hơn | Không đúng "textual coherence" của §7.3; bỏ sót cặp chỉ liên quan qua tên | Gộp vào A thành các voter |
| C. Chuyển UTango sang Python | GCN + gom cụm có giám sát | Cần parser, dữ liệu Python có nhãn, GNN; proposal §0/§16 đã bỏ GNN khỏi lõi | Loại |

## 4. Thiết kế

### 4.1 Đơn vị và voter

Đơn vị: các `GraphEdit` của **một commit** (đầu ra của `type_commit_edits`), kể cả edit trong file test (chúng giúp nối
edit sửa lỗi với test).

Mỗi voter nhận một cặp edit và trả giá trị trong [0, 1], hoặc "không áp dụng":

| Voter | Giá trị | Nguồn (đã có) | Tương ứng trong tài liệu |
|---|---|---|---|
| `call` | confidence của cạnh `CALLS`/`MAY_CALL` nối trực tiếp hai node (một trong hai chiều); không có cạnh thì 0 | snapshot graph (`SnapshotIndex`, thêm bảng kề) | CallGraph (Herzig) |
| `data` | 1 nếu hai entity cùng đọc hoặc ghi một `Field`/`GlobalVariable` (cạnh `REFERENCES` / reads của TSG); còn lại 0 | snapshot graph | DataDependency (Herzig) |
| `proximity` | Chỉ khi cùng file: `1 − khoảng_cách_dòng / số_dòng_file` | span `before`/`after` của edit | FileDistance (Herzig) |
| `test_link` | 1 nếu một file test bị sửa trong commit liên kết với cả hai entity (`tests_of` / `test_imports`) | `SnapshotIndex` | — |
| `cochange` | Jaccard của tập commit chạm file A và file B, chỉ tính trên các commit **cũ hơn** commit này trong cửa sổ; khác file mới dùng | `CommitHistory` đã đọc | ChangeCouplings (Herzig) |
| `textual` | Jaccard của tập identifier (≥ 3 ký tự, tách camel/snake, bỏ từ khoá Python) trong mã của hai entity sau thay đổi (đã xoá thì lấy bản trước) | blob đã đọc trong GraphDiff | "textual coherence" (§7.3); thay cho name flow của Flexeme |

`PackageDistance` của Herzig **không dùng làm voter**. Với liên kết max, nó nối hầu hết edit cùng package thành một cụm
(vi phạm "tránh" thứ nhất). Có thể thử lại như một phép ablation.

**Điểm của một cặp = max các voter áp dụng được.** Quy tắc max là lựa chọn của nhóm: chỉ cần một quan hệ mạnh là đủ để
coi hai edit cùng một việc. Bài Herzig không cho biết rõ cách gộp điểm giữa các voter.

### 4.2 Gom cụm và rủi ro

1. Nối mọi cặp có điểm ≥ `link_threshold` (mặc định 0,5, chỉ chỉnh trên tập dev nhân tạo). Mỗi thành phần liên thông là một cụm (union-find, duyệt theo thứ tự `(path, entity)` để tất định).
2. Commit có 1 cụm: mọi edit có `tangle_risk = 0`, `is_tangled_risk = False`.
3. Commit có ≥ 2 cụm:
   - **cụm chính** là cụm có tổng `test_relevance + trace_relevance` lớn nhất (cụm gắn với commit message và test). Nếu hoà thì lấy cụm nhiều edit hơn, rồi đến `(path, entity)` nhỏ nhất;
   - edit trong cụm chính: `tangle_risk = 0`;
   - edit ngoài cụm chính: `tangle_risk = 1`, `is_tangled_risk = True`.
4. Commit chỉ có 1 edit: `tangle_risk = 0`.
5. Evidence thêm, ví dụ: `tangle: cluster 2/3 (3 edits), main cluster by trace`, `tangle link: call|data|...` (voter làm nối edit vào cụm).

Thứ tự trong `score_edit`: `test_relevance` và `trace_relevance` phải được tính **trước** khi chọn cụm chính. Bước gom cụm
chạy theo commit, sau khi đã chấm các thành phần khác, rồi mới tính `confidence`.

### 4.3 Thay đổi trong code

| File | Thay đổi |
|---|---|
| `src/vgar/graph/tangle.py` (mới) | `TangleConfig(link_threshold=0.5, voters=...)`, `cluster_commit(edits, commit, history, blobs, index, config) -> list[TangleResult]` (cụm, voter làm nối, `tangle_risk` của từng edit) |
| `src/vgar/graph/graphdiff.py` | `SnapshotIndex` thêm bảng kề `CALLS`/`MAY_CALL` và tập biến được đọc/ghi theo node; `GraphEdit.is_tangled_risk: bool \| None`; `run_graphdiff` gọi `cluster_commit` sau khi chấm, rồi tính lại `confidence`; `_default_weights`: bật `tangle_risk` (đề xuất `0,25 / 0,15 / 0,2 / 0,2 / 0,2`, chỉ chỉnh trên tập dev của L4-7); `summary` thêm số commit có ≥ 2 cụm |
| `scripts/evaluate_tangle.py` (mới) | Sinh commit lẫn lộn nhân tạo và đo (§5) |
| `tests/test_tangle.py` (mới) | Như §6 |
| `scripts/evaluate_graphdiff.py`, `graphdiff_label_kit.py` | Kiểm lại các chỗ đang đọc `is_tangled_risk` như `null` |

## 5. Đánh giá

**Tập nhân tạo** (theo Herzig & Zeller), lấy từ các clone đầy đủ lịch sử mà R1 `--history` dùng
(`<git-root>/<owner>__<name>`, 12 repo Python của SWE-bench dev):

- **Commit nguồn:** commit không phải merge, có từ 1 đến 8 edit trong source, không chạm hơn 5 file. Đây là ước lượng
  "commit atomic". Không có nhãn tay, nên chính các commit nguồn có thể đã lẫn lộn, và kết quả là **cận dưới**.
- **Cách gộp:** chỉ gộp các commit cách nhau ≤ 14 ngày; mỗi commit nhân tạo gộp 2, 3 hoặc 4 commit, theo 3 cách:
  - `consec`: commit liên tiếp của cùng tác giả (đọc tác giả bằng dulwich trong script);
  - `pack`: file cách nhau ≤ 2 đoạn thư mục;
  - `coupl`: hai file từng được sửa cùng nhau ≥ 3 lần.
- **Cách chạy:** gom cụm trên **hợp các `GraphEdit`** của các commit nguồn (mỗi edit nhớ commit gốc), không cần dựng diff
  mới. Voter `cochange` loại chính các commit nguồn ra khỏi lịch sử.
- **Chỉ số:**
  - **precision kiểu Herzig**: số edit vào đúng cụm / tổng, ghép cụm với commit gốc theo cách tốt nhất;
  - **pairwise P/R/F1**: cặp cùng cụm so với cặp cùng commit gốc;
  - **phát hiện**: accuracy và F1 của "có ≥ 2 cụm" trên hỗn hợp commit nhân tạo và commit nguồn đứng riêng.
- **Chia tập:** theo repo, 6 repo làm dev (chỉnh `link_threshold` và trọng số voter), 6 repo làm test. Báo kết quả theo
  số commit gộp và theo cách gộp.
- **Mốc so sánh:** (1) mỗi file một cụm; (2) cả commit một cụm. Tham khảo thêm, không so trực tiếp được: Herzig & Zeller
  đạt 0,79 / 0,58 (Java, khi biết trước số cụm).

**Tác động xuống bước sau (tuỳ chọn):** chạy R1 `--history graphdiff` với `w3 = 0` và `w3 > 0`. Chạy sau lần đo R1 history
đầu tiên.

**Dữ liệu thật:** nếu có nhãn GD1, lớp "unrelated edit" được dùng để kiểm `is_tangled_risk`.

## 6. Test

1. Hai hàm gọi nhau trong một commit → 1 cụm, `tangle_risk = 0` cho cả hai.
2. Hai hàm không liên quan ở hai package, commit message nhắc một hàm → 2 cụm; hàm được nhắc là cụm chính; hàm kia có `is_tangled_risk = True`.
3. Cùng đọc một biến module → nối qua `data`.
4. `cochange` chỉ dùng commit cũ hơn (đổi thứ tự commit thì kết quả đổi đúng như dự tính).
5. Tất định: đảo thứ tự edit đầu vào thì kết quả không đổi.
6. Commit chỉ có 1 edit → `tangle_risk = 0`.
7. `textual` không đếm từ khoá Python hay identifier ngắn.
8. Hồi quy: không có voter nào vượt ngưỡng → mỗi edit là một cụm, chạy không lỗi; `w3` có trong `confidence`.
9. `evaluate_tangle.py` trên một repo git tạm có 3 commit dựng sẵn → precision tính đúng bằng tay.

## 7. Phần để người làm tự quyết

- Cách tách identifier, danh sách từ dừng.
- Ngưỡng thời gian 14 ngày và các giới hạn commit nguồn (1–8 edit, ≤ 5 file) có thể điều chỉnh, miễn ghi vào báo cáo.
- Định dạng file kết quả của `evaluate_tangle.py` (JSON + bảng Markdown, giống `evaluate_graphdiff.py`).

## 8. Rủi ro

- **Commit nguồn không thật sự atomic** → kết quả là cận dưới. Nhãn tay GD1 sẽ bổ sung.
- **Voter `call` phụ thuộc chất lượng graph:** khi SCIP/LSP tắt, nhiều lời gọi là `MAY_CALL` confidence thấp (≤ 0,5).
  Snapshot cho R1 nên build có SCIP.
- **Snapshot là graph ở `base_commit`**, nên entity đã bị xoá trong cửa sổ không có node, và voter `call`/`data` không áp
  dụng được cho nó. Khi đó chỉ còn `proximity`, `cochange`, `textual`.
