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

The package contains no weights. The local model directory needs the original
`verified_weights.json` receipt; the worker verifies its listed file hashes.
Setup checks the receipt identity and adapter SHA without loading weights.
Setup does not download, copy or train a model.

## Install and configure

Use Python 3.11 or 3.12, OpenCode **2.4.2**, and a CUDA-compatible environment
for inference. The tested worker versions are torch 2.9.1+cu128, transformers
4.57.6, peft 0.18.0, bitsandbytes 0.48.2 and accelerate 1.12.0. CPU MCP and GPU
worker interpreters may be separate; install the same checkout into both.
Choose the torch CUDA wheel appropriate for the machine before installing
`policy-inference`. Existing compatible environments can be reused.

```powershell
# In this checkout; replace every path in angle brackets.
& '<CPU Python>' -m pip install -e '.[policy]'
& '<GPU Python>' -m pip install -e '.[policy-inference]'
& '<CPU Python>' -m vgar_policy.setup `
  --repo '<absolute path to clean target repo>' `
  --output '<new absolute external profile directory>' `
  --opencode '<absolute path to opencode.exe>' `
  --model-path '<local Qwen cache>' --adapter-path '<local adapter directory>' `
  --worker-python '<GPU Python>' --mcp-python '<CPU Python>' `
  --coding-model 'opencode/big-pickle' --selector tests
```

The output must not already exist and must be outside the target repository.
The target must have no project `opencode.json`, `opencode.jsonc` or `.opencode`
that could override this profile. OpenCode can also discover parent-directory
configuration; preflight rejects any unexpected loaded configuration document.
Setup creates absolute paths for this machine,
ON/OFF OpenCode configs, launch/resume scripts and a setup receipt. It does not
edit target source. The provider credentials remain in OpenCode's normal user
data directory beside the supplied binary (`user-data`). Reuse the appropriate
OpenCode installation/provider configuration; this installer does not provision
provider accounts. `--coding-model` must be set to an available coding model.

```powershell
& '<CPU Python>' -m vgar_policy.preflight --config '<profile>/workflow.json' --policy-mcp
& '<profile>/start.ps1' -Mode on
# Type the task in OpenCode. Optional: -IssueFile '<absolute issue text file>'.
```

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
