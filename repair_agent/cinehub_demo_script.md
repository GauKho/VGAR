# CineHub: kịch bản demo VGAR-MCP trước hội đồng (29/11/2026)

Demo dài 12 phút (cộng 3 phút dự phòng). Một coding agent trong OpenCode dùng ba MCP server của VGAR để định vị và sửa
**một lỗi lan qua ba file** của repo CineHub: thời gian giữ ghế. Lời dẫn viết bằng tiếng Việt; prompt cho agent viết bằng
tiếng Anh, vì grounding làm việc tốt hơn với tiếng Anh.

- **Repo:** bản sạch `D:\kltn\cinehub_workspace_main_clean` (không có `benchmark/`, không có git history). Demo chạy trên
  một bản giải nén mới ở `D:\kltn\cinehub_demo`, để bản gốc luôn sạch.
- **Agent:** OpenCode, model `oc/big-pickle`, variant medium, giống lượt ShopFlow đợt 6. [Nhóm điền nếu đổi model.]
  Mỗi lần demo hoặc tập dùng một session mới.
- **Server VGAR:** commit đang dùng `git -C D:\kltn\vgar_mcp_mvp_demo log --oneline -1`; ghi lại trước buổi demo.
- **Chạy thử ngày 29/11:** toàn bộ luồng đã chạy trên một bản sao bằng MCP client (không qua model). Kết quả nằm ở cột
  "Kết quả mong đợi" bên dưới.

Đây là phần **trình diễn quy trình**, không phải đánh giá chất lượng sửa lỗi. Prompt có gọi tên từng tool để hội đồng thấy
từng công cụ; trong thực nghiệm A/B, agent tự chọn tool. Nếu bị hỏi, nói rõ điều này (xem Q15 trong tài liệu phản biện).

## 0. Chuẩn bị (làm trước buổi bảo vệ, khoảng 10 phút)

```powershell
# 1. Bản làm việc mới, tách khỏi bản gốc
Remove-Item -Recurse -Force D:\kltn\cinehub_demo -ErrorAction SilentlyContinue
New-Item -ItemType Directory D:\kltn\cinehub_demo | Out-Null
tar -xzf D:\kltn\cinehub_workspace_main_clean.tar.gz -C D:\kltn\cinehub_demo
Set-Location D:\kltn\cinehub_demo

# 2. Git để agent và người trình bày xem được git diff, và để reset giữa các lần tập
git init
git config core.autocrlf false        # giữ LF; CRLF làm lệch snapshot của graph (bài học từ ShopFlow)
Add-Content .git\info\exclude "opencode.json", "__pycache__/", ".pytest_cache/"
git add -A; git commit -m "CineHub main (10 injected bugs)"; git tag base

# 3. Thư mục dữ liệu của server: graph, audit log, metrics (nằm ngoài repo)
New-Item -ItemType Directory -Force D:\kltn\vgar-work\data\cinehub | Out-Null
Remove-Item D:\kltn\vgar-work\data\cinehub\* -Recurse -Force -ErrorAction SilentlyContinue
```

Tạo `opencode.json` trong repo. File phải ghi **không có BOM**, nếu có BOM thì OpenCode bỏ qua file:

```powershell
$cfg = @'
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "vgar-graph": {
        "type": "local",
        "command": ["D:\\kltn\\vgar_mcp_mvp_demo\\.venv\\Scripts\\python.exe", "-m", "vgar.mcp.servers.graph_server"],
        "environment": {
          "PYTHONUTF8": "1",
          "PYTHONPATH": "D:\\kltn\\vgar_mcp_mvp_demo\\src",
          "VGAR_GRAPH_BACKEND": "sqlite",
          "VGAR_REPOSITORY_ROOT": "D:\\kltn\\cinehub_demo",
          "VGAR_GRAPH_DATABASE": "D:\\kltn\\vgar-work\\data\\cinehub\\graph.db",
          "VGAR_MCP_AUDIT_LOG": "D:\\kltn\\vgar-work\\data\\cinehub\\graph.jsonl",
          "VGAR_SCIP_ENTRY": "D:\\kltn\\vgar_mcp_mvp_demo\\artifacts\\m1\\w7-w8\\scip-runtime\\node_modules\\@sourcegraph\\scip-python\\index.js",
          "VGAR_LSP_ENTRY": "D:\\kltn\\vgar_mcp_mvp_demo\\artifacts\\m1\\w5-w6\\lsp-runtime\\node_modules\\pyright\\langserver.index.js"
        },
        "codemode": false
      },
      "vgar-execution": {
        "type": "local",
        "command": ["D:\\kltn\\vgar_mcp_mvp_demo\\.venv\\Scripts\\python.exe", "-m", "vgar.mcp.servers.execution_server"],
        "environment": {
          "PYTHONUTF8": "1",
          "PYTHONPATH": "D:\\kltn\\vgar_mcp_mvp_demo\\src",
          "VGAR_GRAPH_BACKEND": "sqlite",
          "VGAR_REPOSITORY_ROOT": "D:\\kltn\\cinehub_demo",
          "VGAR_GRAPH_DATABASE": "D:\\kltn\\vgar-work\\data\\cinehub\\graph.db",
          "VGAR_LEASE_ROOT": "D:\\kltn\\cinehub_demo",
          "VGAR_ALLOWED_SELECTORS": "[\"tests\"]",
          "VGAR_MCP_AUDIT_LOG": "D:\\kltn\\vgar-work\\data\\cinehub\\execution.jsonl"
        },
        "codemode": false
      },
      "vgar-repository": {
        "type": "local",
        "command": ["D:\\kltn\\vgar_mcp_mvp_demo\\.venv\\Scripts\\python.exe", "-m", "vgar.mcp.servers.repository_server"],
        "environment": {
          "PYTHONUTF8": "1",
          "PYTHONPATH": "D:\\kltn\\vgar_mcp_mvp_demo\\src",
          "VGAR_LEASE_ROOT": "D:\\kltn\\cinehub_demo",
          "VGAR_MCP_AUDIT_LOG": "D:\\kltn\\vgar-work\\data\\cinehub\\repository.jsonl"
        },
        "codemode": false
      }
    },
    "timeout": { "execution": 900000 }
  }
}
'@
[IO.File]::WriteAllText("D:\kltn\cinehub_demo\opencode.json", $cfg, (New-Object Text.UTF8Encoding($false)))
```

Kiểm tra trước khi vào phòng:

```powershell
node --version                                   # SCIP cần Node (đã thử với v24.15.0)
python -B -m pytest -q -p no:cacheprovider       # mong đợi: 62 failed, 85 passed
opencode mcp list                                # vgar-graph, vgar-execution, vgar-repository: connected
```

**Cấu hình global.** `C:\Users\nlhnh\.config\opencode\opencode.json` hiện cũng khai ba server `vgar-*`, nhưng trỏ vào
ShopFlow (`shopflow-clean2`) và một worktree của OpenCode. File `opencode.json` trong repo khai lại đủ ba tên server nên sẽ ghi
đè cấu hình global. Lần tập đầu tiên cần xác nhận điều đó: sau prompt 1, file `D:\kltn\vgar-work\data\cinehub\graph.db`
phải xuất hiện. Nếu agent báo `repo_path` bị từ chối, nghĩa là cấu hình global đang được dùng; khi đó tạm xoá khối `mcp`
trong file global.

**Tập ít nhất một lần, và quay màn hình lượt tập** để dùng làm phương án dự phòng. Reset sau mỗi lần tập:

```powershell
Set-Location D:\kltn\cinehub_demo
git reset --hard base; git clean -fdx -e opencode.json
Remove-Item D:\kltn\vgar-work\data\cinehub\* -Recurse -Force -ErrorAction SilentlyContinue
```

## 1. Bảng thời gian

| Phút | Bước | Màn hình |
|---|---|---|
| 0:00–1:00 | Mở đầu, chạy bộ test | Terminal |
| 1:00–3:00 | Prompt 1: dựng graph, tóm tắt kiến trúc | OpenCode |
| 3:00–9:00 | Prompt 2: định vị, sửa, kiểm tra lỗi giữ ghế | OpenCode |
| 9:00–11:00 | Prompt 3: báo cáo; người trình bày tự chạy test và xem diff | OpenCode, rồi terminal |
| 11:00–12:00 | Số liệu tool từ log, kết | Terminal |
| 12:00–15:00 | Dự phòng | |

## 2. Từng bước

### Bước 1: mở đầu (1 phút)

*Lời dẫn:* "CineHub là backend đặt vé xem phim, khoảng 45 module. Nhóm cài sẵn 10 lỗi; bộ test là bản đúng và không bị
sửa. Hôm nay em sửa một lỗi lan qua nhiều file bằng coding agent có công cụ VGAR."

```powershell
python -B -m pytest -q -p no:cacheprovider       # 62 failed, 85 passed
python -B -m pytest -q -p no:cacheprovider tests/unit/test_seats.py::TestHold   # 2 failed, 5 passed
```

Chỉ vào: `test_hold_returns_expiry` (mong đợi hết hạn sau 600 giây) và `test_expiry_boundary`.

### Bước 2: dựng graph (2 phút)

Mở `opencode`, chọn model, dán **Prompt 1**.

*Kết quả mong đợi (chạy thử 29/11):* `build_or_update_graph` trả `mode: cold`, khoảng 6 giây, 2.096 node, 3.390 cạnh;
`layers`: `scip: ready`, `lsp: skipped (SCIP ready)`.

*Lời dẫn:* "Agent tự dựng graph qua MCP. Cạnh gọi hàm được SCIP resolve; nếu SCIP lỗi thì server chuyển sang LSP, rồi
resolver tĩnh. Graph lưu ở SQLite ngoài repo, nên repo không bị đổi."

### Bước 3: sửa lỗi giữ ghế (6 phút)

Dán **Prompt 2**. Trong lúc agent chạy, nói theo từng tool khi nó xuất hiện:

| Tool | Kết quả mong đợi (chạy thử 29/11) | Lời dẫn |
|---|---|---|
| `find_task_anchors` | Test `TestHold.test_hold_returns_expiry` (1.00), `ApiHandlers.create_booking` (0.43), `SeatService.hold` (0.40) | "Issue được nối vào node của graph: test được nhắc tên, hàm trùng tên với từ khoá." |
| `get_related_context` | Trong context có `services/seats.py`, `services/bookings.py`, các test giữ ghế | "Context được xếp hạng và cắt theo ngân sách token; agent đọc những file này trước." |
| `explain_dependency_path` | `create_booking` → `BookingService.create` → `SeatService.hold`; cả hai bước là **MAY_CALL, confidence 0.30** | "Các service được nối qua constructor injection nên không resolver nào chắc chắn được. Graph không giấu điều đó: cạnh này được đánh dấu là đoán, với confidence thấp." |
| Agent đọc code | `seats.py:40` dùng `seat_hold_ttl_minutes` (giá trị 10) làm **giây**; `handlers.py:82` trả nó làm `hold_seconds`; `seats.py:27` dùng `>=` thay vì `>` | "Một con số cấu hình được hiểu theo hai đơn vị ở hai tầng, cộng thêm một lỗi biên." |
| Agent sửa và chạy test | `TestHold`: 7 passed | |
| `analyze_patch_impact` | PASS; `checked_diff` gồm 3 file; 4 component bị ảnh hưởng | "Server tự tính diff từ working tree, không cần agent gõ lại diff." |
| `verify_patch_graph_constraints` | Nếu agent đổi tên trường trong `config.py`: **NOT_RUN**, lý do `API_UNSUPPORTED_DECLARATION` (Settings, DEFAULT_SETTINGS); schema, structural, source_imports và port PASS | "NOT_RUN nghĩa là chưa kiểm được, không phải đạt. Check API chưa so được thay đổi trường của dataclass, nên server báo đúng như vậy." |
| `run_relevant_tests` | **NOT_RUN**, `NO_RELATED_TESTS` | "Test gọi `hold` qua fixture, tức cũng là injection, nên graph không có cạnh TESTS tới hàm đã sửa. Server không đoán bừa; agent chạy pytest trực tiếp." |

Nếu agent sửa theo cách giữ tên `seat_hold_ttl_minutes` (đổi `seats.py` sang `minutes=` và nhân 60 ở `handlers.py`), thì
`config.py` không đổi và `verify` có thể ra PASS. Cách này chưa chạy thử; cứ đọc đúng kết quả server trả về.

### Bước 4: báo cáo và tự kiểm (2 phút)

Dán **Prompt 3**. Sau đó người trình bày tự chạy ở terminal, không dựa vào lời agent:

```powershell
python -B -m pytest -q -p no:cacheprovider tests/unit/test_seats.py::TestHold   # mong đợi: 7 passed
python -B -m pytest -q -p no:cacheprovider                                      # mong đợi: 58 failed, 89 passed
git diff --stat                                                                 # config.py, services/seats.py, api/handlers.py
```

*Lời dẫn:* "Số test fail giảm từ 62 xuống 58 và không có test nào mới bị fail. Bốn test qua thêm là 2 test unit của
`TestHold` và 2 test integration phụ thuộc thời gian giữ ghế (`test_create_then_confirm`, `test_confirm_within_ttl`).
Các test API còn fail vì một lỗi khác ở bước đăng nhập, không thuộc phạm vi demo."

### Bước 5: số liệu tool và kết (1 phút)

```powershell
& D:\kltn\vgar_mcp_mvp_demo\.venv\Scripts\python.exe -B D:\kltn\vgar_mcp_mvp_demo\scripts\summarize_mcp_metrics.py `
  --metrics D:\kltn\vgar-work\data\cinehub\graph.metrics.jsonl `
  --metrics D:\kltn\vgar-work\data\cinehub\execution.metrics.jsonl `
  --out D:\kltn\vgar-work\data\cinehub\metrics
Get-Content D:\kltn\vgar-work\data\cinehub\metrics\mcp_metrics.md
```

Chạy thử 29/11 cho thấy: tool đọc graph mất 11–650 ms; dựng graph 5,9 s; `verify` 7,1 s.

*Lời kết:* "Mỗi lần gọi tool đều được ghi vào audit log và metrics. Demo này cho thấy quy trình và cách hệ thống báo
những gì nó chưa kiểm được. Nó không chứng minh VGAR giúp sửa lỗi tốt hơn; phần đó, kết quả thực nghiệm trong báo cáo
nói rõ là chưa phân biệt được."

## 3. Prompt (dán nguyên văn)

**Prompt 1**

```text
Use the vgar-graph tools. Call build_or_update_graph for this repository and tell me which resolver layers ran.
Then, from the graph, summarize the architecture in at most 10 lines: the layers (api, services, repositories, models,
lib) and the booking flow from POST /bookings down to SeatService.hold. Read only; do not change anything.
```

**Prompt 2**

```text
Bug report: `python -m pytest tests/unit/test_seats.py::TestHold` fails. A seat hold must last 600 seconds: a held
seat blocks other users until exactly 600 seconds after the hold and is free again at 600 seconds. Right now a hold
expires after 10 seconds, and POST /bookings reports hold_seconds 10 instead of 600.

Work in this order. Do not edit files under tests/ and do not try to fix other failing tests:
1. Call find_task_anchors with this bug report, then get_related_context from the anchors.
2. Call explain_dependency_path from cinehub.api.handlers.ApiHandlers.create_booking to
   cinehub.services.seats.SeatService.hold, and tell me the edge types and confidences on the path.
3. Read the files the graph points to and find every place where the hold duration is defined, converted or reported.
4. Reproduce with `python -m pytest tests/unit/test_seats.py::TestHold -q`, make a minimal fix, and rerun it.
5. Call analyze_patch_impact, verify_patch_graph_constraints and run_relevant_tests without a diff. Quote their status
   and reasons. NOT_RUN means "not checked", not "passed".
6. Report the root cause, every file:line you changed, and the result of each check.
```

**Prompt 3**

```text
Rerun `python -m pytest tests/unit/test_seats.py::TestHold -q` and `python -m pytest -q`, then show `git diff --stat`.
Write a short table: root cause -> file:line changed -> evidence (tests before and after, impact, verify, relevant
tests). Then list what could not be checked and why.
```

**Prompt gỡ rối** (chỉ dùng khi cần)

| Tình huống | Dán |
|---|---|
| Agent sửa file trong `tests/` | `Revert your changes under tests/ with git checkout -- tests. The tests describe the correct behaviour; fix the code instead.` |
| Agent đi sửa lỗi khác | `Stop. Only the seat hold bug is in scope. Revert changes outside the hold duration and the expiry check.` |
| Tool báo lỗi hoặc graph cũ | `Call build_or_update_graph again, then repeat the last tool call. Report the error text if it fails again.` |
| Agent đứng yên quá 1 phút | `Continue from step N.` (thay N bằng bước đang dở) |

## 4. Phương án dự phòng

| Sự cố | Cách xử lý |
|---|---|
| Model không trả lời hoặc hết quota | Chuyển sang video lượt tập; không đổi sang model khác giữa buổi |
| `opencode mcp list` không kết nối được | Kiểm tra lại `opencode.json` (không BOM, đường dẫn tuyệt đối), rồi khởi động lại OpenCode |
| Dựng graph lâu hơn 1 phút | SCIP có thể bị treo; nói về chuỗi dự phòng SCIP → LSP → static trong lúc chờ, hoặc chuyển sang video |
| Agent không sửa được trong 6 phút | Dừng agent; áp bản sửa ở mục 5 bằng tay rồi tiếp tục từ bước gọi `analyze_patch_impact` |
| Hết giờ | Bỏ bước 5; chạy luôn hai lệnh pytest ở bước 4 |

## 5. Đáp án (chỉ người trình bày xem, không dán cho agent)

| File:dòng | Code sai | Sửa |
|---|---|---|
| `cinehub/config.py:12` | `seat_hold_ttl_minutes: int = 10` | `seat_hold_ttl_seconds: int = 600` |
| `cinehub/services/seats.py:40` | `timedelta(seconds=self.settings.seat_hold_ttl_minutes)` | `timedelta(seconds=self.settings.seat_hold_ttl_seconds)` |
| `cinehub/api/handlers.py:82` | `"hold_seconds": self.svc.settings.seat_hold_ttl_minutes` | `"hold_seconds": self.svc.settings.seat_hold_ttl_seconds` |
| `cinehub/services/seats.py:27` | `rec.hold_expires_at >= self.clock.now()` | `rec.hold_expires_at > self.clock.now()` |

- Sau bốn chỗ sửa: `TestHold` 7/7; toàn bộ test từ 62 fail xuống 58 fail (đã chạy thử trên bản sao ngày 29/11).
- Một cách sửa khác cũng làm `TestHold` qua: giữ tên `seat_hold_ttl_minutes = 10`, dùng `timedelta(minutes=…)` ở
  `seats.py` và nhân 60 ở `handlers.py`. Cách này hợp lệ, miễn là cả hai tầng dùng cùng một đơn vị.
- Sửa riêng `seats.py:40` thì `test_hold_returns_expiry` qua, nhưng `test_expiry_boundary` vẫn fail vì lỗi `>=`, và
  `hold_seconds` của API vẫn sai.

## 6. Liên hệ với câu hỏi phản biện

| Điều demo cho thấy | Câu hỏi có thể gặp | Mục trong tài liệu phản biện |
|---|---|---|
| Cạnh MAY_CALL 0.30 trên đường đi qua injection | "Confidence có ý nghĩa gì? Có hiệu chỉnh không?" | Q10, B9 |
| `verify` NOT_RUN chứ không PASS | "verify PASS có che check chưa chạy không?" | B8 |
| `run_relevant_tests` NO_RELATED_TESTS | "Graph thiếu quan hệ thì sao?" | B6, Q23 |
| Prompt gọi tên tool | "Đánh giá công cụ hay đánh giá prompt?" | Q15 |
| Một lần chạy, một lỗi | "Có kết luận gì về chất lượng không?" | Q12, C10 |
