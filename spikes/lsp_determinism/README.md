# Probe: is the LSP resolver's output reproducible? (02/12/2026, throwaway)

`lsp_twice.py`, results `lsp_twice_results.json`. Full build with LSP on and SCIP off, using the server's
hard-coded limits (`layer_config.py:216`: total 30 s, 5 s per request, 200 requests; inherited from the M1 W5-W6
`build_graph.py` CLI defaults), twice per repository.

| repo | eligible calls | requests | resolved | stop reason | LSP time | 2 runs equal |
|---|---|---|---|---|---|---|
| ShopFlow | 163 | 163 | 52 | none (all queried) | 3.1-3.2 s | yes (document + semantic_sha256) |
| CineHub | 861 | 200 | 40 | request limit | 2.8-3.0 s | yes |
| django | 103 588 | 200 | 12 | request limit | 6.2 s | yes |

- The binding limit is the deterministic 200-request cap (eligible calls sorted by path/line/column), never the
  time budget: output reproducible on all three repos. The time limits (30 s, 5 s) can only bite on a much slower
  or loaded machine; then the retained partial answers depend on timing.
- On django LSP answers 0.19 % of eligible calls (12 resolved): as SCIP's fallback it adds almost nothing on large
  repos; SCIP succeeding (timeout) matters far more.
