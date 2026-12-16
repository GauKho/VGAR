# Repository Graph Viewer — approved direction, 2026-12-05

The user approved extending visualization to multiple repositories, retaining the original ShopFlow viewer and isolating every output from the demo.

Two inputs: a ZIP of Python source, built by the pinned VGAR static builder; or an existing VGAR SQLite database, exported through a consistent SQLite backup with an explicitly selected ready graph version. ZIP mode is independently built evidence, never proof of agent use. Database mode identifies its source database/version; agent use still requires session/audit evidence. Neither mode executes uploaded code, starts models/containers, downloads packages, nor edits the original demo.

Approaches considered: an external analyzer would produce a different graph; modifying the original ShopFlow viewer would weaken the fallback. Chosen: a separate standalone tool reusing its renderer and export schema. Existing ShopFlow artifacts stay untouched.

Outputs: a new directory containing source copy (ZIP mode), standalone graph.db, graph.json, index.html, manifest.json and checksums.json. No overwrites. The viewer uses dynamic repository labels, search, architecture and bounded overview, no ShopFlow presets or live claims. Default view 2 hops/80 nodes; all selected-version nodes/edges are exported. No external browser assets.

ZIP extraction rejects unsafe Windows/POSIX paths, links, duplicate/colliding names and excessive sizes; ignores dependency/VCS/cache directories. One common ZIP wrapper directory is removed. Current ZIP analysis covers Python only; unsupported files and parse limitations are reported. Database mode supports the pinned VGAR SQLite schema, preserves every relation type, and fails on missing/unready versions or dangling edges. WAL databases use the SQLite backup API, not raw copying.

Implementation is outside a Git repository; no Git worktree, commit or source merge is needed. Use the installed policy venv for real builder tests; no dependency installation. Preserve input ZIP/DB and original viewer/demo file inventories around verification.
