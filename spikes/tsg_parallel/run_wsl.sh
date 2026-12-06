# Usage (WSL): bash spikes/tsg_parallel/run_wsl.sh <task> <workers>   (from ~/vgar-live with this spike copied in, or the repo checkout)
task=$1; w=$2
cd "$(dirname "$0")/../.."; ulimit -s 65536; export NODE_OPTIONS="--max-old-space-size=6144"; T=~/vgar-tools


/usr/bin/time -v env PYTHONPATH=src ~/.vgar-wsl/bin/python spikes/tsg_parallel/tsg_parallel.py ~/rt1live \
  ~/rt1live/data/manifests/swelive-babb27e45e07-stage1-185.json $task --workers $w --out ~/rt1live/results/tsg_parallel/$task-w$w.json \
  --node $T/node-big --scip-entry $T/node_modules/@sourcegraph/scip-python/index.js \
  --lsp-entry $T/node_modules/pyright/langserver.index.js \
  --tsg-executable ~/tsg/bin/tree-sitter-graph --tsg-tree-sitter-dir ~/tsg/config 2> >(grep -E "Maximum resident|Elapsed|Traceback|Error" >&2)
