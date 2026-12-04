#!/usr/bin/env bash
# I1 with the three configurations of docs/status/layers_in_build_measurement_guide.md §2:
#   baseline, A (tree-sitter-graph + follow_variable_readers), AB (+ Joern + narrow_with_dataflow).
# Usage (WSL, from the repo): bash spikes/i1_dataflow/run_i1.sh [baseline|A|AB|all] [LIMIT]
set -euo pipefail
WHICH="${1:-all}"
LIMIT="${2:-}"
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${PY:-$HOME/vgar/.venv/bin/python}"
OUT="${OUT:-$HOME/rt1/results/i1}"
TSG=(--tsg-executable "$HOME/tsg/bin/tree-sitter-graph" --tsg-tree-sitter-dir "$HOME/tsg/config")
COMMON=(--manifest "$HERE/configs/m1/w10_dev_manifest.json" --data-root "${DATA_ROOT:-$HOME/w10}"
        --parquet "${PARQUET:-$HOME/w9/dataset/test-00000-of-00001.parquet}"
        --task-inputs "$HERE/configs/m3/w10_dev/tasks" ${LIMIT:+--limit "$LIMIT"})

cd "$HERE"
run() {  # name, extra args...
  local name="$1"; shift
  echo "=== $name -> $OUT/$name"
  "$PY" scripts/measure_patch_impact.py "${COMMON[@]}" "$@" --out "$OUT/$name" 2>&1 | tee "$OUT/$name.log"
}
mkdir -p "$OUT"
case "$WHICH" in
  baseline|all) run baseline ;;&
  A|all)        run A "${TSG[@]}" --follow-variable-readers ;;&
  AB|all)       run AB "${TSG[@]}" --joern --follow-variable-readers --narrow-with-dataflow ;;
esac
