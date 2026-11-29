# Optional local retrieval policy

This extension adds `vgar-policy.retrieve_code(issue)` beside the existing Graph,
Repository and Execution MCP servers. The coding agent still edits and tests.
The core `src/vgar` implementation and its MCP contracts are unchanged.

The deployed profile is `xlam-tools-v1`: the host constructs legal retrieval
actions from the task and observations; Qwen selects an action by constrained
greedy decoding. The host executes MCP, owns the repository root, graph IDs,
lease, allowlist, quotas and logs, then validates source evidence. This is a
combined model/host policy, not unrestricted function calling or patch generation.
`READY_FOR_REVIEW` establishes source-backed output, not semantic localization
accuracy or successful repair.

## Model and limits

| Setting | Selected value |
| --- | --- |
| Base model | Qwen/Qwen3-1.7B |
| Base revision | `70d244cc86ccca08cf5af4e1e306ecf908b1ad5e` |
| Adapter | xLAM name-first, run `20261124T095827643889Z` |
| Adapter weights SHA256 | `59172f917d199c74e9f5d064b8224dd1d2d141435615bed0deaa96540ab6a229` |
| Quantization / computation | NF4 4-bit / BF16 where supported, otherwise FP16; CUDA worker only |
| Tool call attempts / model turns | 6 / 8 |
| Context / generated tokens | 3,072 / 192 per turn |
| Candidate actions / observation | 16 / 4,000 bytes |
| Request / native tool timeout | 240 s / 45 s |
| Decoding | Greedy; thinking disabled; seed 41 |

The source repository includes the selected **6,437,272-byte LoRA adapter** in
[`artifacts/policy/xlam-namefirst`](../artifacts/policy/xlam-namefirst/README.md).
A normal Git clone retrieves it; Git LFS and a separate adapter download are not
required. Its weight bytes match the selected training output exactly. The
adapter config replaces the training machine's path with the public model ID
and pinned revision; its LoRA settings are unchanged.

The approximately **4.07 GB base model** is downloaded separately, outside the
checkout. The helper below downloads only the seven pinned model/tokenizer files,
checks their sizes/SHA256, then writes `verified_weights.json`. The worker checks
that receipt's file hashes again before inference. The installable Python wheel
does not embed weights; a wheel-only deployment must copy this adapter directory
from the source release and pass its path explicitly. No training is needed to use it.

## Install and configure

Clone a branch/release that contains the adapter. For this prepared development
branch, **after it has been published**:

```powershell
git clone --branch khoi/integrate-policy-20261129 https://github.com/GauKho/VGAR.git 'D:\path\to\VGAR'
```

Use Python 3.11 or 3.12, OpenCode **2.4.2**, and a CUDA-compatible environment
for inference. The tested worker versions are torch 2.9.1+cu128, transformers
4.57.6, peft 0.18.0, bitsandbytes 0.48.2 and accelerate 1.12.0. CPU MCP and GPU
worker interpreters may be separate; install the same checkout into both.
Choose the torch CUDA wheel appropriate for the machine before installing
`policy-inference`. Existing compatible environments can be reused. The worker
requires CUDA and checks for at least 4.5 GiB of free GPU memory before loading.
That startup check does not guarantee that every request will fit in GPU memory.

The following uses one Python environment for MCP and inference. CPU MCP and GPU
worker environments can also be separate, as long as both install this same
checkout. Set the paths for the recipient machine; none refer to the training
machine. Use a clean target workspace without a project OpenCode config rather
than overwriting an existing core-only setup.

```powershell
# 1. Change these paths. The profile and base model must be outside the target.
$ErrorActionPreference = 'Stop'
$vgar = 'D:\path\to\VGAR'                 # checkout of this branch
$py = "$vgar\.venv-policy\Scripts\python.exe"
$repo = 'D:\work\target-clean'             # repository the coding agent edits
$profileDirectory = 'D:\vgar-work\profiles\target-policy-01'  # must be new
$modelDirectory = 'D:\vgar-work\models\Qwen3-1.7B'            # about 4.07 GB
$adapterDirectory = Join-Path $vgar 'artifacts\policy\xlam-namefirst'
$opencode = 'D:\tools\opencode\opencode.exe'                 # version 2.4.2
$opencodeDataHome = 'D:\vgar-work\opencode-user-data'        # writable; or existing OpenCode data home
$opencodeCacheHome = 'D:\vgar-work\opencode-cache'           # writable

# 2. Install once. No venv activation is needed.
Set-Location -LiteralPath $vgar
py -3.11 -m venv .venv-policy
# Install the appropriate CUDA-enabled torch 2.9.1 wheel first.
# Tested CUDA 12.8 example (requires a compatible NVIDIA driver):
& $py -m pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cu128
if ($LASTEXITCODE -ne 0) { throw 'CUDA torch installation failed' }
& $py -m pip install -e '.[policy-inference]'
if ($LASTEXITCODE -ne 0) { throw 'VGAR policy dependency installation failed' }

# 3. Download/verify the public pinned base; never loads a model or starts CUDA.
& $py scripts\policy_integration\prepare_base_model.py --output $modelDirectory
if ($LASTEXITCODE -ne 0) { throw 'Base-model preparation failed' }

# 4. Confirm the bundled trained adapter is present and has the expected hash.
$adapterHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $adapterDirectory 'adapter_model.safetensors')).Hash.ToLowerInvariant()
if ($adapterHash -ne '59172f917d199c74e9f5d064b8224dd1d2d141435615bed0deaa96540ab6a229') {
  throw 'Bundled adapter is missing or differs from the selected training run'
}

# 5. Create a new external profile. This step performs no inference or download.
& $py -m vgar_policy.setup `
  --repo $repo --output $profileDirectory --opencode $opencode `
  --model-path $modelDirectory --adapter-path $adapterDirectory `
  --worker-python $py --mcp-python $py `
  --opencode-data-home $opencodeDataHome --opencode-cache-home $opencodeCacheHome `
  --coding-model 'opencode/big-pickle' --selector tests
if ($LASTEXITCODE -ne 0) { throw 'Policy profile setup failed' }

# 6. Connect four MCP servers without sending a coding/model prompt.
& $py -m vgar_policy.preflight --config (Join-Path $profileDirectory 'workflow.json') --policy-mcp
if ($LASTEXITCODE -ne 0) { throw 'MCP preflight failed' }

# 7. Open OpenCode; then type the task normally.
& (Join-Path $profileDirectory 'start.ps1') -Mode on
# On a separate fresh comparison workspace/profile: start.ps1 -Mode off.
```

The base is a public Hugging Face snapshot; the helper requires no API key and
does not call a judge or coding model. Run it again to reuse valid files and
download only missing/mismatched files. Use `--verify-only` for checksums without
network access or writes. If internet is unavailable, copy the same seven base
files from a prepared machine, then run the helper normally: valid files are
reused and only the local verification receipt is written. The base inventory is
[`configs/policy/base-model-files.json`](../configs/policy/base-model-files.json).

The selected adapter already exists in the clone; do not substitute another
Qwen size or adapter run while keeping this profile's hash pin.

The output must not already exist and must be outside the target repository.
The target must have no project `opencode.json`, `opencode.jsonc` or `.opencode`
that could override this profile. OpenCode can also discover parent-directory
configuration; preflight rejects any unexpected loaded configuration document.
Setup creates absolute paths for this machine,
ON/OFF OpenCode configs, launch/resume scripts and a setup receipt. It does not
edit target source. `--opencode-data-home` chooses the data directory that holds
OpenCode's provider logins; choose the existing data home to reuse them. A new
directory starts without those saved logins, so configure the provider inside
the launched OpenCode if needed. `--opencode-cache-home` chooses a writable cache
directory. Both must be outside the target repository. When omitted, these flags
retain the original portable-install defaults: `user-data` and `user-cache`
beside the binary. For an installation in a read-only program directory, supply
the writable paths explicitly as above. `--coding-model` must name an available
coding model; the installer does not provision provider accounts.

All paths under `D:\...` in the examples are placeholders. Source/plugin paths
are derived from the installed checkout; adapter metadata uses the public model
ID. The generated external profile intentionally stores absolute paths for the
machine where setup was run. **Regenerate that profile on each recipient machine**
rather than copying a profile/session JSON from the training machine. Keep the
checkout, target, environment and model at their configured locations; regenerate
the profile after moving them. This verification targets Windows PowerShell,
not a claim that the launch scripts support every operating system.

Preflight checks the pinned coding model configuration and actual four-server
MCP connection. It sends no model request and runs no GPU inference; this alone
does not establish retrieval quality.

ON adds only the fourth MCP and the instruction to delegate retrieval once.
The actual session must show `retrieve_code`; a configured server does not prove
the coding model used it. OFF (`start.ps1 -Mode off`) retains the original three
MCP servers and the same coding model; it omits policy instructions and never
loads local weights. Compare ON/OFF using separate workspaces at the same source
commit, issue, coding model and tests. Reusing a repaired repo invalidates the
comparison. This package does not add a new benchmark or change old results.

To run OFF from the same installed profile, start a separate session with
`& (Join-Path $profileDirectory 'start.ps1') -Mode off`. OFF retains the three
original MCPs and coding model, without a local-policy worker. Optional
`-IssueFile '<absolute issue text file>'` prefills a task in either mode. Reopen
an existing session with `& (Join-Path $profileDirectory 'resume.ps1')` rather
than starting a new run.

The worker starts only when retrieval is requested. Repeated identical requests
within the service session reuse the cache while revalidating source evidence.
Failure returns `fallback_required`; the coding agent should continue with its
original tools, not repeatedly invoke the policy. Timeout/cancellation terminates
the request's worker process tree. Core tools remain responsible for their own
execution contracts.

## One stats command, two interfaces

In OpenCode, `/vgarstat` or **Ctrl+G** toggles the selected session's live panel.
It works while the coding request is active. The compact English view shows:

```text
Coding     big-pickle · Running
Tokens     40,932 in | 2,719 out
Cache      252,672 read
Processing 4m 40s

Policy     xLAM · Completed
Tokens     6,493 in | 161 out
Retrieval  2m 58s | 3 calls
Errors     0 | Fallback: No
```

These numbers illustrate the display; they are not a new evaluation result.
**D** toggles Details (provider, reasoning, cache-write, span, generation,
requests/pending/cache and accounting notes). **Esc** closes; **F** toggles full
screen. OFF shows `Policy Disabled` and omits unused policy counters. Waiting,
Initializing, Generating, Retrieving, Completed, Failed and Unavailable are
explicit states. Completed does not mean the task was repaired correctly.

For an ordinary PowerShell window, no venv activation is required:

```powershell
Import-Module '<checkout>/scripts/policy_integration/VgarStats.psm1'
vgarstat -Profile '<profile>'               # one snapshot
vgarstat -Profile '<profile>' -Watch        # refresh each second; Ctrl+C stops
vgarstat -Profile '<profile>' -Details
```

The installed Python console entry is also `vgarstat --profile <profile> --watch`.
Use `--run <runtime/mcp-sessions/id>` to select an older run, `--session-id` for
an explicit session, or `--json` for one machine-readable snapshot. A console
invocation pins one run; it does not silently switch tasks. It can run alongside
an active OpenCode process because it only reads the private DB and worker logs.

Both views use the same read-only telemetry backend. They send no prompt, call
no model and load no weights. Polling is once per second; counters change when
OpenCode/the worker records usage, not per streamed token. Closing the panel
stops its timer and aborts its own reader; refresh errors keep the last visible
snapshot marked stale rather than replacing it with invented zeros.

Coding input/output/reasoning/cache come from the provider's session ledger.
Policy tokens come from the Qwen tokenizer. They are separate accounting
categories, not UTF-8-bytes/4 estimates and not a monetary cost. No provider price
is inferred. Processing merges overlapping assistant/tool intervals and includes
tool and permission waits. Span also includes idle between turns. Both stop
after completion. Retrieval includes worker bootstrap/loading/tools/generation
and overlaps coding processing time; do not add them. Child sessions are excluded.

## Logs and existing profiles

Exit OpenCode with Ctrl+X then Q and leave PowerShell open until the result ZIP
is written. Each launch pins config and private DB under
`runtime/mcp-sessions/<id>`; workers log under `runtime/runs/<id>`. Final
`summary.json` and ZIP record usage. ZIPs include issue/source/session content;
review before sharing. Weights and session DBs are excluded from result ZIPs.

`<profile>/resume.ps1` reopens the saved session without a prompt; it preserves
its original ON/OFF mode and coding model. It creates a separate UI override
under `runtime/stats-reopen`, preserving the original run config. Do not reopen
the same DB in a second TUI while its launcher is active; use console stats.

For older profiles, from this checkout:

```powershell
& '<CPU Python>' scripts/policy_integration/upgrade_stats.py --profile '<profile>'
```

This backs up changed profile configs and updates only the plugin path, plus a
`Resume-Stats.ps1` in the containing demo folder. Archived run configs, summaries
and result ZIPs are not changed. Existing TUIs must restart to load new UI code.

## Verification and limitations

```powershell
& '<CPU Python>' -m pytest tests/policy -q
node --test tests/policy/test_stats_live.mjs tests/policy/test_stats_ui.mjs
```

The CPU suite checks real local MCP behavior, allowlists, evidence, failure and
fallback, cache, cancellation, packaging, ON/OFF and telemetry without loading
weights. Node tests cover refresh/disposal and compact formatting. Neither suite
is a new localization benchmark or a free-generation model score.

Known retrieval limitation retained from the existing integration: the source
adapter reads the prefix returned by the core `read_file` tool (64 KiB cap).
Declarations beyond that prefix can produce `INVALID_RANGE` and fallback.
This stats/packaging change does not extend the core read contract, fix that
retrieval limitation, or claim improved repair accuracy.
