# M2 spike: gold patch cleaning with GraphDiff `ast`

Report: `docs/status/tv2_m2_gold_cleaning_2026-12-04.md`.

Run in WSL (R1 results and manifest live there; clones on D:):

```bash
cd /mnt/d/kltn/vgar_mcp_mvp_demo/spikes/gold_cleaning
PYTHONPATH=/mnt/d/kltn/vgar_mcp_mvp_demo/src ~/vgar/.venv/bin/python -B clean_gold.py \
  ~/rt1/data/manifests/w10-dev-50-gold.json ~/rt1 /mnt/d/kltn/rt1-history \
  ~/rt1/results/r1_hist_none/tasks gold_cleaning_r1_hist_none.json
```

Result on the 50 dev tasks: 70/70 gold functions change behaviour; nothing to clean.
