# TV2 · SWE-bench-Live: các lượt người dùng chạy (06/12/2026)

> Spec `docs/superpowers/specs/2026-12-06-swelive-500-evaluation-design.md`, plan
> `docs/superpowers/plans/2026-12-06-swelive-evaluation.md` (Task 5–6). Mọi lệnh chạy trong WSL (Ubuntu).

## 0. Trước khi chạy: commit code

Lượt chính phải chạy trên code đã commit, để báo cáo ghi được hash. Các file mới và file sửa của đợt này:

```text
src/vgar/evaluation/swelive.py                      (mới)
scripts/prepare_swelive_manifest.py                 (mới)
ablation_matrix/run_swelive_eval.py                 (mới)
ablation_matrix/summarize_swelive.py                (mới)
tests/test_swelive_dataset.py                       (mới)
ablation_matrix/tests/test_run_swelive_eval.py      (mới)
ablation_matrix/tests/test_summarize_swelive.py     (mới)
src/vgar/evaluation/gold_impact.py                  (sửa: tách impact_on_document)
src/vgar/evaluation/retrieval/dataset.py            (sửa: instance id được có dấu chấm)
tests/test_gold_impact.py                           (sửa)
docs/superpowers/specs/2026-12-06-swelive-500-evaluation-design.md
docs/superpowers/plans/2026-12-06-swelive-evaluation.md
docs/status/tv2_swelive_runs_2026-12-06.md
```

Working tree còn nhiều thay đổi chưa commit từ các đợt trước (`impact.py`, `live_build.py`, các server…). Code đo là
toàn bộ `src/`, nên cần commit cả những thay đổi đó (hoặc chủ động bỏ) trước lượt chính. Ghi lại hash:

```bash
git -C /mnt/d/kltn/vgar_mcp_mvp_demo rev-parse HEAD
```

## 1. Bản chụp code và dữ liệu

Chạy từ một bản chụp đúng commit, để sửa code trong checkout chính lúc đang chạy không lẫn vào kết quả (mỗi task là một
tiến trình mới, đọc code từ đĩa).

```bash
H=<hash ở bước 0>
rm -rf ~/vgar-live && mkdir ~/vgar-live
git -C /mnt/d/kltn/vgar_mcp_mvp_demo archive "$H" | tar -x -C ~/vgar-live
mkdir -p ~/rt1live && cp -r /mnt/d/kltn/swe-live/eval/data ~/rt1live/ && cp /mnt/d/kltn/swe-live/eval/pilot.txt ~/rt1live/
ls ~/rt1live/data/manifests   # swelive-babb27e45e07-stage1-185.json, swelive-babb27e45e07-stage2-315.json
```

Dữ liệu: SWE-bench-Live `verified`, revision `babb27e45e072219195db7a744bbf0d3c1a36e56`, tạo bằng
`scripts/prepare_swelive_manifest.py` (Claude chạy 06/12): giai đoạn 1 = 185 task (157 nhiều file, 81 repo), giai
đoạn 2 = 315 task.

## 2. Lệnh chạy chung

```bash
cd ~/vgar-live
ulimit -s 65536
export NODE_OPTIONS="--max-old-space-size=6144"
T=~/vgar-tools
LIVE() { PYTHONPATH=src ~/.vgar-wsl/bin/python ablation_matrix/run_swelive_eval.py ~/rt1live "$@" --prune --resume \
  --node $T/node-big --scip-entry $T/node_modules/@sourcegraph/scip-python/index.js \
  --lsp-entry $T/node_modules/pyright/langserver.index.js \
  --tsg-executable ~/tsg/bin/tree-sitter-graph --tsg-tree-sitter-dir ~/tsg/config; }
SUM() { PYTHONPATH=src ~/.vgar-wsl/bin/python ablation_matrix/summarize_swelive.py "$1"; }
```

Cấu hình là cấu hình server (spec §5.1): TSG + SCIP, LSP dự phòng; giới hạn SCIP 600 s, LSP 30 s / 200 request; cánh
`task_trace`; ngân sách 4000 và 12.000. Mỗi task chạy trong tiến trình con, quá 3600 s thì bị dừng cả nhóm tiến trình và
ghi là `FAILED / TimeoutExpired`; tiến trình SCIP/pyright còn sót cũng bị dừng. Ctrl-C hay `kill` tiến trình cha cũng
dừng luôn task đang chạy. Mạng cần có (tải archive từ codeload); archive, cây mã nguồn và các thư mục chạy SCIP/LSP cũ
bị xoá sau mỗi task. Cây mã nguồn gồm file `.py` cùng `pyproject.toml`, `pyrightconfig.json`, `.pyi` (SCIP đọc như ở
server). Kiểm đĩa WSL trước khi chạy: `df -h ~` (cần vài chục GB trống).

## 3. Pilot (8 task)

```bash
M1=~/rt1live/data/manifests/swelive-babb27e45e07-stage1-185.json
LIVE "$M1" --out ~/rt1live/results/pilot --only ~/rt1live/pilot.txt 2>&1 | tee ~/rt1live/pilot.log
SUM ~/rt1live/results/pilot
mkdir -p /mnt/d/kltn/swe-live/eval/results && cp -r ~/rt1live/results/pilot ~/rt1live/pilot.log /mnt/d/kltn/swe-live/eval/results/
```

8 task: `beeware__briefcase-2089`, `Pyomo__pyomo-3588`, `arviz-devs__arviz-2408`, `matplotlib__matplotlib-28584`
(nhiều file; matplotlib là repo đã gặp ở dev), `aiogram__aiogram-1575`, `apify__crawlee-python-1181`,
`aws-cloudformation__cfn-lint-3866`, `pypa__pipenv-6380` (một file). Repo nhỏ, vừa, lớn.

Báo Claude khi xong. Claude kiểm từng file: `SUCCEEDED` hoặc lý do rõ ràng; đủ hai ngân sách; có `trace`, `i1`;
`layer_status.scip` sẵn sàng hoặc LSP đỡ; có `peak_rss_mb`. Số pilot **không** dùng để chỉnh gì. Ước lượng giai đoạn 1 =
trung bình `wall_seconds` × 185; quá 48 giờ thì Claude hỏi lại trước khi chạy.

## 4. Giai đoạn 1 (185 task)

Chạy sau khi Claude xác nhận pilot. Thư mục kết quả mới, nên 8 task pilot được chạy lại trên cùng commit.

```bash
nohup bash -c 'cd ~/vgar-live; ulimit -s 65536; export NODE_OPTIONS="--max-old-space-size=6144"; T=~/vgar-tools;
  PYTHONPATH=src ~/.vgar-wsl/bin/python ablation_matrix/run_swelive_eval.py ~/rt1live \
    ~/rt1live/data/manifests/swelive-babb27e45e07-stage1-185.json --out ~/rt1live/results/stage1 --prune --resume \
    --node $T/node-big --scip-entry $T/node_modules/@sourcegraph/scip-python/index.js \
    --lsp-entry $T/node_modules/pyright/langserver.index.js \
    --tsg-executable ~/tsg/bin/tree-sitter-graph --tsg-tree-sitter-dir ~/tsg/config' > ~/rt1live/stage1.log 2>&1 &
tail -f ~/rt1live/stage1.log      # mỗi task một dòng: [n/185] id: STATUS giây MB
```

Bị ngắt (tắt máy, WSL dừng) thì chạy lại đúng lệnh: `--resume` bỏ qua task đã có file kết quả. Mỗi lần chạy ghi
`summary_run_<tên manifest>.json` trong thư mục kết quả. Xong thì:

```bash
cd ~/vgar-live && PYTHONPATH=src ~/.vgar-wsl/bin/python ablation_matrix/summarize_swelive.py ~/rt1live/results/stage1
cp -r ~/rt1live/results/stage1 ~/rt1live/stage1.log /mnt/d/kltn/swe-live/eval/results/
```

### Task lỗi vì hạ tầng (mạng, tải archive)

Tải archive có giới hạn 180 s, không thử lại. Task lỗi vì mạng là lỗi hạ tầng, không phải lỗi thuật toán: được chạy
lại trên **cùng commit, không sửa code** (spec §6), và báo cáo ghi lại danh sách. Liệt kê rồi xoá đúng các file đó và
chạy lại lệnh ở trên (`--resume` chỉ chạy các task không còn file):

```bash
cd ~/rt1live/results/stage1/tasks
python3 -c "import json,glob;[print(f, json.load(open(f))['error_class'], json.load(open(f))['error'][:80]) for f in glob.glob('*.json') if json.load(open(f))['status']!='SUCCEEDED']"
# gửi danh sách cho Claude; chỉ xoá các task lỗi tải/mạng (URLError, TimeoutError, 'Download exceeds bounded size')
```

## 5. Giai đoạn 2 (315 task, nếu chạy)

Cùng bản chụp `~/vgar-live`, cùng thư mục `--out ~/rt1live/results/stage1`, đổi manifest thành
`swelive-babb27e45e07-stage2-315.json`. Nếu code đã đổi sau giai đoạn 1, bộ tổng hợp sẽ dừng (hai `builder_hash`): khi
đó phải chạy lại cả giai đoạn 1 trên commit mới.
