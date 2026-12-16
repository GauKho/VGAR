# VGAR Repository Graph Viewer

Công cụ xem graph repository trong trình duyệt. Input gồm file ZIP, folder source Python hoặc database SQLite của VGAR. Output là snapshot độc lập với HTML tương tác offline, graph JSON, database và metadata để đối chiếu.

## 1. Chọn cách sử dụng

| Nhu cầu | Cần chuẩn bị |
|---|---|
| Chỉ xem graph đã tạo trên máy khác | File `index.html` của snapshot và trình duyệt desktop |
| Mở snapshot kèm kiểm tra checksum | Folder snapshot đầy đủ, `Open-Viewer.ps1`, Windows PowerShell |
| Tự tạo graph từ ZIP/folder | Viewer, Git, Python, source VGAR đúng commit và dependencies |
| Xuất graph từ database VGAR | Viewer, Python và database có schema VGAR tương thích |

Phân tích source hiện tại chỉ hỗ trợ **Python, chế độ static**. SCIP, LSP, TSG, Joern và JARVIS không tự bật. Không cần OpenCode, 9Router, model hoặc Docker để tạo graph theo cách này.

## 2. Xem snapshot hoặc gửi cho người khác

Cách đơn giản nhất: mở `index.html` trong snapshot bằng Edge/Chrome. Có thể gửi riêng file này; người nhận không cần Python, VGAR hoặc Docker. HTML tự chứa dữ liệu, không cần web server.

Nếu muốn kiểm tra checksum trước khi mở, mở PowerShell tại thư mục viewer rồi chạy:

```powershell
$viewer = (Get-Location).Path
Get-ChildItem -LiteralPath "$viewer\snapshots" -Directory | Select-Object Name

powershell.exe -NoProfile -ExecutionPolicy Bypass `
    -File "$viewer\Open-Viewer.ps1" `
    -Snapshot "$viewer\snapshots\meridian-vgar-874b6f80-20261216"
```

Thay tên snapshot bằng tên thực sự có trong danh sách. Lệnh kiểm tra trạng thái READY và SHA256 của HTML rồi mở trình duyệt, không build lại. Checksum phát hiện thay đổi file, không phải chữ ký xác thực người gửi.

**Lưu ý chia sẻ:** HTML chứa tên symbol, đường dẫn và thuộc tính/evidence của code. Nếu gửi cả snapshot thì có thể gửi kèm source và database. Kiểm tra nội dung trước khi chia sẻ.

## 3. Chạy trên máy bàn giao đã setup

```powershell
Set-Location -LiteralPath 'D:\Project\CAPSTONES\repository-graph-viewer'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Build-Graph.ps1 -Profile Large
```

Chọn **Choose ZIP...** hoặc **Choose folder...**, rồi chọn input. Công cụ tạo snapshot mới và tự mở graph sau khi hoàn tất. Cancel để thoát. Với repo nhỏ có thể dùng Standard hoặc bỏ tham số Profile.

Python mặc định trong script là đường dẫn riêng của máy bàn giao. Trên máy khác cần setup và truyền `-Python` như bên dưới.

## 4. Setup trên máy khác để tự tạo graph

### Yêu cầu

- Windows, Windows PowerShell 5.1 cho launcher/hộp thoại và Git trong PATH.
- Python 3.11 khuyến nghị; VGAR khai báo hỗ trợ `>=3.11,<3.14`.
- Trình duyệt desktop; đủ RAM/dung lượng cho bản sao source, database, JSON và HTML. Graph lớn có thể tạo output hơn 1 GB.
- Internet khi tải VGAR/cài dependencies lần đầu. Xem HTML có sẵn không cần mạng.

### Các file cần copy

Copy các file sau vào một thư mục độc lập, **không nằm trong Git working tree**, ví dụ `E:\repository-graph-viewer`:

```text
README.md
archive_input.py
folder_input.py
source_handles.py
graph_data.py
repository_graph.py
build_worker.py
viewer.html
Build-Graph.ps1
Build-From-Zip.ps1
Build-From-Folder.ps1
Export-Database.ps1
Open-Viewer.ps1
```

Có thể copy thêm snapshot cần xem. Không cần copy toàn bộ evidence, snapshot khác hoặc venv cũ.

**Không chỉ copy `runtimes\vgar-874b6f80` từ máy tác giả:** đó là Git worktree liên kết với repo VGAR chính. Máy nhận cần checkout Git độc lập để không phụ thuộc đường dẫn `.git` trên máy tác giả.

### Chuẩn bị builder và Python

Mở PowerShell tại thư mục viewer vừa nhận. Các lệnh sau dành cho máy mới, khi thư mục builder và `.venv` chưa tồn tại; không clone chồng lên runtime đang dùng.

```powershell
$viewer = (Get-Location).Path
$builder = Join-Path $viewer 'runtimes\vgar-874b6f80'

git clone --no-checkout https://github.com/GauKho/VGAR.git "$builder"
if ($LASTEXITCODE -ne 0) { throw 'Clone VGAR thất bại' }

git -C "$builder" checkout --detach 874b6f8071fa6a75f767049696068e7bf0dfdd87
if ($LASTEXITCODE -ne 0) { throw 'Checkout builder thất bại' }

py -3.11 -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'Tạo môi trường Python thất bại' }

$py = Join-Path $viewer '.venv\Scripts\python.exe'
& $py -m pip install "$builder"
if ($LASTEXITCODE -ne 0) { throw 'Cài dependencies VGAR thất bại' }

git -C "$builder" rev-parse HEAD
git -C "$builder" status --porcelain
```

HEAD phải đúng commit trên và status không có output. Không sửa builder để ép qua kiểm tra pin. Cài package VGAR nhằm chuẩn bị dependencies; worker vẫn import source từ checkout đã pin.

Hướng dẫn setup được viết theo cấu hình hiện tại, chưa được kiểm chứng trên mọi máy nhận. Nếu clone/checkout/cài package lỗi, lưu lỗi và xử lý trước khi build.

## 5. Tạo graph từ ZIP hoặc folder

Mở PowerShell tại thư mục viewer. Với terminal mới, khai báo lại các biến:

```powershell
$viewer = (Get-Location).Path
$py = Join-Path $viewer '.venv\Scripts\python.exe'

# Cửa sổ chọn input.
powershell.exe -NoProfile -ExecutionPolicy Bypass `
    -File "$viewer\Build-Graph.ps1" -Python "$py" -Profile Large
```

Hoặc chỉ định trực tiếp. Thay đường dẫn ví dụ bằng input thật trên máy nhận:

```powershell
# ZIP.
powershell.exe -NoProfile -ExecutionPolicy Bypass `
    -File "$viewer\Build-Graph.ps1" `
    -InputPath 'E:\inputs\my-repository.zip' `
    -Name 'My repository' -Python "$py" -Profile Large

# Folder.
powershell.exe -NoProfile -ExecutionPolicy Bypass `
    -File "$viewer\Build-Graph.ps1" `
    -InputPath 'E:\projects\my-repository' `
    -Name 'My repository' -Python "$py" -Profile Large
```

Mỗi lần chạy tạo folder mới trong `snapshots`, không ghi đè snapshot cũ. Thêm `-NoOpen` nếu chỉ muốn tạo output. Dùng `-Output 'E:\graph-output\new-snapshot'` để chọn thư mục **chưa tồn tại**, ngoài input folder và ngoài Git working tree.

Chọn repository root chứa source/cấu hình dự án, không chọn riêng `.git`, `.venv` hoặc `node_modules`. Các thư mục VCS/dependency/cache phổ biến bị bỏ qua; danh sách nằm trong `archive_input.py`. ZIP có một thư mục bao ngoài được bỏ lớp bao khi phù hợp.

Folder được copy vào snapshot và kiểm tra inventory/hash trước/sau build. Không đổi source trong lúc chạy. Công cụ không chạy code, test, Git hook hay cài dependencies của input; symlink/junction và đường dẫn không an toàn bị từ chối.

Repo hỗn hợp chỉ phân tích phần Python; không có Python sẽ báo lỗi. Xem `partial_files`, confidence và provenance để hiểu giới hạn phân tích static.

## 6. Thao tác và giải thích graph

1. Xem tên repository, graph version, source revision và nguồn snapshot ở đầu trang.
2. Tìm tên function/class hoặc đường dẫn; chọn kết quả để xem vùng lân cận.
3. Click node/cạnh để xem ID, file/dòng, loại quan hệ, confidence và provenance.
4. Dùng `Focus this node`, số hops và giới hạn node. Mặc định 2 hops/80 node; số đang hiển thị khác tổng số trong snapshot.
5. `Overview` hiển thị mẫu có giới hạn. `Architecture` chỉ hiện dữ liệu kiến trúc có sẵn. `Entry symbol` không xác nhận entry point thực thi.
6. Bật `Edge labels`/bộ lọc khi cần. Nét đứt thể hiện heuristic/MAY_CALL/độ tin cậy thấp. Mũi tên giữ hướng gốc; traversal lân cận đi hai chiều.
7. Cuộn để zoom, kéo nền để pan, kéo node để bố trí; `Fit` để căn khung.

Snapshot không tự cập nhật khi source/database thay đổi.

### Bằng chứng graph đến từ VGAR

- ZIP/folder: `build-report.json` ghi module VGAR thực sự import và hash. `manifest.json` ghi `builder_commit`, `builder_module`, `builder_module_sha256`, nguồn input và graph version. `graph.db` chứa graph builder tạo.
- Database: manifest ghi database nguồn và version đã xuất. Muốn chứng minh **agent thực sự dùng graph**, đối chiếu thêm với session/audit của agent.
- Tạo hoặc xem graph thành công không tự chứng minh có MCP tool call. Chế độ static này không được coi là full Arch-CPG.

## 7. Xuất graph từ database VGAR

Dùng SQLite backup API để sao lưu nhất quán rồi xuất version đã chọn; không build lại source hoặc checkpoint database nguồn. Database phải có schema tương thích (`graph_metadata`, `nodes`, `edges`); không dùng database session `opencode.db`.

```powershell
$viewer = (Get-Location).Path
$py = Join-Path $viewer '.venv\Scripts\python.exe'
$db = 'E:\demo-output\coding-graph.db' # Thay bằng database graph thật

powershell.exe -NoProfile -ExecutionPolicy Bypass `
    -File "$viewer\Export-Database.ps1" `
    -Database "$db" -ListVersions -Python "$py"
```

Copy nguyên graph_version có status ready từ output, rồi chạy cả khối:

```powershell
$version = Read-Host 'Dán graph_version có status ready'
powershell.exe -NoProfile -ExecutionPolicy Bypass `
    -File "$viewer\Export-Database.ps1" `
    -Database "$db" -GraphVersion "$version" -Python "$py"
```

Không đoán version theo repo khác. Exporter giữ layer có sẵn, không tạo thêm layer thiếu. HTML/JSON chỉ hiện version đã chọn; database backup có thể chứa nhiều version/source. Database bận hoặc WAL lỗi thì đợi phiên dừng sạch/dùng backup SQLite hợp lệ; không xóa WAL/SHM để ép chạy.

## 8. File output và giới hạn

| File/thư mục | Vai trò |
|---|---|
| `index.html` | Graph tương tác offline, có thể gửi riêng để xem |
| `manifest.json` | READY, nguồn, version, số liệu, phạm vi và builder |
| `graph.json` | Node/cạnh và metadata của version đã chọn |
| `graph.db` | Database VGAR được tạo hoặc backup |
| `checksums.json` | SHA256 các file output cấp snapshot |
| `source/`, `source-identity.json` | Bản sao source và inventory/hash của ZIP/folder |
| `build-report.json`, `build.*.log` | Module/hash builder, file đã phân tích, parse partial và log |
| `graph-size.json` | Số node/cạnh thực tế và giới hạn trước ingest |
| `failure.json` | Lỗi của lượt tạo snapshot chưa hoàn tất |

Chỉ coi snapshot hoàn tất khi có manifest với `status: READY`.

| Giới hạn ZIP/folder | Standard (mặc định) | Large |
|---|---:|---:|
| Entries | 5.000 | 20.000 |
| File Python | 1.000 | 3.000 |
| Node | 100.000 | 250.000 |
| Cạnh | 200.000 | 500.000 |
| Timeout worker | 180 giây | 300 giây |

Giới hạn chung: ZIP nén 100 MB; tổng giải nén khai báo của ZIP/source folder 250 MB; 2 MB/file; sâu tối đa 30 cấp. Dung lượng dùng byte thập phân. Entries ZIP tính cả metadata thư mục bị bỏ qua; folder tính mục đã duyệt, không duyệt sâu thư mục loại trừ.

Export database giới hạn 100.000 node/200.000 cạnh, backup timeout 30 giây. Đây là ngưỡng từ chối, không bảo đảm mọi repo dưới ngưỡng đều chạy nhẹ. Không cắt graph để ép READY.

## 9. Lỗi thường gặp

| Lỗi/hiện tượng | Cách xử lý |
|---|---|
| Không tìm thấy Python tại `C:\Users\pc\...` | Truyền `-Python` trỏ đến môi trường trên máy đang dùng |
| Builder không đúng pin hoặc dirty | Kiểm tra commit và checkout sạch; không bỏ kiểm tra pin |
| Worktree hỏng sau khi copy | Tạo clone độc lập theo mục 4 |
| Vượt giới hạn | Thử Large nếu phù hợp; vượt Large thì đánh giá lại phạm vi |
| Output đã tồn tại | Chọn thư mục mới hoặc để launcher tự đặt tên |
| Output nằm trong input/Git working tree | Chuyển output sang folder độc lập |
| Source thay đổi/link bị từ chối | Dùng source ổn định và đường dẫn thật |
| Database/WAL/schema lỗi | Dùng database tương thích hoặc backup SQLite hợp lệ; giữ sidecar |
| Build thất bại | Đọc `failure.json`, `build.stderr.log`; không coi output dở là READY |
| Trình duyệt chậm | Giảm vùng hiển thị/đóng tab khác; HTML vẫn tải toàn bộ dữ liệu nên cần RAM |

## 10. Phiên bản và kiểm chứng trên máy bàn giao

- Builder pin: **874b6f8071fa6a75f767049696068e7bf0dfdd87**, bản merge từ `tv2/multifile-expansion`.
- Builder tại `runtimes\vgar-874b6f80`; trên máy tác giả là worktree. Runtime demo ShopFlow cũ được giữ riêng.
- Kiểm chứng ngày 16/12/2026: **39 Python tests PASS**, scoped Ruff PASS. Edge headless mở Meridian, tìm kiếm/chuyển Overview đạt, không ghi nhận JS exception/request HTTP từ trang.
- Snapshot Meridian mới: `snapshots\meridian-vgar-874b6f80-20261216`, **1.932 file Python, 128.078 node, 196.409 cạnh**, không có parse partial. HTML khoảng 232 MB.
- Evidence: `evidence\builder-update-20261216\tests.xml`, `verification.json`, `browser-check.json`. Một số đường dẫn trong inventory snapshot cũ không còn ở lần đối chiếu cuối; xem `prior-paths-missing.json`. Luôn liệt kê snapshot thực tế trước khi mở.
- Đổi builder pin cần kiểm chứng và tạo snapshot mới, không sửa metadata của snapshot cũ.

Nếu có folder `tests`, có thể cài pytest vào môi trường riêng rồi chạy từ thư mục viewer:

```powershell
& $py -m pip install 'pytest>=8,<9'
& $py -B -m pytest tests -q -p no:cacheprovider
```

Test real builder hiện dùng `DEFAULT_PYTHON` của máy bàn giao trong `repository_graph.py`; máy nhận cần cấu hình hằng số này nếu muốn chạy nguyên suite. Chạy viewer bình thường chỉ cần truyền `-Python`. Các test build không chạy code mục tiêu.

## 11. Nội dung nhánh GitHub bàn giao

Nhánh `viewer/repository-graph-viewer-20261216` chứa riêng source viewer, launcher, tests, ví dụ ZIP nhỏ, tài liệu và ba file evidence kiểm chứng đã chọn. Đây là nhánh độc lập của cùng remote VGAR, không thay đổi nhánh main.

`runtimes/`, `snapshots/`, venv, browser profiles/cache và log phát sinh không được commit. Các output trên máy tác giả vẫn giữ tại chỗ. README có nhắc snapshot/evidence lịch sử trên máy bàn giao; chúng không mặc định nằm trong bản GitHub này. Các tài liệu trong docs ghi lại các mốc phát triển cũ; README hiện tại là hướng dẫn sử dụng chính.

Sau khi clone nhánh này, copy source viewer ra một folder độc lập ngoài Git working tree trước khi build (xem mục 4), hoặc dùng CLI với --output trỏ ra ngoài checkout và chuẩn bị builder đúng pin. Launcher mặc định tạo snapshot bên cạnh script, nên chạy trực tiếp trong Git checkout sẽ bị kiểm tra an toàn từ chối output. Để chỉ xem snapshot, người gửi cung cấp index.html riêng.
