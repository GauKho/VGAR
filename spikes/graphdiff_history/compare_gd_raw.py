"""graphdiff - raw paired deltas for R1 --history runs (``--compare-history`` reports only X - none).

Usage (WSL): python spikes/graphdiff_history/compare_gd_raw.py  (reads ~/rt1/results/r1_hist_{none,raw,graphdiff})
"""
import json,glob,os,random
R=os.path.expanduser("~/rt1/results/r1_hist_%s/tasks")
def load(m): return {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob(R%m+"/*.json")}
runs={m:load(m) for m in ("none","raw","graphdiff")}
m0=runs["raw"][next(iter(runs["raw"]))]["arms"]["task_trace"]["metrics"]; keys=[k for k in m0 if isinstance(m0[k],(int,float))]
def met(m,t,k):
    v=runs[m][t]["arms"]["task_trace"]["metrics"].get(k); return v if isinstance(v,(int,float)) else None
random.seed(0)
for k in keys:
    d=[met("graphdiff",t,k)-met("raw",t,k) for t in runs["raw"] if met("raw",t,k) is not None and met("graphdiff",t,k) is not None]
    bs=sorted(sum(random.choice(d) for _ in d)/len(d) for _ in range(2000))
    print("%-22s n=%d d=%+.4f ci=[%+.3f,%+.3f] W/L=%d/%d"%(k,len(d),sum(d)/len(d),bs[50],bs[1949],sum(x>1e-9 for x in d),sum(x<-1e-9 for x in d)))
# rank changed at all?
ch={p:sum(runs[p][t]["arms"]["task_trace"]["rank_hash"]!=runs["none"][t]["arms"]["task_trace"]["rank_hash"] for t in runs["none"]) for p in ("raw","graphdiff")}
print("tasks whose ranking differs from none:", ch)
print("tasks where gd ranking != raw:", sum(runs["graphdiff"][t]["arms"]["task_trace"]["rank_hash"]!=runs["raw"][t]["arms"]["task_trace"]["rank_hash"] for t in runs["raw"]))
