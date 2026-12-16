# ZIP and folder repository input

User request: accept both a ZIP file and an existing folder in the independent viewer.

Use the existing bounded snapshot/build pipeline for both. A new folder reader copies
regular source files into a new output, using the existing dependency/VCS exclusions.
It rejects linked paths and special files, bounds file count/size/depth, and records
relative content hashes. Recheck the selected source inventory after copying and after
building. Output must be outside the input folder. Never import or execute input code.

Retain existing ZIP commands and profiles. Add `Build-From-Folder.ps1` plus a common
`Build-Graph.ps1` launcher that detects a supplied path or offers ZIP/folder pickers.
Both retain Standard/Large caps and the clean pinned builder. Folder origin is
`INDEPENDENT_FOLDER_BUILD`, with a content inventory identity, not an agent-use claim.

Directly building in the selected folder would write analysis artifacts into it;
making a temporary ZIP would add unnecessary compression. Reusing a copied source
snapshot keeps the existing isolation and provenance rules.

Implementation and verification:

1. Add failing tests for copy/exclusions, changes/links, limits and output overlap.
2. Implement the folder reader and share the trusted build stage with ZIP.
3. Add launcher detection/pickers and folder-specific metadata/help.
4. Run unit/real-builder and PowerShell ZIP/folder smoke checks; keep the existing
   Meridian snapshot and demo inputs unchanged. No packages, Docker or model calls.

Completed 16/12/2026: 39 tests PASS; Ruff and PowerShell syntax PASS. Common launcher
ZIP and folder paths both built successfully. Folder example: 2 Python files,
18 nodes / 23 edges. Hashes of 4,335 pre-existing snapshot/input files unchanged.
Read-only review found and resolved a junction-replacement race using
`source_handles.py`; its deterministic regression test failed on the old reader
and passes with handle-based reads. Review recheck found no remaining important
defect. Evidence: `evidence/folder-input/verification.json` and `tests.xml`.
