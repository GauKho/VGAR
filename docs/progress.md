# Execution ledger — implementation-plan.md

Ruling: user authorized the proposed direction and implementation in this turn; proceed inline, no extra approval round. Standalone directory is the isolation boundary, not the dirty VGAR checkout. No Git commit or worktree metadata mutations.

Pre-flight: archive_input -> ZIP build -> graph_data export -> offline viewer share explicit paths and JSON payload {metadata,nodes,edges}. Database export takes an explicit version; ZIP build obtains its version from the real builder. Snapshot storage always precedes UI generation.

Task 1: complete. Initial RED 19 failures for missing implementation; full suite now GREEN 24 tests. Real WAL backup includes committed WAL data without input DB/WAL content changes; invalid schema/version/dangling edges rejected.

Task 2: complete. Static real VGAR builds two unrelated Python fixtures without executing target code. Actual ShopFlow ZIP smoke 615/930, synthetic Library example 18/23. CLI supports isolated Python (-I) via trusted tool path bootstrap. Worker scrubs inherited VGAR_* to keep trace/resolver settings from leaking into the demo. Trace-isolation regression observed RED before fix.

Task 3: complete. Three PowerShell wrappers parsed; both ZIP and database wrappers exercised with -NoOpen. Offline browser 16 checks PASS on three snapshots, screenshot visually inspected. Ruff and whitespace PASS. Original fallback tests 7 PASS. Protected 178 viewer and paired demo static/support files unchanged, excluding runtime/.git/bytecode/browser QA profile.

Review: fresh read-only repository_viewer_review found one P2 ignored-root exclusion bug. Three tests reproduced it RED, then exclusion moved before wrapper stripping; full suite 24 PASS. No other material findings. Review resolution retained in evidence/review-resolution.json.

Ruling: no Git branch finalization applies to this standalone, non-repository tool. No commit/push, dependency installation, model/container calls, global config edits or demo reset. Original ShopFlow fallback preserved.
