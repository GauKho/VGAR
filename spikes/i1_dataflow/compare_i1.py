"""Per-task impact region of I1 baseline / A / AB (~/rt1/results/i1). Run in WSL with the vgar venv."""
import json, os
R = os.path.expanduser("~/rt1/results/i1")
D = {c: {t["task_id"]: t for t in json.load(open(f"{R}/{c}/i1.json"))["tasks"] if t["status"] == "OK"} for c in ("baseline", "A", "AB")}
print("AB task impact_flags sample:", next(iter(D["AB"].values())).get("impact_flags"))
print("task".ljust(32), "f2p", "| graph nodes/tests/f2p  base | A | AB", "| diff nodes/tests/f2p")
same = 0
for k, b in D["baseline"].items():
    g = lambda c: (D[c][k]["graph"]["region_nodes"], D[c][k]["graph"]["region_tests"], D[c][k]["graph"]["f2p_hit"])
    same += g("baseline") == g("A") == g("AB")
    d = b["diff_only"]
    print(k[:32].ljust(32), f'{b["f2p_measurable"]}/{b["f2p_total"]}', "|", g("baseline"), g("A"), g("AB"), "|", (d["region_nodes"], d["region_tests"], d["f2p_hit"]), b["impact_status"], len(b["changed_files"]))
print("identical across configs:", same, "/", len(D["baseline"]))
