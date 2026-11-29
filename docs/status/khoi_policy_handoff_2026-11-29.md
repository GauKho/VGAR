# Optional retrieval MCP and live stats handoff

Base: `VGAR-MCP` at `1648fec2fc95eef19f8289cf0c43d412afcd48e5`.
Development branch: `finetune-dev-20261129`.

The change packages Khôi's existing local retrieval integration in `vgar_policy`
and adds its installer/configuration reference, runtime tests and English live
statistics. Core code in `src/vgar` is unchanged. The selected 6.44 MB LoRA adapter
is now included at `artifacts/policy/xlam-namefirst`, with a checksum manifest and
portable config. Base weights, datasets, session databases and old result logs
are not added. Saved team ablation results retain their
existing content. The extension has its own development branch; the official
team checkout is kept separate.

Use [the installation and operation guide](../local_retrieval_policy.md) for
explicit paths and ON/OFF behavior. Reference model pins and inference limits
are in `configs/policy/selected-model.json`. Only the base weights remain external:
`scripts/policy_integration/prepare_base_model.py` prepares the exact public
revision and writes its receipt after validating all seven files. The source
clone already contains the selected adapter; no additional training is required.

## Statistics changes

- One OpenCode command `/vgarstat`, with Ctrl+G as its shortcut.
- English compact panel; D toggles secondary counters and accounting notes.
- One-second polling while visible, with no parallel reader and cleanup on close.
- Same read-only backend for `vgarstat` in PowerShell; it works alongside coding.
- Provider coding usage and local Qwen usage stay separate; no invented price.
- Existing profiles can upgrade UI paths with backups. Archived run configs and
  ZIPs stay untouched. Restart an already-open TUI to load the new plugin.

## Verification on 2026-11-29

The following records the initial runtime/package verification. The adapter
distribution follow-up adds checks of the real committed weights, portable
metadata and base download/verification helper using small fixtures and no
real network download. The updated CPU suite passed **124 tests**. Existing local
base files were also checked with `--verify-only`, without download or inference.
The subsequent path audit passed **128 CPU tests**, including a different source
checkout, arbitrary profile names, apostrophes/spaces, and explicit OpenCode
data/cache homes. Setup now exposes those writable locations; the upgrade wrapper
uses the actual profile directory name. Generated profiles remain machine-local.

- **115 Python tests passed**: policy execution/fallback, evidence, allowlists,
  quotas, cancellation, ON/OFF, cache, telemetry, setup and package layout.
- **9 Node tests passed**: live poll lifecycle and compact English formatting.
- A built wheel was extracted outside the checkout and imported without the old
  `baseline` tree. Its packaged native MCP bridge built a graph and read source
  from a tiny test repository. Plugin assets were present; torch was not loaded.
- OpenCode **2.4.2** connected all four MCP servers through a newly installed
  external profile. Adapter identity matched; no coding prompt or GPU inference
  was run by this preflight.
- Actual TUI replay on a private copy of a completed session confirmed Ctrl+G,
  `/vgarstat`, English compact output and D/Details. The replay contains synthetic
  counters for UI checks; it is **not a benchmark result**.
- The PowerShell module produced a read-only compact snapshot from an existing
  OFF profile without activating a venv or starting another coding agent.

The first preflight found a parent-directory probe config and was retained as
a failed preparation attempt. The guard rejected it. A separate clean target
then passed; the failed preparation was not reclassified as a successful run.

Initial sandboxed child-process test/build attempts stalled and were terminated
by their verified process IDs. Retrying those local operations outside the sandbox
completed. This concerns the development tool environment, not model quality.

## Retained limitations

The model/host retrieval algorithm and selected adapter are unchanged. The core
`read_file` prefix cap can prevent reading declarations beyond 64 KiB; the policy
returns fallback rather than silently claiming evidence. This handoff does not
resolve that limitation or add new localization/repair-quality measurements.
Existing source-validated handoffs and passing CPU contracts must not be reported
as semantic localization accuracy. Run task tests separately for repair outcomes.
