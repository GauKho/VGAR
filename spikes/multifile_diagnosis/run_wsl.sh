#!/usr/bin/env bash
# Run the multi-file diagnosis spike on the 28 dev tasks from the ~/vgar-mf mirror.
#
# The graph cache key includes source_fingerprint(tree), so the spike must run from
# the same source tree the cache was built from. This script copies diagnose.py into
# $COPY (default ~/vgar-mf) and runs it there with the WSL interpreter; it never
# rebuilds a graph (a missing cache entry stops the run).
#
# Usage: ./run_wsl.sh [manifest] [out.json]
#   manifest  default ~/rtmf/data/manifests/verified-c104f840cc67-dev-28.json
#   out.json  default ~/rtmf/results/diagnosis.json
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COPY="${COPY:-$HOME/vgar-mf}"
ROOT="${ROOT:-$HOME/rtmf}"
PYTHON="${PYTHON:-$HOME/.vgar-wsl/bin/python}"
MANIFEST="${1:-$ROOT/data/manifests/verified-c104f840cc67-dev-28.json}"
OUT="${2:-$ROOT/results/diagnosis.json}"

mkdir -p "$COPY/spikes/multifile_diagnosis"
DEST="$COPY/spikes/multifile_diagnosis/diagnose.py"
if [ ! -f "$DEST" ] || ! cmp -s "$HERE/diagnose.py" "$DEST"; then
    cp "$HERE/diagnose.py" "$DEST"
fi

cd "$COPY"
PYTHONPATH=src "$PYTHON" spikes/multifile_diagnosis/diagnose.py "$ROOT" "$MANIFEST" "$OUT"
