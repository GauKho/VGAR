# VGAR-MCP

### Verified Graph-Augmented Reasoning via Model Context Protocol

**MCP servers that give a coding agent (Claude Code, OpenCode, …) a multi-layer code graph of a Python repository (Arch-CPG) and graph-based checks for the patches it writes.**

The agent still writes the code. VGAR answers graph questions (callers, dependency paths, related tests, task anchors, patch impact) and returns evidence about a proposed diff (schema, structure, public API, import cycles, lost ports, related tests before and after, ranking). No tool modifies the repository: every check runs on a temporary copy.

```mermaid
flowchart LR
    R[Repository] -->|build_or_update_graph<br/>or vgar index| DB[(Arch-CPG<br/>SQLite)]
    DB --> G[vgar-graph<br/>11 tools, 8 resources, 1 prompt]
    R --> X[vgar-execution<br/>run_relevant_tests, run_pytest]
    R --> F[vgar-repository<br/>read_file]
    G & X & F -->|stdio, MCP 2026-07-28| A[Coding agent<br/>Claude Code · OpenCode]
```

Scope and source of truth: the project proposal (*VGAR-MCP: Verified Graph-Augmented Reasoning via MCP for Multi-file Software Repair*, kept outside the repository) and the two-week plan [`docs/status/plan_2_weeks_mcp_server_2026-11-07.md`](docs/status/plan_2_weeks_mcp_server_2026-11-07.md).

## Contents

- [Optional local retrieval policy and live stats](docs/local_retrieval_policy.md)
- [Quick start](#quick-start)
- [OpenCode quick start (Windows)](#opencode)
- [Installation](#installation)
- [Attach the servers to a coding agent](#attach-the-servers-to-a-coding-agent)
- [Working session](#working-session-proposal-1011)
- [Token usage and latency](#token-usage-and-latency)
- [Troubleshooting](#troubleshooting)
- [Tools, resources and prompt](#tools-resources-and-prompt)
- [Logging and debugging](#logging-and-debugging)
- [Layers](#layers)
- [Evaluation](#evaluation)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Security](#security)

## Quick start

For Windows with OpenCode, use the complete [OpenCode quick start](#opencode).
The commands in this section use Claude Code.

Install once, then attach the three servers to each repository you work on. Each configuration serves one repository only (proposal §10.5, path jail: "chỉ truy cập repo được allowlist").

You need three absolute paths:

- `$py`: the Python of this project's `.venv`
- `$repo`: the repository the agent will edit
- `$data`: a folder **outside** that repository, for the graph and the logs (it may not exist yet)

```powershell
# 1. Install (once, in this repository)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,history,code-graph]"

# 2. Attach the three servers (Claude Code, run in the root of the repository to edit)
cd <repository>
$py   = "<ABSOLUTE PATH TO>/vgar_mcp_mvp_demo/.venv/Scripts/python.exe"
$repo = "<ABSOLUTE PATH TO THE REPOSITORY>"
$data = "<ABSOLUTE PATH TO A FOLDER OUTSIDE THE REPOSITORY>"
$logs = "<ABSOLUTE PATH TO THE LOGS>"
$db   = "<ABSOLUTE PATH TO THE REPOSITORY>/graph.db"
claude mcp add vgar-graph      -e PYTHONUTF8=1 -e VGAR_GRAPH_BACKEND=sqlite -e VGAR_REPOSITORY_ROOT=$repo -e VGAR_GRAPH_DATABASE=$data/graph.db -e VGAR_MCP_AUDIT_LOG=$data/graph.jsonl -- $py -m vgar.mcp.servers.graph_server
claude mcp add vgar-execution  -e PYTHONUTF8=1 -e VGAR_GRAPH_BACKEND=sqlite -e VGAR_REPOSITORY_ROOT=$repo -e VGAR_GRAPH_DATABASE=$data/graph.db -e VGAR_MCP_AUDIT_LOG=$data/execution.jsonl -- $py -m vgar.mcp.servers.execution_server
claude mcp add vgar-repository -e PYTHONUTF8=1 -e VGAR_LEASE_ROOT=$repo -e VGAR_MCP_AUDIT_LOG=$data/repository.jsonl -- $py -m vgar.mcp.servers.repository_server
claude mcp list                       # the three servers show "Connected"

# 3. Open the agent in the repository and ask
claude
```

For the complete Windows PowerShell setup with SCIP/LSP, see [OpenCode quick start](#opencode). A first prompt can be:

```text
Build the code graph of this repository, then find where the checkout total is computed
and which files and tests depend on it. Use the vgar-graph and vgar-execution tools.
```

The agent calls `build_or_update_graph` (the host asks you to approve it), then the read tools.

## Installation

Python 3.11–3.13. One virtual environment holds everything. The servers run on the official MCP Python SDK `2.2.0` (`from mcp.server import MCPServer`, as in the MCP build-server guide).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev,history,code-graph]"
```

| Extra | Adds | Needed for |
|---|---|---|
| `dev` | pytest, mypy, Ruff | tests; mypy and Ruff are also run by the static checks |
| `history` | dulwich | commit history (layer 4), `get_related_context` with history |
| `code-graph` | networkx | `G_code` helpers |
| `plot` | matplotlib | optional plots in evaluation scripts |
| `policy` | jsonschema | optional local retrieval MCP and profile setup |
| `policy-inference` | pinned local model libraries | CUDA worker for the optional retrieval policy; see its separate guide |

Optional graph backends JARVIS (`--enable-jarvis`) and Joern (`--joern`) require Docker.

## Attach the servers to a coding agent

Declare each server in the host configuration with a command, its arguments and its environment, using absolute paths. Then quit the host completely and reopen it. Stdio servers receive only the environment you declare.

A server stops at start-up, naming the variable, if a required variable is missing, relative, or has spaces around its value (`vgar-graph cannot start: VGAR_GRAPH_DATABASE is not set`). Relative paths are refused because `import vgar` also reads this project's `.env`, and relative values would land inside the repository being edited.

| Host | Copy | Into |
|---|---|---|
| Claude Code | [`configs/mcp_server/mcp.example.json`](configs/mcp_server/mcp.example.json) | `.mcp.json` in the repository root (project scope; Claude Code asks once whether to trust it), or use the `claude mcp add` commands of the [Quick start](#quick-start) |
| OpenCode | [`configs/mcp_server/opencode.example.jsonc`](configs/mcp_server/opencode.example.jsonc) | `opencode.jsonc` in the repository root, or use the commands below |
| Claude Desktop | [`configs/mcp_server/claude-desktop.example.json`](configs/mcp_server/claude-desktop.example.json) | `%APPDATA%\Claude\claude_desktop_config.json` |

Replace every `<ABSOLUTE ...>` placeholder. The database file may not exist yet. With Claude Code, use `claude mcp add` rather than `add-json`: Windows PowerShell 5.1 strips the quotes inside a JSON argument.

### OpenCode

Windows PowerShell quick start for the **three core MCP servers**, using CineHub
as an example. Replace the paths in step 0. `$repo` is the project root containing
`pyproject.toml`, **not** its nested `cinehub` package. Install Node.js/npm and
OpenCode first; the runtime installers need `node` and `npm.cmd` on `PATH`.
The commands below configure SCIP with LSP fallback explicitly, plus the optional
tree-sitter-graph (TSG) layer: a `tree-sitter-graph` 0.12 CLI and a `TREE_SITTER_DIR`
holding `config.json` and the compiled tree-sitter-python v0.23.6 grammar (`lib\python.dll`).
Drop the two `VGAR_TSG_*` settings to run without TSG.
Without them, `vgar-graph` still turns TSG on when `artifacts\tv2\tsg-runtime\bin\tree-sitter-graph.exe` and
`artifacts\tv2\tsg-runtime\tsdir\` exist (copy `bin` and `tsdir` from the TSG install with `robocopy`, which keeps
timestamps so the grammar is not recompiled; `tsdir\config.json` "parser-directories" must still point at the
grammar folder). Set `VGAR_TSG=off` to keep it off; host `VGAR_TSG_*` settings win.

For the optional fourth MCP, model setup and `/vgarstat`, use the separate
[local retrieval policy guide](docs/local_retrieval_policy.md). Its launcher uses
an external profile instead of the project `opencode.json` created here.

```powershell
# 0. Paths: change these for your machine.
$ErrorActionPreference = 'Stop'
$vgar = "D:\kltn\vgar_mcp_mvp_demo"       # this VGAR checkout
$py   = "$vgar\.venv\Scripts\python.exe"
$node = "C:\Program Files\nodejs\node.exe"
$scip = "$vgar\artifacts\m1\w7-w8\scip-runtime\node_modules\@sourcegraph\scip-python\index.js"
$lsp  = "$vgar\artifacts\m1\w5-w6\lsp-runtime\node_modules\pyright\langserver.index.js"
$tsg    = "D:\tools\tsg\bin\tree-sitter-graph.exe"   # TSG: CLI 0.12
$tsgDir = "D:\tools\tsg\tsdir"                       # TSG: config.json + lib\python.dll (grammar v0.23.6)
$repo = "D:\kltn\cinehub_workspace_main_clean"  # project root, not ...\cinehub
$dataRoot = "D:\kltn\vgar-work\data\cinehub"   # outside the target repository

# 1. Install VGAR once; reuse an existing prepared environment.
Set-Location -LiteralPath $vgar
if (-not (Test-Path -LiteralPath $py)) { python -m venv .venv }
& $py -m pip install -e ".[dev,history,code-graph]"

# 2. Install pinned SCIP/LSP runtimes once; skip files already present.
if (-not (Test-Path -LiteralPath $scip)) {
  powershell -ExecutionPolicy Bypass -File scripts\install_scip_runtime.ps1
}
if (-not (Test-Path -LiteralPath $lsp)) {
  powershell -ExecutionPolicy Bypass -File scripts\install_lsp_runtime.ps1
}
Test-Path -LiteralPath $node, $scip, $lsp, "$vgar\scripts\scip_windows_compat.cjs", `
  $tsg, "$tsgDir\config.json", "$tsgDir\lib\python.dll"   # TSG: last three
# All seven results must be True before continuing.

# 3. Prepare Git once. Existing repositories keep their history and changes.
Set-Location -LiteralPath $repo
$newRepository = -not (Test-Path -LiteralPath (Join-Path $repo '.git'))
if ($newRepository) { git init }
git config --local core.autocrlf false
$exclude = git rev-parse --git-path info/exclude
Add-Content -LiteralPath $exclude -Value @('opencode.json', 'opencode.jsonc', '__pycache__/', '.pytest_cache/')
if ($newRepository) {
  git add -A
  git commit -m "CineHub base"
}
git status --short

# 4. Use a new data directory for each run; retain earlier graphs and logs.
$data = Join-Path $dataRoot (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
New-Item -ItemType Directory -Path $data | Out-Null

# 5. Add the three servers; these commands write $repo\opencode.json.
Set-Location -LiteralPath $repo

opencode.cmd mcp add vgar-graph `
  --env PYTHONUTF8=1 --env VGAR_GRAPH_BACKEND=sqlite `
  --env VGAR_REPOSITORY_ROOT=$repo --env VGAR_GRAPH_DATABASE=$data\graph.db `
  --env VGAR_MCP_AUDIT_LOG=$data\graph.jsonl `
  --env "VGAR_NODE=$node" --env VGAR_SCIP_ENTRY=$scip --env VGAR_LSP_ENTRY=$lsp `
  --env VGAR_TSG_EXECUTABLE=$tsg --env VGAR_TSG_TREE_SITTER_DIR=$tsgDir `
  --env VGAR_RETRIEVAL_VARIABLE_REFERENCES=1 --env VGAR_IMPACT_FOLLOW_VARIABLE_READERS=1 `
  -- $py -m vgar.mcp.servers.graph_server

opencode.cmd mcp add vgar-execution `
  --env PYTHONUTF8=1 --env VGAR_GRAPH_BACKEND=sqlite `
  --env VGAR_REPOSITORY_ROOT=$repo --env VGAR_GRAPH_DATABASE=$data\graph.db `
  --env VGAR_MCP_AUDIT_LOG=$data\execution.jsonl `
  -- $py -m vgar.mcp.servers.execution_server

opencode.cmd mcp add vgar-repository `
  --env PYTHONUTF8=1 --env VGAR_LEASE_ROOT=$repo `
  --env VGAR_MCP_AUDIT_LOG=$data\repository.jsonl `
  -- $py -m vgar.mcp.servers.repository_server

# 6. Reapply these settings AFTER every mcp add (it replaces server fields).
$f = Join-Path $repo 'opencode.json'
$cfg = Get-Content -LiteralPath $f -Raw | ConvertFrom-Json
foreach ($name in 'vgar-graph', 'vgar-execution', 'vgar-repository') {
  $server = $cfg.mcp.servers.$name
  $server | Add-Member -NotePropertyName codemode -NotePropertyValue $false -Force
  $server | Add-Member -NotePropertyName protocol -NotePropertyValue '2026-07-28' -Force
}
if (-not $cfg.mcp.timeout) {
  $cfg.mcp | Add-Member -NotePropertyName timeout -NotePropertyValue ([pscustomobject]@{}) -Force
}
$cfg.mcp.timeout | Add-Member -NotePropertyName execution -NotePropertyValue 900000 -Force
[IO.File]::WriteAllText($f, ($cfg | ConvertTo-Json -Depth 50), (New-Object Text.UTF8Encoding($false)))

# 7. Verify configuration, then open OpenCode in the target repository.
$cfg.mcp.servers.'vgar-graph'.environment  # VGAR_NODE, VGAR_SCIP_ENTRY, VGAR_LSP_ENTRY, VGAR_TSG_*, the two flags
opencode.cmd mcp list                      # all three servers should be connected
opencode.cmd
```

Use `opencode.cmd` for the npm installation: under Windows PowerShell 5.1 its
`opencode.ps1` shim can drop `--`. If using the standalone distribution, substitute
the absolute path to `opencode.exe` (with PowerShell's `&` call operator).
Running `mcp add` again replaces server fields; repeat step 6 afterwards.
Paste the steps one block at a time: a lost line after a trailing backtick joins the
next command (for example `git status --short`) onto `opencode.cmd mcp add`. Do not rerun
step 4 alone, or the servers added earlier and later point at different data folders.
With TSG configured, the `layers` part of a `build_or_update_graph` result shows
`tsg` with `status: ready`; `fallback` gives the reason. The `VGAR_TSG_*` paths must be absolute.
TSG facts reach the agent's tools only through the two opt-in settings on `vgar-graph` (step 5 sets both;
remove them for a run without): `VGAR_RETRIEVAL_VARIABLE_REFERENCES=1` lets `get_related_context` follow variables an anchor reads or
writes (Field / GlobalVariable) and their other readers; `--env VGAR_IMPACT_FOLLOW_VARIABLE_READERS=1`
lets `analyze_patch_impact` report the functions reading a changed variable. Both are off by default.

`codemode=false` exposes the tools directly instead of through generated
JavaScript. `protocol=2026-07-28` pins the MCP protocol, and the execution timeout
allows up to 900 seconds for a first graph build. Other timeout fields are retained.

`core.autocrlf=false` keeps Git from automatically converting line endings during
new Git operations. It does not repair existing byte differences or guarantee that
`SOURCE_DIFFERS_FROM_SNAPSHOT` cannot occur. Do not normalize or recommit an existing
repository just to follow this setup. Step 4 retains prior run data; do not delete
a data directory while a server is using it.

See [`opencode.example.jsonc`](configs/mcp_server/opencode.example.jsonc) for the
equivalent configuration structure. To run without MCP, set `disabled=true` on
the servers. Disabling only the optional policy instead retains the three core
servers, as described in the local policy guide.

### Optional local finetuned retrieval

The trained xLAM name-first **LoRA adapter is included in this repository** at
[`artifacts/policy/xlam-namefirst`](artifacts/policy/xlam-namefirst/README.md)
(6.44 MB). Clone this branch normally; no Git LFS, separate adapter download or
retraining is needed. The Qwen3-1.7B base model (about 4.07 GB) stays outside Git.

Follow the [complete model setup and usage commands](docs/local_retrieval_policy.md#install-and-configure):
create a CUDA environment, run `scripts/policy_integration/prepare_base_model.py`
to download and verify the pinned base, then create a new external profile using
the bundled adapter. The guide covers the first launch, existing local model
files, caller-selected OpenCode data/cache directories, ON/OFF, logs and
statistics. Generate the external profile separately on each machine; do not
copy another machine's generated path configuration. It requires OpenCode 2.4.2 and a compatible
NVIDIA GPU for local retrieval.

- **ON:** three core MCPs plus `vgar-policy`; the trained local policy retrieves
  source-backed locations and the external coding model edits/tests.
- **OFF:** the same coding model and three core MCPs; the local policy is disabled.
- **Stats:** `/vgarstat` or Ctrl+G in OpenCode; D toggles Details. A PowerShell
  `vgarstat` command can monitor the same session while coding is active.

Use a clean target workspace for the external profile rather than overwriting
the project configuration created by the three-server quick start above.

### Optional: `run_pytest`

`run_relevant_tests` works with the configuration above. `run_pytest` (one pytest selector) is stricter: also give `vgar-execution` `VGAR_LEASE_ROOT=$repo` and the selectors it may run as a JSON list, for example `-e 'VGAR_ALLOWED_SELECTORS=["tests"]'`. Without them every call answers `ROOT_NOT_LEASED` or `SELECTOR_REJECTED`.

### Environment variables

| Variable | Server | Meaning |
|---|---|---|
| `VGAR_MCP_AUDIT_LOG` | all | **required**, absolute: audit log of every tool call |
| `VGAR_REPOSITORY_ROOT` | graph (required), execution (required unless `VGAR_LEASE_ROOT` is set) | absolute existing folder: the repository; the only one `build_or_update_graph` builds and `run_relevant_tests` tests |
| `VGAR_GRAPH_DATABASE` | graph, execution | **required** with `VGAR_REPOSITORY_ROOT`, absolute: SQLite graph file, created by `build_or_update_graph` if missing |
| `VGAR_GRAPH_BACKEND` | graph, execution | `sqlite` (default) or `snapshot` (read-only; needs `VGAR_GRAPH_SNAPSHOT_MANIFEST`, `VGAR_GRAPH_VERSION`, `VGAR_GRAPH_RESOLVER_HASH`, `VGAR_GRAPH_PROFILE_HASH` instead of a repository and database) |
| `VGAR_LEASE_ROOT` | repository (required), execution (required unless `VGAR_REPOSITORY_ROOT` is set) | absolute existing folder: root `read_file` may read and `run_pytest` runs in |
| `VGAR_ALLOWED_SELECTORS` | execution | JSON list of pytest paths or node ids `run_pytest` may run (default `[]`: none) |
| `VGAR_GRAPH_BUILD_TIMEOUT_SECONDS` | graph | limit for one build or update (default 900) |
| `VGAR_MCP_LOG_LEVEL` | all | `WARNING` (default), `INFO`, `DEBUG`; logs go to stderr |
| `VGAR_MCP_METRICS_LOG` | all | per-call metrics JSONL (default `<audit log name>.metrics.jsonl` next to the audit log) |
| `VGAR_NODE` | graph | absolute Node.js executable; otherwise `node` must be on the server's `PATH` |
| `VGAR_SCIP_ENTRY`, `VGAR_LSP_ENTRY` | graph | absolute path of scip-python `index.js` / pyright `langserver.index.js`; explicitly enable the corresponding resolver |
| `VGAR_SCIP_TIMEOUT` | graph | seconds one SCIP index may take before the static fallback (default 600) |
| `VGAR_LSP_TIMEOUT`, `VGAR_LSP_REQUEST_TIMEOUT` | graph | LSP fallback: total query budget (default 30 s) and seconds per request (default 5); hitting either discards that run's LSP answers |
| `VGAR_LSP_MAX_REQUESTS` | graph | LSP fallback: most definition requests per build, a positive integer (default 200) |

### Symbol resolvers (proposal §5.4)

Install the pinned runtimes once (needs Node.js on `PATH`):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/install_scip_runtime.ps1
powershell -ExecutionPolicy Bypass -File scripts/install_lsp_runtime.ps1
```

Pass the installed entry paths through `VGAR_SCIP_ENTRY` and `VGAR_LSP_ENTRY`, as
in the OpenCode setup above; installing the files alone does not enable a served
resolver. With both configured, SCIP runs first and LSP is a fallback. When
neither runs, the built-in static resolver is used. `layers` in the result of
`build_or_update_graph` says which one ran and why the others did not. Their run
folders go to `scip-runs/` and `lsp-runs/` next to `VGAR_GRAPH_DATABASE` (the 3 newest
are kept). With SCIP on (LSP as its fallback) updates stay incremental: SCIP re-indexes
the whole repository when a Python file, a stub or config file, the installed packages
or its runtime changed, and reuses its index otherwise. LSP, alone or as SCIP's
fallback, also updates incrementally and reuses its answers while the sources, stubs,
interpreter and limits it reads are unchanged; a SCIP failure is not retried until one of
SCIP's inputs changes. JARVIS also reuses its result while its inputs are unchanged. Only
Joern makes every build a full build.

## Working session (proposal §10–§11)

1. Open Claude Code or OpenCode in the repository and describe the problem.
2. The agent calls `build_or_update_graph` and the host asks you to approve it (the confirmation of proposal §10.5). The first call builds the graph. Until then the read tools answer `GRAPH_NOT_READY` with a hint to build.
3. The agent locates code with the read tools (`find_task_anchors`, `get_related_context`, `get_callers`, …) and edits it.
4. It checks its change with `analyze_patch_impact`, `verify_patch_graph_constraints`, `run_relevant_tests` and `rank_patch_candidates` **before** rebuilding the graph. Leave `diff` empty: the server diffs the working tree against the source the graph was built from (stored in the database) and returns what it checked in `checked_diff`, including files it could not check (new, deleted, line endings only). A diff given explicitly is applied to that same source. A graph built before this change has no stored source: rebuild it once. A change may touch at most 5 files and 500 changed lines; rebuild the graph after each checked fix. `verify_patch_graph_constraints` returns a short summary (`summary`, each check's status and reasons, `unsupported_changes`, `diagnostic_counts`); pass `details=true` for every check's details. For it and `run_relevant_tests`, the outer `status` is the verdict: PASS, FAIL, NOT_RUN (not verified) or ERROR.
5. Then it calls `build_or_update_graph` again. If the working tree still has changes nobody checked, the build first runs `analyze_patch_impact` and `verify_patch_graph_constraints` on them (no tests) and returns the results in `checks_before_update`, so a change never enters the graph unchecked. Only changed files are re-extracted, and every read tool sees the new graph on its next call without reconnecting. The database keeps only the current state of the repository, so reverting an edit serves the reverted code, and a diff checked before the rebuild no longer applies after it. If a build answers `TIMEOUT`, it keeps running and the next call waits for it.

### Example prompts

Describe the problem as a user would; the agent locates the code with the graph. On the demo repository [`tests/fixtures/vgar-demo-shop`](tests/fixtures/vgar-demo-shop):

```text
A customer reports a checkout bug: 5 BOOK (1,000,000 VND) with coupon SAVE10 gives tax = 100,000,
but the README says VAT is charged after the discount (expected 90,000). Find the cause, fix it,
and run the related tests. Use the vgar-graph and vgar-execution tools.
```

```text
Rename discount_amount to compute_discount. Before editing, list every caller in other files.
After editing, call analyze_patch_impact and verify_patch_graph_constraints with the diff.
```

Ask for `analyze_patch_impact` and `verify_patch_graph_constraints` explicitly when you want them, and always when the repository has no tests. The graph is built from the source alone, so it still finds callers, importers, signature changes, removed public API and import cycles across files, but nothing checks behaviour.

## Token usage and latency

Tool results in the chat are not annotated with tokens. Instead, every tool call writes one JSON line to `<server>.metrics.jsonl` next to its audit log: processing time, tokens in (arguments) and out (the result the model reads), and the shape of arguments and result (types and sizes, never content). Summarize per tool:

```powershell
$L = "<folder of VGAR_MCP_AUDIT_LOG>"
python scripts/summarize_mcp_metrics.py --metrics "$L\graph.metrics.jsonl" --metrics "$L\execution.metrics.jsonl" --out results\mcp_metrics
```

This prints totals and writes `mcp_metrics.md` / `mcp_metrics.json` (calls, errors, latency mean/p50/p95/max, tokens in and out per tool).

- The metric files accumulate across sessions. Rename or delete them before a run you want to measure on its own, and always the files written before 14/11/2026 (their counts are `approx_chars_div_4`).
- Token counts are UTF-8 bytes / 4 (`FALLBACK:utf8_bytes_ceil_div4`), the same counter as the retrieval evaluation (R1). They measure what the tools send, not the model's own tokens.
- The model's own tokens (prompt and answer) are counted by the host: Claude Code `/cost`, OpenCode's session statistics.
- To watch calls live, set `VGAR_MCP_LOG_LEVEL=INFO`: one `metrics tool=… duration_ms=… input_tokens=… output_tokens=…` line per call on stderr (OpenCode: `opencode --print-logs`).

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Server not connected, log says `… is not set` or `… is not an absolute path` | Declare that variable with an absolute path (see [Environment variables](#environment-variables)), then check `claude mcp list` / `opencode mcp list` |
| `opencode mcp add` prints its help | PowerShell dropped `--`: run `opencode.cmd mcp add …` |
| `Unknown tool 'vgar_graph.build_or_update_graph'` | OpenCode Code Mode: set `"codemode": false` on each server and restart OpenCode |
| `GRAPH_NOT_READY` | No graph yet for this repository: call `build_or_update_graph` |
| `TIMEOUT` from `build_or_update_graph` | The build keeps running: call again. On large repositories raise `VGAR_GRAPH_BUILD_TIMEOUT_SECONDS` and the host's tool timeout |
| `PATCH_DOES_NOT_APPLY` | Hand-written hunk line numbers: take diffs from `git diff` |
| `ROOT_NOT_LEASED` / `SELECTOR_REJECTED` from `run_pytest` | See [Optional: `run_pytest`](#optional-run_pytest), or use `run_relevant_tests` |

MCP Inspector, host log locations and more errors: [`docs/mcp_server/debugging.md`](docs/mcp_server/debugging.md).

## Tools, resources and prompt

| Server | Tools |
|---|---|
| `vgar-graph` | `search_symbols`, `get_callers`, `get_callees` (multi-hop; `MAY_CALL` listed apart), `explain_dependency_path`, `find_task_anchors`, `get_related_context`, `get_related_tests`, `analyze_patch_impact`, `verify_patch_graph_constraints`, `rank_patch_candidates`, `build_or_update_graph` (the one write tool: cold build, then incremental updates) |
| `vgar-execution` | `run_relevant_tests` (graph-selected tests before and after a diff, on a temporary copy), `run_pytest` (one allowed selector), `health` |
| `vgar-repository` | `read_file`, `health` |

Resources: `vgar://repo/summary`, `vgar://repo/schema`, `vgar://graph/node/{node_id}`, `vgar://graph/subgraph/{node_id}`, `vgar://component/{component_id}`, `vgar://task/{task_id}`, `vgar://evidence/baseline`, `vgar://audit/log`. Prompt: `repair_with_graph_context`.

`get_related_context` takes an optional `budget_tokens`: default 4000, capped at 12000 by the server, counted as UTF-8 bytes / 4. The default deviates from proposal §9.2 (`budget_tokens=12000`): hosts cut tool output near 50 KB and the measured sessions never needed more; the ceiling follows §10.5. It bounds the code of one call, not the agent's whole context. A larger request is clamped, and `diagnostics.budget` in the result says so (`requested`, `effective`, `ceiling`, `clamped`). The response is also kept under 32 KiB: the lowest-ranked items are dropped first and `diagnostics.response_limit` says how many. Each item is `node_id`, `path`, `lines`, `score`, `distance`, `why`, `snippet` (`context_format` `vgar.context.agent.v1`); the graph service still exports the full `vgar.context.v1` payload for R1 and the handoff.

`rank_patch_candidates` takes each candidate's `diff_hash` (`sha256:` + hex digest of the diff). Take diffs from `git diff`; hand-written hunk line numbers are rejected with `PATCH_DOES_NOT_APPLY`.

Details: [`tools.md`](docs/mcp_server/tools.md), [`resources.md`](docs/mcp_server/resources.md), [`prompts.md`](docs/mcp_server/prompts.md), [`contract.md`](docs/mcp_server/contract.md).

## Logging and debugging

As in the MCP build-server guide (`2026-07-28`): only JSON-RPC on stdout, one `logging.getLogger(__name__)` per module, logs on stderr (captured by the host), no protocol logging. `VGAR_MCP_LOG_LEVEL=INFO` adds a start-up line and one line per tool call; `DEBUG` adds call arguments as hashes and sizes, never diff content. Per-call metrics: see [Token usage and latency](#token-usage-and-latency).

MCP Inspector, host log locations and common errors: [`docs/mcp_server/debugging.md`](docs/mcp_server/debugging.md).

## Layers

Arch-CPG follows proposal §5.2. Each row links to its run reports. How layers 1–3 feed layers 4–6 on the real graph: [`tv2_layer_integration_run`](docs/status/tv2_layer_integration_run_2026-11-11.md).

| Layer | Content | Owner | Reports |
|---|---|---|---|
| 1 Syntax | tree-sitter-graph facts, `Identifier`, `HAS_METHOD`, `HAS_CALLSITE`, fields, config, routes | TV2 | [`tv2_layer1_run`](docs/status/tv2_layer1_run_2026-11-08.md) |
| 2 Symbols and calls | static binding, JARVIS call graph, `MAY_CALL` with confidence and provenance | TV2 | [`tv2_l2_1_jarvis_run`](docs/status/tv2_l2_1_jarvis_run_2026-11-10.md), [`tv2_l2_2_may_call_run`](docs/status/tv2_l2_2_may_call_run_2026-11-08.md) |
| 3 Graph layers | `G_code` (Joern, optional), `G_arch` lift, `G_task` overlay, trace links, schema `S`, retrieval, impact | TV2 | [`tv2_l3_1_g_code_run`](docs/status/tv2_l3_1_g_code_run_2026-11-09.md), [`tv2_ga_g_arch_run`](docs/status/tv2_ga_g_arch_run_2026-11-09.md), [`tv2_gt_1_g_task_run`](docs/status/tv2_gt_1_g_task_run_2026-11-09.md), [`tv2_tr_1_trace_links_run`](docs/status/tv2_tr_1_trace_links_run_2026-11-10.md), [`tv2_sc_1_schema_run`](docs/status/tv2_sc_1_schema_run_2026-11-10.md), [`tv2_rt_1_retrieval_run`](docs/status/tv2_rt_1_retrieval_run_2026-11-10.md), [`tv2_im_1_impact_run`](docs/status/tv2_im_1_impact_run_2026-11-09.md) |
| 4 History | commit history (dulwich), Python AST diff | TV3 | [`tv3_commit_history`](docs/mcp_server/tv3_commit_history.md) |
| 5 Evidence | graph verification, diff tests, nine-field evidence and `score(patch)` ranking | TV3 | [`tv3_static_verification`](docs/mcp_server/tv3_static_verification.md), [`tv3_diff_tests`](docs/mcp_server/tv3_diff_tests.md), [`tv3_patch_ranking`](docs/mcp_server/tv3_patch_ranking.md) |
| 6 MCP | servers, resources, prompt, security, incremental build, SQLite storage | TV1 | [`docs/mcp_server/`](docs/mcp_server/status.md) |

## Evaluation

Scripts in `scripts/` for week 2 of the two-week plan (§4–§5):

| Measure | Scripts |
|---|---|
| Retrieval (RQ1/RQ2) | `run_bm25_retrieval.py`, `run_graph_retrieval.py`, `compare_graph_vs_bm25.py`, `run_rt1_ablation.py`, `compare_rt1_ablation.py`, `materialize_dev_gold.py` |
| Graph quality | `compare_static_vs_scip.py`, `measure_trace_links.py`, `bench_schema_validation.py` |
| Incremental update | `bench_incremental.py` |
| Impact (RQ3) | `measure_patch_impact.py` |
| Verification (FAR/FRR) | `build_mutant_pool.py`, `evaluate_mutant_pool.py`, `audit_mypy_deltas.py` |
| MCP usability | `summarize_mcp_metrics.py --metrics …` (per-tool calls, latency and tokens from the servers' own metrics; works with any host) |
| SWE-bench task environments | `prepare_manifest.py`, `prepare_task_env.py`, `pin_task_images.py`, `build_swebench_test_cmds.py` |

Two scripts still read the layout of the removed `vgar solve --agent` runner and **need an adapter** before they work with patches or traces from Claude Code/OpenCode:

- `grade_repair_candidates.py --execute` (repair, official SWE-bench harness) expects `attempts/*/attempt-*.json` whose `engine_run_dir` holds `run_record.json` with `stages.apply.status == PASS` and `applied.diff`.
- `aggregate_agent_traces.py --traces … --audit …` expects `<UTC>-<task>.json` traces with `calls`, `mode`, `by` besides the audit log.

## Testing

```powershell
python -m pytest -q                                   # full suite
python -m pytest -q tests/mcp_server                  # MCP servers
python -m pytest -q tests/test_tv2_removed_stack.py   # the repo stays MCP-only (no LangChain, no generator)
```

Tests that need Docker are marked `docker`.

## Project structure

```text
src/vgar/
├── cli.py              # vgar doctor | vgar index
├── config/             # settings from environment and .env
├── contracts/          # graph schema S, context, impact, evidence contracts
├── graph/              # Arch-CPG builder (layers 1–3), SQLite store and service, retrieval, impact, history
├── mcp/                # servers, tool envelope, audit, logging, proposal layer (providers, resources, prompt, security)
├── repair/             # patch parsing/apply, workspace, executors, static/API/structural checks, patch evidence
├── evaluation/         # retrieval, incremental, trace, verification and SWE-bench harness evaluation
└── observability/      # tool instrumentation, redaction, graph build traces
scripts/                # graph building and evaluation entry points
configs/mcp_server/     # runtime, security, ranking weights, host templates
docs/mcp_server/        # layer 6 and layer 4–5 documentation
docs/status/            # plans and run reports
```

## Security

Read tools only read. `build_or_update_graph` is the one write tool: it builds only `VGAR_REPOSITORY_ROOT`, and the host asks before each call (a host with TV1's trusted context keeps its write grant). Paths stay inside the leased root, secrets and `.env` files are refused, outputs are redacted, every call is audited, test runs have server-set timeouts and output caps, and repository text is marked untrusted. See [`docs/mcp_server/security.md`](docs/mcp_server/security.md).
