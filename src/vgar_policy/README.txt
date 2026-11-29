OPTIONAL VGAR LOCAL RETRIEVAL POLICY

The existing Graph, Repository and Execution MCPs remain unchanged. ON adds
vgar-policy.retrieve_code and delegates retrieval to Qwen3-1.7B with the selected
xLAM name-first adapter. The coding model still edits and tests. OFF removes only
the optional service and its instruction. Weights are not included in this package.

Install the policy extra into the CPU environment, and policy-inference into the
CUDA worker environment. Both must use this same release. Create a new external
profile with explicit local paths using:
  python -m vgar_policy.setup --help
The base cache must contain its original verified_weights.json receipt. The
selected adapter SHA256 is checked before installation. Nothing is downloaded or
loaded by setup. See docs/local_retrieval_policy.md in the source checkout for
full installation instructions, exact pins, budgets and known limitations.

  python -m vgar_policy.preflight --config <profile>/workflow.json --policy-mcp
  <profile>/start.ps1 -Mode on
  <profile>/start.ps1 -Mode off
Exit OpenCode with Ctrl+X then Q and wait for the result ZIP in PowerShell.

STATS (OpenCode 2.4.2)
/vgarstat or Ctrl+G toggles a live English panel, updated once per second.
D toggles Details; Esc closes; F toggles fullscreen. No prompt/model call occurs.
The console command vgarstat --profile <profile> --watch reads the same telemetry
and works alongside an active coding session. Ctrl+C stops console monitoring.
<profile>/resume.ps1 reopens a saved session without a prompt, preserving its mode.

Provider coding tokens and Qwen policy tokens remain separate. Processing merges
model/tool intervals; span also includes idle between turns. Retrieval overlaps
coding processing time, so do not add them. Counts update when usage is recorded,
not per streamed token. Child sessions are excluded. Unavailable data is explicit.
A completed retrieval/source-validated handoff is not proof of repair correctness.

Logs: profile/runtime/mcp-sessions and profile/runtime/runs. Final summary.json
and result ZIP record usage. Weights/session databases are not included in ZIPs.
Known limitation: the existing source adapter is limited by the core read_file
64 KiB prefix; deeper declarations may require explicit fallback. Core contracts
and retrieval behavior are not changed by the stats interface.
