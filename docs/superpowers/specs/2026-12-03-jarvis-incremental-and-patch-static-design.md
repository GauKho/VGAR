# JARVIS chạy incremental và Ruff/mypy trong kiểm patch (03/12/2026)

Trạng thái: đã duyệt 03/12/2026 (người dùng: "bắt đầu viết plan từ specs"). Người dùng đã chọn: JARVIS theo cách của SCIP; phần kiểm tĩnh theo cách B
(Ruff + mypy).

## 1. Vì sao

Demo MCP hiện bỏ ngoài hai thứ đã có code:
- **JARVIS** (Layer 2, xác nhận lời gọi; G1: recall `CALLS` 0,418 → 0,527, precision vẫn 1,0). Bật bằng `VGAR_JARVIS=1`,
  nhưng khi đó mỗi `build_or_update_graph` đều build lại toàn bộ (`LayerConfigs.needs_full_build`,
  `layer_config.py:49-55`), nên mất cập nhật incremental mà SCIP, LSP và TSG đã có.
- **Ruff/mypy** (W10, A2) chỉ chạy trong container SWE-bench, qua nhánh provider mà demo không dùng. Hai trường bằng
  chứng của proposal §8.5, `lint_passed` và `static_typecheck_passed`, luôn `NOT_RUN` (`patch_evidence.py:337`).

Đề tài nhắm tới bug nhiều file. Lời gọi xuyên file do JARVIS xác nhận giúp impact và chọn test. mypy bắt lỗi xuyên file
mà Ruff không bắt được: đổi tên `f` ở `a.py` làm hỏng `from a import f` ở `b.py`.

## 2. Mục tiêu

- **G1.** Khi bật JARVIS (có hoặc không có SCIP, LSP, TSG), `build_or_update_graph` sau khi sửa code dùng đường
  incremental. JARVIS chạy trên cả repo như trong build full.
- **G2.** Khi không có file Python nào (ngoài test) thay đổi kể từ lần chạy JARVIS gần nhất, lần cập nhật dùng lại kết
  quả JARVIS và không chạy Docker.
- **G3.** Mỗi document incremental bằng đúng document của `PythonGraphBuilder(jarvis=..., scip=..., lsp=..., tsg=...)`
  build full trên cùng mã nguồn: cùng node, cạnh và `graph_version`.
- **G4.** Tool `verify_patch_graph_constraints` có thêm hai check `lint` (Ruff) và `typecheck` (mypy). Mỗi check chỉ tính
  **lỗi mới do patch tạo ra**, so với cùng file trước patch.
- **G5.** `evidence_fields` điền `lint_passed` và `static_typecheck_passed` từ hai check đó.

## 3. Không làm

- Chạy JARVIS chỉ trên file đã sửa. Lý do: JARVIS suy luận lời gọi xuyên file trên toàn chương trình, nên kết quả sẽ khác
  build full (trái G3).
- Chạy JARVIS ngầm sau khi tool đã trả kết quả.
- Joern vẫn build full.
- Không thêm trọng số `lint` hay `typecheck` vào `configs/mcp_server/ranking_weights.json` (file ghi "chờ nhóm quyết").
- Không chạy Ruff/mypy trong `run_relevant_tests`, và không sửa nhánh provider (`diff_tests_provider`, `static_checks`).
- Không cài dependency của repo đích cho mypy.

## 4. Không được xảy ra

- Dùng lại kết quả JARVIS cũ sau khi mã nguồn nó đọc đã đổi.
- Lỗi JARVIS khi cập nhật làm hỏng build. Lần cập nhật phải xử lý giống build full: lời gọi do SCIP hoặc resolver tĩnh
  quyết định.
- Ruff hay mypy đọc cấu hình hoặc plugin của repo đích (code của agent không được điều khiển công cụ).
- Thiếu Ruff/mypy, hoặc công cụ quá thời gian, làm `verify_patch` thành `ERROR`.
- Lỗi có sẵn trước patch bị tính là lỗi của patch.

## 5. Phần 1: JARVIS incremental

### 5.1 Hiện trạng
- `PythonGraphBuilder.build` chạy `_run_jarvis` trước khi trích xuất (`builder.py:200`), rồi gọi `_apply_jarvis` sau
  `_resolve_calls` (`builder.py:273-274`). `graph_version` đã gồm image và commit JARVIS (`builder.py:359`).
- `IncrementalGraphBuilder` cache từng file **lúc trích xuất** (`_extract_and_record`, `incremental.py:228`). Bước gộp
  JARVIS là bước liên kết chạy sau, nên mỗi lần cập nhật áp lại JARVIS trên node đã chép, không nhân đôi cạnh.
- SCIP đã làm đúng kiểu này: `_CachingGraphBuilder._prepare_scip` (`incremental.py:160`) dùng lại index theo key và
  nhớ lần lỗi theo key.

### 5.2 Thiết kế
- `LayerConfigs.needs_full_build` chỉ còn đúng khi bật Joern.
- `LiveGraphBuilder._compute` (`live_build.py:181`) truyền `jarvis=self.layers.jarvis` cho `IncrementalGraphBuilder`.
- `IncrementalGraphBuilder.__init__` nhận thêm `jarvis: JarvisConfig | None = None`, giữ `(key, JarvisResult)` của lần
  chạy `ready` gần nhất và `(key, JarvisResult)` của lần lỗi gần nhất được nhớ. `build()` xoá cả hai.
- `_CachingGraphBuilder._run_jarvis` ghi đè hàm của builder:
  - key = (danh sách đã sắp `(đường dẫn, sha256)` của đúng các file đưa cho JARVIS (file Python không phải test),
    `source_roots`, `image`, `jarvis_runner.JARVIS_COMMIT`);
  - key bằng key của lần `ready` → dùng lại kết quả (bản sao), mode `reused`, không gọi Docker;
  - key bằng key của lần lỗi đã nhớ → trả lại kết quả lỗi đó, mode `failed_reused`;
  - còn lại → gọi `super()._run_jarvis`, mode `full` (`ready`) hoặc `failed`. Chỉ nhớ `failed` và `timeout`. Không nhớ
    `unavailable` (Docker tắt, thiếu image), vì môi trường có thể đổi giữa hai lần gọi.
  - `jarvis_report` vẫn được dựng như trong build full, để document giống hệt.
- `UpdateSummary` thêm `jarvis_mode` (`off | reused | full | failed | failed_reused`) và `jarvis_seconds`, cùng kiểu với
  `scip_mode`.

### 5.3 Kiểm thử
- Test đơn vị với `jarvis_runner.run_jarvis` giả (trả cùng một call graph cho cùng đầu vào):
  - cập nhật không đổi file → không gọi runner, `jarvis_mode == "reused"`;
  - sửa một file không phải test → runner được gọi một lần, `full`;
  - chỉ sửa file test → `reused`;
  - runner trả `timeout` → lần sau cùng key không gọi lại (`failed_reused`); `unavailable` thì có gọi lại;
  - sau mỗi bước, document incremental bằng document build full với cùng runner giả;
  - `needs_full_build` là False khi chỉ bật JARVIS, True khi bật Joern.
- Bộ kiểm thật (người dùng chạy, cần Docker và image `vgar/jarvis-analyzer:v1.0`): thêm cánh `--jarvis` vào
  `spikes/scip_incremental/edit_sequence_scip.py` trên ShopFlow và CineHub, so từng bước với build full. Ghi
  `jarvis_seconds` mỗi bước. Nếu JARVIS không cho cùng kết quả qua hai lần chạy trên cùng mã nguồn thì G3 không đạt;
  khi đó dừng và báo lại.

## 6. Phần 2: Ruff và mypy trong `verify_patch`

### 6.1 Hiện trạng
- `verify_patch` (`patch_evidence.py:135`) chép snapshot vào thư mục tạm `copy`, đọc `before`, ghi các file đã sửa vào
  `copy`, build graph cho bản sau patch, rồi chạy `check_api`, `check_structure`, `check_source_import_cycles`.
- `repair/static_diagnostics.py` có sẵn `parse_tool_report` (Ruff JSON, mypy JSON-lines), `build_line_map` và
  `compare_diagnostics` (lỗi mới, lỗi đã hết, lỗi còn lại). Phần này không phụ thuộc container.
- `.venv` có `ruff` và `mypy` (dev dependency, `pyproject.toml:32`). Cấu hình mypy ghim ở `configs/m2/static/mypy.ini`.

### 6.2 Thiết kế
- Module mới `src/vgar/repair/patch_static.py`: chạy Ruff và mypy trên một thư mục, trả `DiagnosticReport`, và so trước
  với sau. `patch_evidence.verify_patch` gọi nó **hai lần**: trước khi ghi file đã sửa vào `copy`, và sau khi ghi.
- Công cụ chạy bằng `sys.executable -m ruff` và `sys.executable -m mypy`, cwd là `copy`, có giới hạn thời gian, không
  dùng shell. Phiên bản lấy từ `--version`.
- **Ruff:** cấu hình mới ghim ở `configs/mcp_server/static/ruff.toml`, `select = ["E9", "F63", "F7", "F82"]` (lỗi cú
  pháp, so sánh sai, `return`/`break` sai chỗ, tên không tồn tại). Lệnh: `ruff check --config <file> --no-cache --no-fix
  --output-format json <scope>`. Phạm vi: các file `.py` bị sửa (Ruff kiểm từng file riêng). Giới hạn 30 s mỗi lần chạy.
- **mypy:** dùng `configs/m2/static/mypy.ini` (`follow_imports = silent`, `check_untyped_defs = True`). Lệnh: `mypy
  --config-file <file> --no-incremental --cache-dir <thư mục tạm> --output json --no-error-summary <scope>`. Phạm vi: các
  file `.py` bị sửa, cộng các file import chúng: `path` của các node `Import` có cạnh `IMPORTS` tới node `Module` của file
  bị sửa (schema: `IMPORTS` = `Import` → `Module`; một hop, lấy từ graph baseline). Sắp theo đường dẫn, tối đa 50 file.
  Vượt 50 thì ghi `scope_truncated: true`. Giới hạn 120 s mỗi lần chạy. Biến môi trường `MYPYPATH` = các
  `source_roots` của `verify_patch` có trong `copy`, để mypy tìm được package nằm dưới `src/` (không có biến này,
  `from pkg import f` báo `import-not-found` cả trước lẫn sau patch, và lỗi xuyên file bị che mất).
- `parse_tool_report` cần `diagnostic_context`: `scope` (đường dẫn tương đối, đã sắp), `scope_hash = scope_digest(scope)`,
  `config_hash` = sha256 của file cấu hình, `interpreter_ref = f"{sys.executable}|{sys.version}"` (như
  `static_checks.py:55`). Hai lần chạy trước và sau dùng cùng phạm vi, nếu không `compare_diagnostics` trả
  `STATIC_BINDING_CHANGED`.
- File patch tạo mới: trong lần chạy trước patch, ghi một file rỗng ở đúng đường dẫn đó (rồi xoá trước khi ghi bản sau
  patch), để hai lần chạy cùng phạm vi và mọi lỗi của file mới đều tính là lỗi mới. File patch xoá thì không nằm trong
  phạm vi.
- Cả hai đều truyền file cấu hình qua tham số, nên không đọc `pyproject.toml`, `setup.cfg`, `mypy.ini` hay plugin của
  repo đích.
- So sánh bằng `compare_diagnostics(before, after, build_line_map(before_sources, after_sources))`. `checks` của
  `verify_patch` có thêm:
  - `"lint": {"status": ..., "details": {...}}` và `"typecheck": {"status": ..., "details": {...}}`;
  - `status`: `PASS` (không có lỗi mới), `FAIL` (có lỗi mới mức error hoặc warning), `NOT_RUN` (thiếu công cụ, quá
    thời gian, không có file `.py` nào bị sửa), `ERROR` (công cụ chạy nhưng không đọc được kết quả);
  - `details`: `tool_version`, `scope`, `scope_truncated` (chỉ mypy), `introduced` (tối đa 20 lỗi: đường dẫn, dòng, mã,
    thông báo), số `introduced`/`resolved`/`persisting`, và `reason` khi không `PASS`.
- Trạng thái tổng của `verify_patch`:
  - `lint` `FAIL` → trạng thái tổng `FAIL`, thêm reason `NEW_LINT_ERRORS`;
  - `typecheck` không đổi trạng thái tổng, kể cả khi `FAIL` (đợi đo mức nhiễu); agent vẫn đọc được trong `checks`;
  - `NOT_RUN` hoặc `ERROR` của hai check không đổi trạng thái tổng.
- `evidence_fields`: `lint_passed` = `checks.lint.status`, `static_typecheck_passed` = `checks.typecheck.status`.
  `_NOT_MEASURED` chỉ còn `semantic_invariant_preserved`. `score_patch` không đổi (không có trọng số mới).
- Tài liệu: thêm hai check vào mô tả tool `verify_patch_graph_constraints` và vào `docs/context_payload_contract.md` (hoặc
  tài liệu mô tả `checks` hiện có).

### 6.3 Kiểm thử
- `patch_static`: Ruff thấy `F821` mới khi patch dùng một tên chưa định nghĩa → `FAIL`; lỗi `F821` có sẵn trước patch
  và vẫn còn → `PASS`; mypy bắt lỗi ở file **không bị sửa** import một tên đã bị đổi → `typecheck` `FAIL`; thiếu công cụ
  (giả `-m` không tồn tại) → `NOT_RUN`; quá thời gian → `NOT_RUN`; repo đích có `pyproject.toml` với `[tool.ruff]`
  `select = ["ALL"]` → không ảnh hưởng kết quả.
- `verify_patch`: `lint` `FAIL` làm trạng thái tổng `FAIL`; `typecheck` `FAIL` không đổi trạng thái tổng; `evidence_fields`
  trả đúng hai trường.
- Chạy lại toàn bộ suite; ghi tên các test lỗi có từ trước.

## 7. Phần để lại cho người làm
- Tên hàm trong `patch_static.py` và cách tách nhỏ bên trong.
- Cách giả `run_jarvis` trong test.
- Chọn nơi ghi `jarvis_mode` và `jarvis_seconds` trong kết quả của `build_or_update_graph`, theo đúng chỗ `scip_mode` đang
  được ghi.

## 8. Rủi ro
- JARVIS mỗi lần sửa file vẫn chạy một lượt Docker. Trên repo nhỏ có thể vài giây; repo lớn có thể chạm timeout 120 s
  (R1: lỗi 9/50 task). Bộ kiểm ở §5.3 đo thời gian này.
- mypy không có dependency của repo đích nên báo `import-not-found` cho thư viện ngoài. Các lỗi này có cả trước và sau
  patch nên bị loại khi so; chỉ còn khi patch thêm import mới.
- `verify_patch` chậm thêm: tối đa 2 × (30 + 120) s trong trường hợp xấu nhất; thường dưới vài giây trên repo nhỏ.
