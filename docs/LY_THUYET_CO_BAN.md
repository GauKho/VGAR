# Lý thuyết cơ bản: chuẩn bị bảo vệ đồ án VGAR-MCP

Tài liệu ôn tập (08/12/2026), gồm ba phần:
1. Tree-sitter parse repo, file, code thành cây cú pháp như thế nào, theo code thật trong `src/vgar/graph/`.
2. Ba layer đầu trong proposal: chức năng, cách bổ trợ nhau, hiện trạng và lý do graph chưa hoàn thiện.
3. Kỹ thuật của Layer 2: SCIP, LSP, resolver tĩnh, MAY_CALL, và Layer 2 giúp gì cho Layer 1.
4. Layer 4, 5, 6: hiện đang giúp gì trong demo (GraphDiff, bằng chứng xác minh, SQLite + MCP server).

Nguồn: proposal `D:\kltn\proposal_vgar_mcp_final_corrected.md`, code trong `src/vgar/`, các báo cáo đo trong `docs/status/`.

---

# Phần 1. Tree-sitter: từ repo đến cây cú pháp

Tree-sitter không biết gì về "repo". Nó chỉ nhận bytes của **một file** và trả về **một cây cú pháp**. Phần repo và
phần biến cây thành đồ thị là code của VGAR.

## 1.0 Bên trong tree-sitter: từ grammar đến cây

1. **Grammar → parser C.** Người viết grammar mô tả cú pháp Python bằng `grammar.js`, ví dụ
   `class_definition: seq('class', field('name', $.identifier), ..., ':', field('body', $.block))`.
   Lệnh `tree-sitter generate` biến file này thành `parser.c`, trong đó có **bảng trạng thái LR(1)** (bảng action/goto).
   Gói `tree_sitter_python` mà VGAR import chính là `parser.c` đã biên dịch sẵn.
2. **Lexer + LR parsing.** Parser đọc từng token, giữ một ngăn xếp trạng thái. Mỗi bước nó tra bảng để chọn một
   trong hai việc:
   - **shift**: đẩy token vào ngăn xếp;
   - **reduce**: gộp các phần tử trên đỉnh ngăn xếp thành một node cha theo một luật của grammar.

   Nếu grammar có chỗ nhập nhằng, tree-sitter chạy **GLR**: tách thành nhiều nhánh song song, nhánh nào sai thì bị loại.

   Python có thụt lề, nên grammar còn kèm một **external scanner** viết bằng C. Scanner này sinh ra các token
   `INDENT`/`DEDENT` để biết `block` bắt đầu và kết thúc ở đâu.
3. **Error recovery.** Gặp code sai cú pháp, parser không dừng lại. Nó chèn node `ERROR`/`MISSING` vào chỗ lỗi và vẫn
   trả về cây cho phần còn lại. Khi đó `root_node.has_error = True`.
4. **Kết quả là một CST (concrete syntax tree).** Cây giữ mọi token, kể cả `class`, `:`, `(`. Mỗi node có:
   - `type`, ví dụ `"function_definition"`;
   - vị trí: `start_byte`/`end_byte` và `start_point` (dòng, cột tính theo byte, bắt đầu từ 0);
   - **named/anonymous**: node có tên như `identifier`, còn dấu câu là node vô danh;
   - **field**: tên vai trò của node con, ví dụ `name:`, `body:`, `function:`, `arguments:`.

Ví dụ:

```python
class Cart:
    def total(self):
        return sum(self.items)
```

cho ra cây (đã chạy thật với `tree-sitter 0.25.2` + `tree-sitter-python 0.25.0` ngày 08/12/2026):

```
(module
  (class_definition name: (identifier)               ; Cart
    body: (block
      (function_definition name: (identifier)        ; total
        parameters: (parameters (identifier))        ; self
        body: (block
          (return_statement
            (call function: (identifier)             ; sum
                  arguments: (argument_list
                    (attribute object: (identifier) attribute: (identifier)))))))))) ; self.items
```

Tự xem cây của một file bất kỳ (chạy trong `.venv`):

```
python -c "import tree_sitter_python as t; from tree_sitter import Language, Parser; print(Parser(Language(t.language())).parse(open('file.py','rb').read()).root_node)"
```

## 1.1 Cấp repo: VGAR tự liệt kê file

`builder.py:54` `discover_python_files` làm những việc sau:
- dùng `os.walk` đi qua toàn bộ thư mục;
- bỏ các thư mục trong `IGNORED_DIRECTORY_NAMES` và bỏ symlink;
- chỉ lấy file `*.py`;
- **sắp xếp theo đường dẫn**, để build ra cùng một kết quả mỗi lần chạy.

Sau đó `build()` (`builder.py:225`) parse **từng file độc lập**. Hệ quả quan trọng: tree-sitter **không thấy quan hệ
giữa các file**. Vì vậy sau khi parse xong, VGAR mới tự nối:
- import: `_link_imports`;
- kế thừa: `_link_inheritance`;
- lời gọi hàm: `_resolve_calls`.

Đây cũng là lý do có các layer SCIP/LSP/JARVIS. Chúng làm phần **phân giải tên và kiểu** mà tree-sitter không làm được.

## 1.2 Cấp file: một file thành một cây, rồi thành node File/Module

`builder.py:400` `extract_source`:
- `tree = self.parser.parse(source)`. Đầu vào là **bytes**, không phải str, vì mọi vị trí trong cây đều tính theo byte.
- Tạo node `File` và `Module`, cùng cạnh `Repository -CONTAINS-> File -CONTAINS-> Module`.
- `parse_status = "partial" if root_node.has_error`. Đây là chỗ dùng error recovery ở trên: file có lỗi cú pháp vẫn
  được lấy những gì parse được.
- Toàn bộ phần trích xuất nằm trong `try`. Nếu lỗi, VGAR chỉ **rollback node/edge của riêng file đó**
  (`builder.py:505-524`) và đánh dấu `parse_status = "failed"`. Graph của các file khác không bị ảnh hưởng.

## 1.3 Cấp code: đi trên cây để lấy định nghĩa và lời gọi

**`_walk_scope`** (`builder.py:533`) duyệt các node con có tên trong `body`:
- `class_definition`: tạo node Class, rồi đệ quy vào thân class, nên các `def` bên trong thành **Method**.
- `function_definition`: tạo Function/Method, rồi gọi `_walk_function_body`.
- `decorated_definition`: lấy text của decorator và bỏ qua stub `@overload`.
- `import_statement` / `import_from_statement` ở cấp module: tạo bản ghi import.
- `if`/`try`/`else`/`except`: chui vào `block` bên trong, vì định nghĩa có điều kiện vẫn thuộc scope hiện tại.

**`_walk_function_body`** (`builder.py:637`) đi sâu (DFS) vào thân hàm:
- gặp `call` thì tạo **CallSite**, dùng `child_by_field_name("function")` và `("arguments")`;
- gặp `def` hoặc `class` lồng bên trong thì **dừng**, để lời gọi trong hàm con không bị tính cho hàm cha.

Với ví dụ `Cart` ở trên, kết quả là: `Class Cart`, `Method Cart.total`, và `CallSite sum(...)` gắn vào `total`.
Mỗi node mang `range` lấy từ vị trí của node trong cây.

## 1.4 Đường thứ hai: TSG (tree-sitter-graph), dạng khai báo

Thay vì viết code Python để đi trên cây, file `src/vgar/graph/tsg/python.tsg` (271 dòng) viết **luật khai báo**.
Mỗi luật gồm:
- một **query pattern** khớp với hình dạng của cây;
- một **stanza** mô tả node/cạnh của graph cần tạo khi khớp.

Ví dụ:

```
(call function: (_) @callee) @call
{
  node @call.node
  attr (@call.node) type = "CallSite", name = (source-text @callee), pos = @call
  edge @call.enclosing_def -> @call.node      ; HAS_CALLSITE
}
```

Mẹo chính là **biến kế thừa** (`inherit .enclosing_def`, `.def_class`, ...). Giá trị được gán ở node cha và tự truyền
xuống các node con. Nhờ đó một lời gọi tự biết nó nằm trong `def` nào mà không cần viết code duyệt cây. Thứ không có
chủ (ví dụ lời gọi ở cấp module) được gắn vào node `Discard`, và extractor sẽ bỏ các node này.

Cách chạy (`tsg_extractor.py:72`):
- mỗi file gọi CLI một lần: `tsg python.tsg file.py --json --allow-parse-errors`;
- đọc JSON ra thành `TsgFileFacts`;
- `_merge_tsg_facts` (`builder.py:1714`) ghép các fact vào node đã có bằng khóa **(path, dòng bắt đầu, cột bắt đầu, tên)**.

Có hai cây được parse độc lập: một từ binding Python, một từ CLI dùng grammar v0.23.6 (ABI 14). Chúng được nối với
nhau chỉ bằng vị trí. Vì vậy chênh lệch grammar 0.23.6 so với 0.25.0 có ý nghĩa: nếu hai grammar sinh ra cây khác
nhau, fact sẽ rơi vào `unmatched`.

## 1.5 Tree-sitter làm được gì và không làm được gì

| Tree-sitter làm được | Không làm được, layer nào bù |
|---|---|
| Cấu trúc cú pháp và vị trí chính xác tới từng byte | Biết `sum` hay `self.items` trỏ tới đâu (SCIP/LSP) |
| Chịu được file lỗi cú pháp | Quan hệ giữa các file (`_link_imports`, `_resolve_calls`) |
| Nhanh, chạy được từng file riêng | Kiểu dữ liệu, dataflow (Layer 3, Joern) |
| Incremental parsing qua `tree.edit()` | VGAR **không dùng** `tree.edit()`. Phần incremental của VGAR làm ở cấp file, dùng hash nội dung (`incremental.py:315`) |

---

# Phần 2. Ba layer đầu trong proposal

Ba layer đầu trả lời ba câu hỏi nối tiếp nhau về code. Layer 1 cho biết code có những gì. Layer 2 cho biết các phần
đó nối với nhau ra sao. Layer 3 cho biết dữ liệu chảy thế nào bên trong từng hàm. Graph hiện tại làm tốt Layer 1,
làm được khoảng một nửa Layer 2, và chủ động tắt Layer 3. Phần chưa hoàn thiện chủ yếu nằm ở **Layer 2 và cách dùng
nó**, chứ không phải vì thiếu Layer 3.

## 2.1 Mỗi layer làm gì

| | **Layer 1: Trích xuất cú pháp** | **Layer 2: Làm giàu symbol/reference** | **Layer 3: Phân tích tĩnh sâu (CPG)** |
|---|---|---|---|
| Câu hỏi nó trả lời | *Trong file này có gì, nằm ở đâu?* | *Cái tên này trỏ tới định nghĩa nào, ở file nào?* | *Trong một hàm, câu nào chạy sau câu nào, giá trị đi từ đâu tới đâu?* |
| Công cụ (proposal §5.2) | tree-sitter, tree-sitter-graph | SCIP, LSP, PyCG/JARVIS | Joern, CodeQL, Glean, Kythe |
| Thuộc graph nào (§4) | Bộ khung của `G_repo` | Cạnh giữa các file của `G_repo` | `G_code` |
| Sản phẩm trong code | `File`, `Module`, `Class`, `Function`, `Method`, `CallSite`, `Import`, `Field`, `GlobalVariable`; cạnh `CONTAINS`, `HAS_METHOD`, `HAS_CALLSITE` | `CALLS`, `MAY_CALL`, `IMPORTS`, `INHERITS` | `Statement`; cạnh `CFG_NEXT`, `DATA_DEPENDS_ON`, `CONTROL_DEPENDS_ON` |
| Độ tin cậy | `exact`, 1.0 | `analyzer`, 0,85–0,98; `MAY_CALL` là `heuristic`, tối đa 0,5 | `heuristic`, 0,8–0,9 |
| Mục đích trong đề tài | Có **node để neo**: issue và test trỏ được vào graph (điều kiện "có anchor" ở §8.3) | Có **cạnh nối nhiều file**, đúng thứ bug nhiều file cần (điều kiện "edge recall đủ cao" ở §8.3) | Giúp impact và verification **chính xác hơn**: thu hẹp vùng ảnh hưởng theo dữ liệu thật |
| Không làm được | Không biết tên trỏ tới đâu (§5.3: không dùng cho "semantic resolution") | Không biết luồng dữ liệu bên trong hàm | Chậm, nặng; proposal §5.3 ghi "không nên là core duy nhất" |

**Hình ảnh dễ nhớ:** coi repo như một thành phố.
- Layer 1 là **danh bạ nhà và địa chỉ**: biết có nhà nào, ở đâu.
- Layer 2 là **bản đồ đường phố**: nhà nào có đường sang nhà nào.
- Layer 3 là **sơ đồ đường ống bên trong từng nhà**: nước chảy từ phòng nào sang phòng nào.

## 2.2 Ba layer bổ trợ nhau thế nào

```
Layer 1 (tree-sitter)            Layer 2 (SCIP/LSP/static)          Layer 3 (Joern)
─────────────────────            ─────────────────────────          ───────────────
CallSite "self.repo.check"  ──►  hỏi SCIP tại (path, line, col)  ──► Statement gắn vào Function
  có path, line, col              ► CALLS → UserRepository.check      của Layer 1 (owner_id)
Function, Class (node khung)      ► nếu không chắc: MAY_CALL         DATA_DEPENDS_ON trong hàm
                                                                     + CALLS của Layer 2 = luồng
                                                                       giữa các hàm
```

**Layer 1 nuôi Layer 2.** Layer 2 không tự tạo node. Nó hỏi SCIP **đúng tại vị trí** mà Layer 1 đã ghi lại:
`scip_resolver.resolve(call.path, call.line, call.column)` ở `builder.py:1215`. Câu trả lời được gắn thành cạnh
`CALLS` từ `CallSite` của Layer 1 tới `Function` của Layer 1. Proposal mô tả đúng chuỗi này ở §6.3 (parse) và §6.4
(nối giữa các file).

**Layer 2 làm Layer 1 có ích.** Không có Layer 2, mỗi file là một **hòn đảo**. File chỉ nối với nhau bằng `IMPORTS`
tra theo tên module. Không có `CALLS` thì không đi được từ hàm bị sửa tới nơi gọi nó, và `get_callers` cũng như
impact đều không làm được.

**Layer 3 tinh chỉnh kết quả của Layer 2.** Layer 2 nói "A gọi B, nên sửa B có thể ảnh hưởng A". Layer 3 kiểm tra
xem dòng bị sửa trong B có thực sự đưa giá trị ra ngoài không (return, raise, ghi field...). Nếu không, ta bỏ A khỏi
vùng impact. Đó chính là cờ `narrow_with_dataflow` (`impact.py:283`). Layer 3 cũng phải gắn vào node của Layer 1
(`statement_covering`) và dùng `CALLS` của Layer 2 để đi sang hàm khác.

**Tóm lại:** Layer 1 là **độ phủ** (có đủ node), Layer 2 là **độ kết nối** (có đủ cạnh giữa file), Layer 3 là
**độ chính xác** (cắt bớt cạnh thừa). Thiếu Layer 1 thì không có gì để nối. Thiếu Layer 2 thì không có bug nhiều file.
Thiếu Layer 3 thì kết quả thừa, nhưng vẫn dùng được.

Proposal cũng xếp đúng thứ tự ưu tiên này:
- **§5.4 "Core MVP stack"** chỉ bắt buộc *tree-sitter + SCIP hoặc LSP*, tức Layer 1 và 2.
- Riêng cho Python, proposal ghi *"PyCG/JARVIS + pytest + mypy/ruff"*. Joern/CodeQL được xếp cho *"C/C++/security"*.
- **§6.2** cho phép `G_code` là *"lightweight AST/call graph"*. **§15** ghi *"lightweight core + optional precision backends"*.

## 2.3 Hiện trạng và lý do chưa hoàn thiện

### Layer 1: gần như xong ✅

- tree-sitter luôn chạy. tree-sitter-graph được đặt mặc định từ 02/12, có incremental (đã commit).
- Kiểm bằng `ast` làm đáp án (`verify_layer1.py`): đạt 7/7 phép kiểm trên ShopFlow, CineHub, django. Fact của TSG khớp 100%.
- Còn thiếu:
  - **Chỉ hỗ trợ Python** (`tree_sitter_python`, chỉ lấy file `*.py`), trong khi proposal hướng tới đa ngôn ngữ (§5.4: TS/Java).
  - Hai giới hạn nhỏ: file có BOM bị lệch cột ở dòng 1; file không phải UTF-8 không ra node.

### Layer 2: lõi bắt buộc nhưng mới đạt khoảng một nửa 🟡. Đây là lý do chính

| Bằng chứng | Số đo | Nguồn |
|---|---|---|
| Tỉ lệ lời gọi thật có cạnh `CALLS` (recall), trên 150 lời gọi gán nhãn | **0,418** khi chỉ dùng resolver tĩnh → **0,527** khi có SCIP (precision 0,967) | `tv2_g1_scip_2026-11-18.md` |
| SCIP không chạy được trên mọi repo | ready 10/12 repo G1, 41/50 task R1 (pyright tràn heap ở sklearn, seaborn) | như trên, `tv2_r1_scip_2026-11-18.md` |
| Chi phí | xarray: 11 s → 107 s khi dựng đầy đủ. SCIP/LSP incremental đã có (commit `a527407b`) | ghi chú SCIP |
| Python động | 29/37 test F2P bị sót **không có đường tĩnh nào** (CLI, visitor, HTTP) | `tv2_i1_dataflow_2026-12-03.md` |
| Kết quả với bug nhiều file (SWE-bench-Live) | R@5 file: **0,342** (nhiều file) so với 0,679 (một file); chỉ **18,5%** task nhiều file có đủ mọi file gold trong 4000 token | `tv2_swelive_stage1_2026-12-07.md` |
| Graph so với tìm kiếm văn bản | Graph một mình không hơn BM25/embedding trên dev; ghép graph + text thì hơn | `tv2_proposal_vs_demo_review_2026-11-25.md` |

**Phát hiện mới nhất (08/12, 28 task dev nhiều file):** **97,6%** file gold bị sót nằm **cách file gold đầu tiên 1–2
bước**, chủ yếu qua họ cạnh `CALLS`/`MAY_CALL`. 76% trong số đó đã có trong danh sách ứng viên
(`tv2_multifile_diagnosis_2026-12-08.md`).

Nghĩa là: **cạnh đã có phần lớn, nhưng retrieval chưa biết đi theo chúng** để kéo file thứ hai, thứ ba lên. Đây là
lý do có spec mở rộng vòng hai (`docs/superpowers/specs/2026-12-08-multifile-expansion-design.md`, đang chờ duyệt).

### Layer 3: có code, tắt có chủ đích ❌ trong demo

- Joern làm build chậm khoảng 5,7 lần (9,1 s → 52,1 s), cần Docker, mất incremental. Cờ B chỉ đổi vùng impact ở 1/23 task.
- Bật cả TSG + JARVIS + Joern: build chậm **19 lần**, R1 không cải thiện.
- Hệ quả: impact đi theo **lời gọi và import**, không theo luồng dữ liệu. Đã ghi vào future work
  (`docs/status/tv2_dataflow_future_work_2026-12-08.md`).

## 2.4 Gợi ý cách trình bày trước hội đồng

1. Graph của nhóm theo kiến trúc 3 layer của proposal: **Layer 1** dựng node từ cú pháp, **Layer 2** nối các file
   bằng phân giải symbol, **Layer 3** thêm luồng dữ liệu trong hàm.
2. **Layer 1 đã hoàn thiện cho Python** và được kiểm bằng đáp án độc lập (ast) trên 3 repo. Chưa làm đa ngôn ngữ.
3. **Layer 2 là điểm nghẽn chính:** do Python động, kể cả với SCIP cũng chỉ khoảng 53% lời gọi thật có cạnh; SCIP
   không chạy được trên một số repo lớn. Vì vậy với bug nhiều file, hệ thống thường tìm được file đầu tiên nhưng hay
   sót các file còn lại.
4. Chẩn đoán cho thấy các file bị sót **đã nằm gần trên graph** (1–2 bước qua cạnh lời gọi). Việc cần làm tiếp là
   **cách duyệt và xếp hạng** (mở rộng vòng hai), không phải dựng thêm graph.
5. **Layer 3 tắt có chủ đích:** proposal xếp nó là tùy chọn (§5.4, §15); số đo cho thấy chi phí khoảng 5,7–19 lần mà
   không cải thiện kết quả. Dataflow được để làm future work, với hướng dùng công cụ nhẹ, chạy theo yêu cầu.

---

# Phần 3. Kỹ thuật của Layer 2: SCIP, LSP, resolver tĩnh

Layer 2 nhận các `CallSite` mà Layer 1 tạo ra, vốn chỉ là chuỗi text kèm vị trí, và tìm xem mỗi lời gọi trỏ tới
**node `Function`/`Class` nào của Layer 1**. Nó thử bốn tầng, từ chính xác nhất tới phỏng đoán:

**SCIP → LSP → resolver tĩnh → MAY_CALL**

Code: `src/vgar/graph/scip_resolver.py`, `lsp_resolver.py`, `builder.py`, `may_call.py`.

## 3.0 Đầu vào, đầu ra và chuỗi dự phòng

**Đầu vào từ Layer 1:** mỗi lời gọi được ghi thành một `_CallRecord` (`builder.py:977-989`):
- `callee_text`, ví dụ `"self.repo.check"`;
- `path`;
- **`line`, `column` = vị trí *cuối* của tên hàm bị gọi**: `function_node.end_point` (dòng 982-983).

Chi tiết "vị trí cuối" này là chìa khóa để nối với SCIP và LSP.

**Đầu ra:** một trong ba kết quả:
- cạnh `CALLS` tới node của Layer 1, kèm `confidence`, `binding_kind`, `provenance`;
- hoặc cạnh `MAY_CALL` tới vài ứng viên;
- hoặc không có cạnh, nhưng `CallSite` được ghi lý do (`resolution_reason`).

```
CallSite (Layer 1)
   │
   ├─► SCIP: resolved?  ── có ──► CALLS 0,98
   │      ambiguous / external / local ──► dừng, không đoán (ambiguous thì sinh MAY_CALL)
   │      no_occurrence / không chạy được
   ├─► LSP (chỉ khi SCIP không ready): resolved? ── có ──► CALLS 0,95
   ├─► Resolver tĩnh: scope → tên/import → annotation ──► CALLS 0,60–0,95
   └─► Không tìm được ──► MAY_CALL theo tên (≤ 0,5) hoặc bỏ trống
```

Thứ tự này nằm trong `_resolve_calls`, `builder.py:1205-1265`.

## 3.1 SCIP: chỉ mục toàn repo, có suy luận kiểu

**SCIP là gì.** SCIP là một **định dạng file chỉ mục** (protobuf) do Sourcegraph thiết kế. Với mỗi file, nó liệt kê
mọi lần xuất hiện của mọi tên (*occurrence*). Mỗi occurrence gồm:
- `range`: vị trí của tên trong file;
- `symbol`: một chuỗi định danh toàn cục. Với cùng một hàm, chỗ định nghĩa và mọi chỗ dùng đều mang cùng chuỗi này;
- `roles`: bit 1 bật nghĩa là đây là **chỗ định nghĩa**.

Công cụ tạo chỉ mục là `scip-python 0.6.6`, chạy trên nền **Pyright**, một type checker thật. Vì vậy SCIP **biết kiểu**:
nó suy ra được `self.repo` là `UserRepository`, nên biết `self.repo.check` là `UserRepository.check`.

**VGAR chạy SCIP thế nào** (`prepare_scip`, `scip_resolver.py:109`):
1. Ghi lại hash mọi file nguồn (`source_fingerprint`).
2. Chạy `scip-python index --cwd <repo> --output index.scip --environment env.json` (dòng 147), có timeout.
   - `environment` liệt kê các package đã cài, để SCIP nhận ra tên nào thuộc thư viện ngoài.
   - `local_profile(import_roots=("src","lib"))` giúp Pyright tìm được import trong các repo dùng bố cục `src/`.
3. Sau khi chạy xong, so lại hash. Nếu file nguồn đã đổi trong lúc chạy thì **bỏ kết quả** (dòng 175).

**Nối chỉ mục SCIP vào node Layer 1** (`ScipResolver.__init__`, dòng 230-308). Bước này dựng hai bảng:
- `definitions[symbol] → {id node Layer 1}`. Chỉ nhận khi range của occurrence định nghĩa **trùng đúng token tên** trong
  dòng `def`/`class` (regex ở dòng 273). Nhờ vậy một phép gán trùng tên trong thân hàm không bị nhận nhầm là định
  nghĩa (comment ở dòng 267-268 ghi rằng trường hợp đó từng sinh ra cạnh đệ quy giả).
- `references[(path, dòng, cột_cuối)] → [symbol]`, với mọi occurrence không phải định nghĩa.

**Đổi đơn vị cột.** scip-python 0.6.6 tính cột theo **UTF-16** (kiểu JavaScript), còn Layer 1 tính theo **byte UTF-8**.
Hàm `_byte_column` (dòng 219) đổi cột UTF-16 sang byte UTF-8. Thiếu bước này, mọi dòng có ký tự tiếng Việt hoặc emoji
sẽ bị lệch vị trí.

**Tra cứu** (`resolve`, dòng 310-320). Hàm tra `references[(path, line, column)]`, dùng đúng **vị trí cuối của tên bị
gọi** mà Layer 1 đã lưu:

```
self.repo.check(u, p)
          └───┘ occurrence "check" của SCIP kết thúc ở cột 25
└─────────────┘ function_node của tree-sitter cũng kết thúc ở cột 25  → khớp
```

Kết quả có 6 trạng thái:

| Trạng thái | Nghĩa | VGAR làm gì |
|---|---|---|
| `resolved` | Đúng 1 định nghĩa trong repo | `CALLS`, confidence 0,98 |
| `ambiguous` | Nhiều định nghĩa (ví dụ kiểu union) | **Không** tạo `CALLS`; tạo `MAY_CALL` tới các ứng viên |
| `external_or_non_callable` | Thư viện ngoài, hoặc không phải hàm | Dừng, **không đoán** (comment ở `builder.py:1226`) |
| `local_non_callable` | Biến cục bộ | Dừng |
| `no_occurrence` | SCIP không có thông tin tại vị trí này | Chuyển sang LSP hoặc resolver tĩnh |
| `source_encoding_not_utf8` | File không phải UTF-8 | Chuyển tiếp xuống tầng sau |

**Ưu điểm:** chính xác nhất. Đo trên 150 lời gọi gán nhãn (G1): recall `CALLS` tăng từ 0,418 lên 0,527, precision 0,967.

**Nhược điểm:**
- Phải lập chỉ mục **cả repo** mỗi lần (xarray: 11 s → 107 s).
- Pyright có thể tràn bộ nhớ (sklearn, seaborn).
- Không nhìn thấu code động.

## 3.2 LSP: hỏi từng câu, dùng làm dự phòng

**LSP là gì.** Language Server Protocol là giao thức **JSON-RPC qua stdin/stdout** giữa editor và một *language server*.
Đây chính là cơ chế đứng sau nút "Go to Definition" trong VS Code. VGAR dùng `pyright 1.1.414`, **cùng engine với
SCIP**. Khác biệt nằm ở cách dùng:
- SCIP: chạy **một lần cho cả repo**, ra một file chỉ mục.
- LSP: **hỏi từng vị trí một**, mỗi câu hỏi nhận về một câu trả lời.

**Trình tự hội thoại** (`resolve_lsp_calls`, `lsp_resolver.py:278`):

```
VGAR → server: initialize                 (khai báo thư mục gốc, cấu hình)
VGAR → server: initialized
lặp với mỗi lời gọi:
  VGAR → server: textDocument/didOpen     (gửi nội dung file, mỗi file một lần)
  VGAR → server: textDocument/definition  {uri, position: {line, character}}
  server → VGAR: Location(s) {uri, range} của định nghĩa
```

**Đổi vị trí** (dòng 360-362). Layer 1 lưu vị trí **ngay sau** ký tự cuối của tên, tính bằng byte UTF-8. LSP cần một vị
trí **nằm bên trong** tên, tính bằng UTF-16. Vì vậy code lùi lại một ký tự (`prefix[:-1]`) rồi đổi đơn vị.

**Kiểm câu trả lời** (`DefinitionMapper.map`, dòng 235-276). Một Location chỉ được nhận khi thỏa cả ba:
- là `file://` nằm trong repo;
- file đó thuộc snapshot (hash khớp);
- range **trùng token tên** của một `def`/`class` mà Layer 1 đã có.

Không thỏa điều nào thì kết quả là `external_or_non_callable`. Một đích thì `resolved` (0,95); nhiều đích thì `ambiguous`.

**Giới hạn để không làm chậm agent:**
- tối đa 200 câu hỏi (`max_requests`);
- 5 s mỗi câu, 30 s cho cả lượt.

Nếu hết giờ giữa chừng, VGAR **bỏ toàn bộ** câu trả lời đã nhận (dòng 383-386). Lý do theo comment: nếu giữ lại thì kết
quả sẽ phụ thuộc tốc độ máy, khiến graph không tái lập được.

**Khi nào LSP chạy:**
- Chỉ khi SCIP **không ready** (`fallback_only`, `builder.py:247-250`).
- Chỉ cho các lời gọi "đủ điều kiện" (`_lsp_eligible_calls`, dòng 1082-1104): SCIP chưa trả lời dứt khoát, và resolver
  tĩnh không tìm được đích hoặc chỉ tìm được đích yếu (khớp tên duy nhất).

Trên ShopFlow, LSP chạy một mình cho đúng 136 `CALLS` như SCIP. Chạy cùng SCIP thì không thêm cạnh nào mà tốn thêm
1,9 s. Vì vậy hai công cụ là **thay thế** cho nhau, không bổ sung cho nhau.

## 3.3 Resolver tĩnh: không cần công cụ ngoài

Resolver tĩnh dùng **chính dữ liệu Layer 1 đã trích xuất**, cộng thêm `symtable` của Python:
- `module.definitions`: tên định nghĩa ở cấp module;
- `imported_symbols` / `imported_modules`: lấy từ các node `Import`;
- `symbols_by_qualified_name`: tra theo tên đầy đủ, ví dụ `shop.repo.UserRepository.check`;
- `unique_symbols_by_name`: các tên cấp module chỉ xuất hiện **đúng một lần** trong cả repo;
- `scope_tables`: bảng scope từ `symtable`;
- `typed_parameters`: annotation của tham số.

Ba bước, theo thứ tự ở `builder.py:1244-1255`:

**a. Kiểm scope** (`_resolve_lexical_binding`, dòng 1468). Hàm đi từ scope của hàm gọi ra ngoài. Nếu tên là **biến cục
bộ hoặc tham số**, VGAR ghi nhận "tên này đã bị che" và **không đoán** theo tên toàn cục:

```python
def check(): ...
def run(check):     # tham số che hàm check toàn cục
    check()         # KHÔNG được nối tới hàm check() ở trên
```

**b. Tra tên và import** (`_resolve_symbol`, dòng 1525-1576), lần lượt:
1. `cls` / `self.x` / `cls.x` → tìm method `x` **trong class chứa lời gọi**. Chỉ trong class đó, không đi lên lớp cha.
2. Tên định nghĩa trong cùng module.
3. `from m import X` → tìm `m.X`. Nếu `m` là thư viện ngoài thì dừng hẳn, không đoán sang một tên trùng trong repo
   (comment "B10").
4. `m.f()` với `import m`, hoặc `Cls.method()`.
5. Cuối cùng: tên duy nhất trong cả repo. Đây là heuristic, confidence 0,60.

**c. Annotation của tham số** (`_resolve_typed_receiver`, dòng 1499):

```python
def login(repo: UserRepository):
    repo.check()    # → UserRepository.check, confidence 0,85
```

Chỉ áp dụng khi tham số **không bị gán lại** trong hàm.

**Bảng confidence** (dòng 1285-1316): SCIP 0,98 · LSP 0,95 · constructor 0,95 · import chính xác 0,95 · cùng scope 0,95 ·
gọi qua dấu chấm 0,90 · annotation 0,85 · `self.` 0,80 · tên duy nhất 0,60.

**Điểm yếu:** resolver tĩnh **không biết kiểu của thuộc tính**. Nó không giải được `self.repo.check()` (không biết
`self.repo` là gì), và `self.method()` không đi theo cây kế thừa. Đây là lý do recall chỉ đạt 0,418 khi không có SCIP.

## 3.4 MAY_CALL: phỏng đoán có ghi nhãn

Khi không tầng nào tìm được đích duy nhất (`_add_may_call`, `builder.py:1157`; `may_call.py`):
- **Ứng viên theo tên:** mọi `Function`/`Method` có **cùng tên cuối** (`check`). Nếu ứng viên là một class thì lấy
  `__init__`/`__new__` của nó. Chỉ xét lời gọi có dấu chấm; bỏ receiver là builtin hoặc là module ngoài; bỏ hẳn nếu
  có **hơn 5 ứng viên**.
- **Ứng viên từ SCIP/LSP `ambiguous`:** các đích mà công cụ đã trả về.

Công thức confidence:

```
confidence = min(0,50; 0,6 × tool_precision + 0,2 × type_match + 0,2 × import_coherent)
  tool_precision: 0,5 nếu đoán theo tên, 0,7 nếu từ SCIP/LSP
  type_match:     luôn 0 (khớp kiểu thì đã thành CALLS rồi)
  import_coherent: 1 nếu ứng viên cùng module hoặc thuộc module đã import
```

- Đoán theo tên, không liên quan import: 0,6 × 0,5 = **0,30**.
- SCIP ambiguous, không liên quan import: 0,6 × 0,7 = **0,42**, đúng con số ví dụ trong proposal §6.4.
- Có liên quan import: cộng 0,2, nhưng bị chặn ở **0,50**.

`MAY_CALL` được giữ **tách riêng** khỏi `CALLS` để agent biết đó là phỏng đoán. Từ 03/12, impact có đi theo `MAY_CALL`,
và đó là một trong các thay đổi đưa recall F2P từ 2,3% lên 43,2%.

## 3.5 Ví dụ chạy qua cả chuỗi

Đây đúng là ví dụ ở proposal §6.4:

```python
# shop/repo.py
class UserRepository:
    def check(self, u, p): ...

# shop/service.py
from shop.repo import UserRepository
class UserService:
    def __init__(self):
        self.repo = UserRepository()        # CallSite ①
    def login(self, u, p):
        return self.repo.check(u, p)        # CallSite ②
```

| | Có SCIP | Không SCIP, có LSP | Chỉ resolver tĩnh |
|---|---|---|---|
| ① `UserRepository()` | `CALLS` → class `UserRepository`, 0,98 | Resolver tĩnh đã giải chắc chắn nên LSP không cần hỏi | `from shop.repo import UserRepository` → class → `constructor`, 0,95 |
| ② `self.repo.check` | Pyright suy ra `self.repo: UserRepository` → `CALLS` → `UserRepository.check`, 0,98 | Hỏi `definition` tại `check` → trỏ đúng tên `def check` → `CALLS`, 0,95 | `self.` → tìm `UserService.repo.check` → không có. Có 2 dấu chấm nên không dùng annotation → **`MAY_CALL`** tới mọi method tên `check` (nếu ≤ 5). Ứng viên nằm trong module đã import nên confidence 0,50 |

Đây chính là chỗ chênh recall giữa 0,418 và 0,527: các lời gọi như ② chỉ thành `CALLS` khi có công cụ biết kiểu.

## 3.6 Layer 2 giúp gì cho Layer 1, và ngược lại

**Layer 2 giúp Layer 1:**
1. **Biến text thành quan hệ.** `CallSite` đi từ `resolution_status: "unresolved"` sang `resolved`, kèm `resolver`,
   `candidate_count`, `fallback_reason`. Thông tin này được ghi ngay trên node của Layer 1.
2. **Nối các file lại với nhau.** Không có `CALLS` thì mỗi file là một hòn đảo, chỉ nối nhau bằng `IMPORTS`. Từ `CALLS`
   mới có:
   - `get_callers` / `get_callees` / `explain_dependency_path`;
   - impact đi ngược từ hàm bị sửa tới nơi gọi;
   - cạnh **`TESTS`**, suy ra từ `CALLS` của hàm test (`builder.py:1360-1376`);
   - mở rộng retrieval: chẩn đoán ngày 08/12 cho thấy 83% đường đi 1 bước tới file gold bị sót đi qua họ cạnh
     `CALLS`/`MAY_CALL`.
3. **Cho biết độ tin cậy.** Mỗi cạnh có `confidence` và `provenance.source_tool`, đúng yêu cầu ở §6.4. Các tầng sau
   (impact `min_confidence` 0,6, ranking) dựa vào đó để chọn cạnh.

**Layer 1 giúp Layer 2:**
1. **Cung cấp vị trí để hỏi.** SCIP và LSP được tra **tại đúng vị trí** của `CallSite` do Layer 1 ghi.
2. **Cung cấp node đích.** SCIP và LSP **không bao giờ tạo node mới**. Câu trả lời chỉ được nhận khi trùng **token tên**
   của một `def`/`class` mà Layer 1 đã có. Docstring của `lsp_resolver.py` ghi rõ: *"Only declaration name tokens become
   graph targets."* Nhờ vậy graph luôn nhất quán: đích không khớp được node nào thì bị đánh dấu là ngoài repo, không bị
   bịa ra.
3. **Là đầu vào của resolver tĩnh.** Bảng import, định nghĩa, scope, annotation đều được trích từ cây cú pháp.

**Năm nguyên tắc thiết kế của Layer 2, nên nêu khi bảo vệ:**
1. **Không chạy code** của repo; chỉ phân tích tĩnh.
2. **Tôn trọng câu "không biết"** của công cụ: SCIP nói external hoặc ambiguous thì không đoán thành `CALLS`.
3. **Tái lập được:** LSP quá giờ thì bỏ hết kết quả; mọi danh sách đều được sắp xếp.
4. **Kiểm snapshot:** so hash file nguồn trước và sau khi chạy SCIP/LSP; file đổi giữa chừng thì bỏ kết quả.
5. **Phân tầng độ tin cậy:** `exact` (Layer 1) > `analyzer` (SCIP/LSP/tĩnh) > `heuristic` (`MAY_CALL`).

---

# Phần 4. Layer 4, 5, 6: hiện đang giúp gì trong demo

Ba layer này đóng vai trò rất khác nhau trong demo:
- **Layer 6 (SQLite + MCP server)** là xương sống, luôn chạy. Mọi thứ agent nhận được đều đi qua nó.
- **Layer 5 (bằng chứng xác minh)** chạy một phần: test trước/sau patch và Ruff/mypy giúp agent biết patch có đúng
  không. Daikon thì tắt.
- **Layer 4 (GraphDiff)** chỉ chạy offline cho thí nghiệm, **không ảnh hưởng gì tới demo**.

Nguồn: proposal §5.2, §7, §12, code trong `src/vgar/`, và các báo cáo đo trong `docs/status/`.

## 4.0 Tóm tắt

| Layer | Proposal (§5.2) | Trong demo MCP | Giúp agent ở đâu | Số đo |
|---|---|---|---|---|
| **4 · Diff và làm sạch lịch sử** | GumTree, RefactoringMiner, UTango | ❌ Chỉ offline | Không có tool nào dùng | R1 có lịch sử: không cải thiện; gold đã sạch 70/70 |
| **5 · Invariant và bằng chứng chạy thật** | Daikon, test runner, type checker, linter | 🟡 pytest + Ruff + mypy bật; Daikon tắt | `run_relevant_tests`, `verify_patch_graph_constraints`, `rank_patch_candidates` | Phiên OpenCode thật trên CineHub: lint/typecheck PASS (11,4 s); 4 test được sửa, 0 hồi quy |
| **6 · Lưu trữ và phục vụ graph** | SQLite / Kùzu / Neo4j, MCP server | ✅ SQLite + 3 server stdio | Mọi tool, resource, prompt | Validate graph tuyến tính theo kích thước (độ dốc log-log 1,086) |

## 4.1 Layer 4: GraphDiff (lọc nhiễu lịch sử commit)

**Mục đích theo proposal (§7).** Lịch sử commit lẫn nhiều thứ không phải sửa lỗi thật: đổi tên, di chuyển code, sửa
docstring, gộp nhiều thay đổi vào một commit (*tangled*). GraphDiff lọc bớt các nhiễu này để có tín hiệu sạch, ví dụ
"file nào hay bị sửa vì lỗi", dùng cho retrieval hoặc làm dữ liệu.

**Code làm gì** (`graph/ast_diff.py`, `refactorings.py`, `graphdiff.py`):
1. Đi qua một cửa sổ commit (first-parent) kết thúc tại revision của graph.
2. So AST trước và sau từng commit để ra các edit: hàm nào thêm, xóa, sửa thân, sửa docstring.
3. Chạy RefactoringMiner (Java) để nhận ra edit nào thật ra là refactoring. Đồng thời tự dò refactoring bằng `ast` để
   làm phiếu thứ hai.
4. Chấm `conf_edit` bằng trung bình có trọng số (0,3 / 0,2 / 0 / 0,25 / 0,25) trên các thành phần có giá trị
   (`graphdiff.py:412-475`). Edit được tính là đáng tin khi `validated` và `conf_edit ≥ 0,5`. Giá trị từng thành phần:
   - `algorithm_agreement` = 1 nếu RefactoringMiner và ast cùng kết luận, ngược lại 0;
   - `semantic_coherence` = 0,5 hoặc 1;
   - `test_relevance` = 1 / 0,5 / 0;
   - `trace_relevance` = 1 / 0,5 / 0.
5. Bước tách commit gộp (UTango, `tangle_risk`) **chưa làm**, nên trọng số của nó bằng 0.

**Nối vào demo ở đâu.** **Không nối vào đâu.** Không MCP tool nào gọi `run_graphdiff`. Retrieval có tham số
`change_counts` (`retrieval.py:166-196`) để cộng điểm theo lịch sử sửa đổi, nhưng server không truyền giá trị này,
nên chỉ có thí nghiệm R1 dùng.

**Vì sao để offline:**

| Thí nghiệm | Kết quả | Nguồn |
|---|---|---|
| Độ chính xác dò refactoring trên 68 commit gán nhãn | ast + RefactoringMiner F1 0,94; ast một mình 0,86; GumTree 0,81 và chậm khoảng 100 lần | `graphdiff_ast_vs_proposal_tools_2026-11-14.md` |
| R1 có tín hiệu lịch sử (50 task) | Không cải thiện đo được; mọi khoảng tin cậy chứa 0 | `tv2_r1_history_graphdiff_2026-12-03.md` |
| Nguyên nhân | Hàm gold chỉ bị sửa trong cửa sổ 50 commit ở 13/50 task, nên tín hiệu quá thưa | cùng báo cáo, phần 04/12 |
| Làm sạch patch gold | 70/70 hàm gold đều là thay đổi hành vi, không bỏ file nào: gold của SWE-bench vốn đã sạch | `tv2_m2_gold_cleaning_2026-12-04.md` |

**Ý nghĩa khi bảo vệ:** Layer 4 đã được xây và đo đầy đủ. Kết luận có số liệu là **trên SWE-bench nó không giúp
retrieval**, vì lịch sử quá thưa và gold đã sạch, nên được để ngoài demo. Giá trị còn lại của nó là làm sạch **lịch sử
commit thô** khi cần tạo dữ liệu.

## 4.2 Layer 5: bằng chứng xác minh patch

**Mục đích theo proposal (§5.2, §12).** Sau khi agent sửa code, cần **bằng chứng** patch đúng hay sai. Proposal §8.5
nhấn mạnh đây là *"evidence, không phải proof tuyệt đối"*.

**Bốn thành phần trong code:**

**1. Test runner (pytest): bật ✅.** Tool `run_relevant_tests` ở `execution_server.py:97`:
- chọn test từ graph: cạnh `TESTS`, nơi gọi theo `CALLS`/`MAY_CALL`, và test đặt tên theo module (`test_selection.py`);
- chạy test **trước và sau** khi áp patch, trên **bản sao tạm**, không bao giờ sửa repo thật;
- trả về `previously_failing_fixed` (test trước đỏ, sau xanh) và `regressions` (test trước xanh, sau đỏ);
- trả `NOT_RUN` khi không có test liên quan, thay vì báo PASS giả.

Tool `run_pytest(selector)` chạy một test cụ thể.

**2. Linter (Ruff): bật ✅** (commit `b84b1035`). Nằm trong `verify_patch_graph_constraints`, `graph_server.py:621`:
- chỉ tính **lỗi mới do patch gây ra**, với bộ luật hẹp `E9, F63, F7, F82` (lỗi cú pháp, tên chưa định nghĩa...);
- có lỗi Ruff mới thì verdict là **FAIL**.

**3. Type checker (mypy): bật, nhưng chỉ làm bằng chứng ✅.** mypy chạy trên các file bị sửa và các file import chúng.
Kết quả được báo cáo nhưng **không đổi verdict**, vì mypy trên code Python không có annotation thường báo sai.

**4. Daikon (invariant động): có code, tắt ❌** (`repair/invariants.py`, `daikon.py`). Daikon học các bất biến (ví dụ
"x luôn > 0") từ lúc chạy test trước patch, rồi kiểm lại sau patch. Server **không truyền `InvariantSettings`**, nên
phần này không chạy. Khi bật trong Docker, kết quả là `NOT_RUN / TRACE_OUTPUT_UNAVAILABLE` vì chưa lấy được trace ra
khỏi container.

**Cùng trong `verify_patch_graph_constraints` còn có các kiểm tra dựa trên graph** (proposal §12.1–12.3): schema, vòng
import mới, API public bị đổi, Port bị mất. Phần này là Layer 6 dùng graph, kết hợp với bằng chứng của Layer 5.

**Gộp lại để xếp hạng patch** (`rank_patch_candidates`, `ranking_provider.py`). Mỗi patch có các trường `tests_passed`,
`previously_failing_tests_fixed`, `lint_passed`, `static_typecheck_passed`, `semantic_invariant_preserved`,
`impact_radius_acceptable`. Điểm là một **khoảng [L, U]**: kiểm tra chưa chạy không được gán điểm bịa. Patch chỉ đủ
điều kiện khi verify và test đều PASS.

**Giúp agent thế nào:** agent có một **vòng phản hồi khách quan**. Thay vì tự cho là đã sửa xong, nó gọi
`run_relevant_tests` và `verify_patch_graph_constraints`, rồi đọc PASS/FAIL/NOT_RUN kèm lý do. Ví dụ: phiên OpenCode
thật trên CineHub ngày 04/12 cho lint/typecheck PASS trong 11,4 s, 4 test được sửa và 0 hồi quy.

## 4.3 Layer 6: lưu trữ và phục vụ graph

**Mục đích theo proposal (§5.2, §10).** Lưu graph bền vững và cho **coding agent truy cập qua MCP**, giao thức chuẩn
mà Claude Code, Cursor, OpenCode… đều dùng được.

**Lưu trữ: SQLite** (`sqlite_store.py`, `sqlite_service.py`):
- Bảng `graph_metadata`, `nodes`, `edges`, `sources`, có index theo `type`, `path`, `qualified_name`, `name` để tra nhanh.
- Mỗi graph có một `graph_version` (hash). Tool nào cũng đòi `graph_version`, nên agent không thể vô tình dùng graph cũ
  (`StaleGraphVersionError`).
- Lưu cả **nội dung nguồn** (`sources`), để verify và test chạy trên đúng bản code mà graph được dựng từ đó.
- Proposal có nhắc Kùzu/Neo4j "at scale". Nhóm dùng SQLite: đủ cho MVP, không cần chạy thêm dịch vụ.

**Phục vụ: 3 MCP server qua stdio** (`src/vgar/mcp/servers/`):

| Server | Tool / resource | Dùng để |
|---|---|---|
| `vgar-graph` | `build_or_update_graph`, `search_symbols`, `find_task_anchors`, `get_related_context`, `get_callers`, `get_callees`, `explain_dependency_path`, `get_related_tests`, `analyze_patch_impact`, `verify_patch_graph_constraints`, `rank_patch_candidates`; 9 resource `vgar://…`; prompt `repair_with_graph_context` | Hỏi graph, lấy context trong ngân sách token, đánh giá patch |
| `vgar-execution` | `run_relevant_tests`, `run_pytest`, `health` | Chạy test trên bản sao |
| `vgar-repository` | `read_file`, `health` | Đọc file an toàn (có kiểm đường dẫn) |

**Các tính chất vận hành** mà proposal yêu cầu (§10.5, §11, §15):
- **Cập nhật incremental**: `build_or_update_graph` chỉ parse lại file đổi. SCIP, LSP và JARVIS cũng đã incremental;
  chỉ Joern còn bắt dựng lại toàn bộ (commit `02b088cc`, `a527407b`).
- **Bảo mật**: text trong repo được coi là không tin cậy (`untrusted=True`); verify và test chạy trên bản sao; repo
  thật không bị sửa.
- **Audit log**: ghi mọi lời gọi tool (`vgar://audit/log`).
- **Không in ra stdout** (stdio là kênh của MCP), mỗi module một logger, đúng quy tắc build MCP server.

**Giúp agent thế nào:** đây là **lớp duy nhất agent chạm vào**. Layer 1–5 chỉ có ích khi được phục vụ qua đây, với
output gọn (đã giảm từ 1.485 KB xuống 595 KB ở đợt 5) và có kiểm phiên bản.

## 4.4 Cách trình bày trước hội đồng

1. **Layer 6** đã hoàn thiện: graph lưu trong SQLite có kiểm phiên bản, phục vụ qua 3 MCP server chuẩn, cập nhật
   incremental, có audit và cô lập khi chạy patch.
2. **Layer 5** hoạt động ở mức **test + lint + type check**: agent nhận bằng chứng PASS/FAIL/NOT_RUN và test hồi quy
   trước/sau patch. Invariant động (Daikon) đã có code nhưng chưa chạy được trong Docker, nên báo NOT_RUN thay vì bịa
   kết quả.
3. **Layer 4** đã xây và đo: dò refactoring đạt F1 0,94. Nhưng trên SWE-bench, tín hiệu lịch sử quá thưa (13/50 task)
   và gold đã sạch, nên không cải thiện retrieval. Vì vậy nó chạy offline, không đưa vào demo.

---

## Lưu ý kiểm chứng trước khi dùng số liệu

- Số G1 có SCIP (0,527) lấy từ lượt chạy `report_scip3`. Ghi chú ngày 18/11 nói lượt đó dùng `import_roots` khác cấu
  hình R1, nên cần kiểm lại với `report_scip4` nếu đã chạy.
- TSG mặc định, SCIP/LSP incremental, JARVIS incremental và Ruff/mypy trong verify đều đã commit (ví dụ `a527407b`,
  `02b088cc`, `b84b1035`; kiểm bằng `git log` ngày 08/12/2026).
- Phần 4 dựa trên đọc code: server không truyền `InvariantSettings` (Daikon tắt) và không đặt `change_counts`
  (GraphDiff không ảnh hưởng retrieval). Không chạy tool MCP nào để kiểm.
- Ví dụ `UserService` ở Phần 3 được suy từ code, chưa chạy qua builder thật. Các con số confidence lấy trực tiếp từ code.
