# Layer combinations: none / TSG / SCIP / TSG+SCIP (02/12/2026)

Script `compare_layer_combos.py`, raw results `layer_combos.json`. Each build is
`PythonGraphBuilder(**layer_configs(env).builder_kwargs())`, the call the graph server makes for a full build
(`live_build.py` `_compute`). LSP off. 6 rounds, round-robin over the four configs, first round = warm-up; times are
the median of rounds 2-6 (in-process, Windows, Python 3.11.0, tree-sitter-graph 0.12.0, scip-python from
`artifacts/m1/w7-w8/scip-runtime`).

Repos: ShopFlow from `D:\kltn\shopflow-clean.zip` (root `shopflow/`, 27 .py); CineHub `git archive c5bc4e6`
of `D:\kltn\cinehub_workspace_main_clean` (clean base, not the edited working tree; 59 .py).

## 1. All layers active, builds deterministic

Every config reported its layers as requested: TSG `ready` with 0 failed files; SCIP `ready`
(ShopFlow 136 SCIP calls, CineHub 323; static resolver 0 calls when SCIP is on). Each config gave the same
`graph_version` in all 6 rounds. Across processes too: each config built in 3 separate processes with
`PYTHONHASHSEED` 0, 1 and 12345 gave one `graph_version` per repo and config (24 builds, same node/edge counts).

## 2. TSG+SCIP = SCIP + what TSG adds (no loss)

Check: expected = SCIP ∪ (TSG − none) − (none − TSG), for nodes (by id, all fields compared) and edges
(by `(type, source_id, target_id)`; resolution, confidence, source tool and rule id compared).

| | ShopFlow nodes | ShopFlow edges | CineHub nodes | CineHub edges |
|---|---|---|---|---|
| none | 615 | 930 | 2 096 | 3 368 |
| TSG | 823 | 1 556 | 2 834 | 5 833 |
| SCIP | 615 | 931 | 2 096 | 3 390 |
| TSG+SCIP | 823 | 1 557 | 2 834 | 5 855 |
| TSG adds / removes vs none | +208 / 0 | +626 / 0 | +738 / 0 | +2 465 / 0 |
| SCIP adds / removes vs none | 0 / 0 | +63 / −62 | 0 / 0 | +77 / −55 |
| expected TSG+SCIP | 823 | 1 557 | 2 834 | 5 855 |
| **missing / extra / attribute drift** | **0 / 0 / 0** | **0 / 0 / 0** | **0 / 0 / 0** | **0 / 0 / 0** |

No duplicate edge keys in any config. The two layers touch separate parts: TSG only adds nodes and edges
(removes nothing); SCIP adds no nodes and only swaps call edges (CALLS bound by SCIP replace static ones).
So on these two repos the combination is exact.

## 3. Build time (seconds, median of 5)

| Config | ShopFlow | CineHub |
|---|---|---|
| none | 0.10 | 0.44 |
| TSG | 3.25 | 7.47 |
| SCIP | 3.22 | 4.91 |
| TSG+SCIP | 6.33 | 12.00 |
| TSG + SCIP (sum of the two alone) | 6.47 | 12.38 |

Spread is small (max − min ≤ 0.2 s for every config). TSG+SCIP costs about the sum of the two layers: they run
one after the other. TSG is ~0.12 s per file here (one CLI process per file); SCIP is mostly a fixed start-up
cost (3.2 s for 27 files, 4.9 s for 59).

## 4. Limits

- Two small repos only; django (2 545 files) not run with SCIP+TSG. Expect TSG ~310 s there (01/12) plus SCIP.
- Edge `properties` were not compared, only key, resolution, confidence, source tool and rule id; nodes were
  compared in full.
- LSP was off; the server's default with SCIP and LSP installed adds LSP as `fallback_only`.
- Full builds only; incremental with these layers does not exist yet (spec 2026-12-01).
