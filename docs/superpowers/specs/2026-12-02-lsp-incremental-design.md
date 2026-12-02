# LSP takes SCIP's path: incremental, reused while its inputs are unchanged — design

Status: approved 02/12/2026 (combined design; SCIP retry rule (2): retry when SCIP's key changed).
Builds on: `2026-12-02-scip-incremental-design.md` (approach A, implemented, uncommitted).

## 1. Intent

The proposal's Layer 2 (symbol/reference enrichment) is SCIP, with an "LSP-backed symbol resolver" as its fallback
and the built-in static resolver as the last fallback. After the SCIP work, SCIP builds cold and incremental and
reuses its index when nothing it reads changed. The user wants LSP to take the same path whenever it stands in for
SCIP:

- **SCIP not configured** (`VGAR_SCIP=off`, or no `VGAR_SCIP_ENTRY` and no installed runtime): LSP alone.
  - Today: every call is a full build.
- **SCIP configured but cannot start** (missing node, bad entry, crash): LSP as SCIP's fallback.
  - Today: incremental, but LSP queries everything again on every update.
- **SCIP fails while running** (600 s timeout, bad index): same as the previous case.
  - Also, SCIP is retried on every update, so each one can cost another 600 s.

## 2. Goals

- **G1.** LSP alone uses the incremental builder: `cold` first, then `incremental`.
  - `needs_full_build` is true only for Jarvis or Joern.
- **G2.** LSP answers are reused, alone or as SCIP's fallback, while the LSP reuse key (§4.2) is unchanged.
  - Otherwise LSP queries every eligible call again, as a full build does.
- **G3.** A SCIP failure is remembered with SCIP's key (§4.4).
  - While the key is unchanged, SCIP is not retried and the remembered failure report is used.
  - When the key changes, SCIP runs again.
- **G4.** Every update's document equals a full build (equality of the SCIP spec §6.1), in all three cases of §1.
  - Precondition for the SCIP-failure case: the full build fails the same way.
  - Precondition for reused LSP answers: a fresh LSP run gives the same answers. Measured: two LSP-on full builds
    were identical on ShopFlow, CineHub and django (`spikes/lsp_determinism/`). A fresh run that hits a time limit
    discards its answers and so differs; the gate reports such a step as a time-limit step, not as a mismatch.
- **G5.** Measurements on ShopFlow and CineHub for an "LSP only" mode, plus the existing modes.

## 3. Non-goals

- Per-file LSP answers. Editing one file can change the target of a call in another file, the same reason
  target-only SCIP was rejected.
- Raising LSP coverage (the 200-request default).
- Jarvis and Joern incremental.
- Persistence across server restarts.
- A django run. It is pending on memory; run it when the machine allows.

## 4. Design

### 4.1 Hook

- `PythonGraphBuilder._resolve_lsp(self, root: Path, eligible: list[_CallRecord]) -> tuple[dict, dict]`.
- The base calls `resolve_lsp_calls(root, self.nodes, eligible, self.lsp_config, self.trace)`.
- `build()` calls the hook where it calls `resolve_lsp_calls` today. Nothing else in `build()` changes.

### 4.2 LSP reuse key

The key holds everything the LSP run reads:

| Part | Value |
|---|---|
| sources | the update's `.py` digests (as for SCIP) |
| auxiliary | `auxiliary_fingerprint(root)` |
| eligible calls | sorted `(node_id, path, line, column)` of `eligible`; this list depends on the graph and on SCIP's answers |

  LSP answers are mapped to Function, Method and Class nodes (`DefinitionMapper`). Those come from layer-1
  extraction of the sources, so the sources part covers them.
| root | `root.as_uri()`; the settings sent to pyright hold absolute paths |
| interpreter | resolved `config.python_executable or sys.executable` plus `scip_environment_sha256(ScipConfig())`, i.e. the running process's package inventory |
| runtime | `runtime_fingerprint(config.command)` |
| limits | `request_timeout`, `initialize_timeout`, `total_timeout`, `max_requests`, `max_document_bytes`, `import_roots` |

### 4.3 When LSP answers are kept for reuse

- **Kept:** report status `ready`, `partial` (request cap: answers deterministic) or `not_needed`.
- **Never kept:**
  - `fallback`: a time limit (answers discarded) or any LSP error. The next update queries again.
  - A configured interpreter that is not the running process's interpreter. Its packages are not in the key.
    `VGAR_LSP_PYTHON` is optional and unset by default, so by default answers are reused.
- A run whose answers are not kept clears the stored answers, as a SCIP failure clears the stored index.
- Stored: `(key, deep copy of results, deep copy of report)`. On reuse, both are deep-copied again, since the build
  writes to the report.
- `UpdateSummary.lsp_mode` takes one of these values:

| Value | Meaning |
|---|---|
| `off` | LSP is not configured |
| `skipped` | SCIP was ready, so LSP did not run |
| `reused` | the cached answers were used |
| `full` | LSP queried every eligible call |
| `failed` | LSP did not produce usable answers |

  `lsp_seconds` is added next to it. Neither field enters the graph document.

### 4.4 Remembering a SCIP failure (rule 2)

- In `_CachingGraphBuilder._prepare_scip`, the current SCIP key is computed as today.
  - If it equals the key of the last failure, SCIP is not run. The method returns `(None, deep copy of the stored
    failure report)`.
  - `scip_mode` is `failed_reused` (a new value).
- After a failed run, `(key, deep copy of report)` is stored as the last failure.
- A ready run clears the stored failure. `build()` clears both caches.
- A failure is not remembered in these cases:
  - bundle mode or `target_only`;
  - `[tool.pyright]` in the root `pyproject.toml`;
  - the failure report carries a profile whose mode is `existing_json` or `native`.

  A failure report may carry no profile: SCIP failed before its profile was made, for example a missing node.
  Such a failure is remembered. `profile` may be missing or not a dict, so it is read defensively.
- The failure key is computed before SCIP runs, from the same parts as the reuse key.

### 4.6 A SCIP failure report without the run folder

Today, when SCIP exits with a non-zero code, the reason reads `SCIP exited with code N; see <run folder>\stderr.log`
(`scip_resolver.py:174`). The run folder name is random, so two full builds with the same failing SCIP differ in
`statistics.resolver.reason`, and a remembered failure could never equal a full build. `log_directory`, the field
§6.1 ignores, is set only after a successful run.

Change:
- set `report["log_directory"]` as soon as the run folder exists;
- the reason becomes `SCIP exited with code N; see stderr.log in log_directory`.

`graph_version` does not change, because it uses `error_type`, not `reason`. The timeout reason
(`SCIP exceeded 600s`) already has no path.

### 4.5 Who may be incremental

- `IncrementalGraphBuilder` accepts `lsp` with or without `scip`.
- `LayerConfigs.needs_full_build` = `jarvis is not None or joern is not None`.
- README: the resolver paragraph says LSP, alone or as SCIP's fallback, updates incrementally and reuses its
  answers. Only Jarvis or Joern force full builds.

## 5. Tests

- **Fake LSP** (patch `vgar.graph.builder.resolve_lsp_calls`):
  - every edit is `full` and equals a full build;
  - no edit is `reused`;
  - a stub change runs `full`;
  - a different interpreter is never reused;
  - a `fallback` report is not kept, so the next update runs again;
  - the cached report is not changed by a build;
  - `skipped` when the fake SCIP is ready;
  - LSP alone builds.
- **SCIP exit failure, real:** two full builds with `VGAR_SCIP_ENTRY` pointing at a script that exits 1 have equal
  `statistics.resolver.reason`, and the reason has no run-folder path.
- **Fake SCIP failure:**
  - the first failure runs SCIP;
  - a no-edit update is `failed_reused` with no SCIP call, and equals a full build;
  - an edit runs SCIP again;
  - recovery (failure, then ready, then reused).
- **Real runtimes** (`needs_resolvers`), the 5-step sequence of the SCIP spec:
  - LSP alone: every step equals a full build; no edit gives `lsp_mode == "reused"`;
  - SCIP forced to fail with `VGAR_SCIP_TIMEOUT=0.01`: no edit gives `scip_mode == "failed_reused"` and
    `lsp_mode == "reused"`.
- **Live build:** LSP alone gives `mode == "incremental"`; `needs_full_build` is true only for Jarvis and Joern.
- **Gate:** `edit_sequence_scip.py` gets mode `lsp-only` (no SCIP) on ShopFlow and CineHub.
  - Required: 0 mismatches.
  - Required: `no_edit` reused in modes `lsp` and `lsp-only`.
  - The report is updated.

## 6. Left to the builder

- Helper names.
- How the eligible-call digest is built (any stable encoding of the four fields).
- Where `lsp_mode` is set.
