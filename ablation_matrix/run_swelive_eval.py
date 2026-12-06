"""SWE-bench-Live run (spec 2026-12-06): served config, one graph per task, R1 + trace links + I1 on that graph.

Each task runs in a child process (``--task <id>``) so its peak RSS comes from ``os.wait4`` and a hung build is killed
with its whole process group after ``--task-timeout``. Linux (WSL) only for the parent loop.

  PYTHONPATH=src python ablation_matrix/run_swelive_eval.py <root> <stage manifest> --out <dir> --prune --resume \
      --tsg-executable <tsg> --tsg-tree-sitter-dir <dir> --scip-entry <index.js> --lsp-entry <langserver.index.js>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "src"), str(ROOT / "scripts")]

import run_graph_retrieval as runner
from component_metrics import component_metrics
from retrieval_variants import variant_outputs
from run_no_trace_ablation import _prune
from run_r1_ablation import run_layers

from vgar.evaluation.gold_impact import impact_on_document
from vgar.evaluation.retrieval.dataset import read_repository_sources, validate_task
from vgar.evaluation.retrieval.graph_arm import evaluate_graph_task, extract_python_tree
from vgar.evaluation.retrieval.resolver_comparison import native_context_metrics
from vgar.evaluation.retrieval.scoring import FALLBACK_COUNTER_LABEL, CorpusIndex, bytes_div4_counter, make_include
from vgar.evaluation.swelive import require_live
from vgar.evaluation.trace_quality import score_task
from vgar.graph.layer_config import prune_layer_runs
from vgar.graph.task_overlay import TaskOverlayBuilder

ARM = "task_trace"   # = RetrievalConfig(), what get_related_context serves
TREE_SUFFIX = "-scip-inputs-v1"   # tree with pyproject.toml / pyrightconfig.json / .pyi, as SCIP reads in the served repo
PR_SET_CHILD_SUBREAPER = 36


def code_hash(root: Path) -> str:
    """Fingerprint of the measured code: ``source_fingerprint`` (src, scripts, tests) plus ``ablation_matrix/*.py``.

    Args:
        root: Repository root.
    """
    runner_files = {p.name: runner.sha256(p.read_bytes()) for p in sorted((Path(root) / "ablation_matrix").glob("*.py"))}
    return runner.sha256(json.dumps({"source": runner.source_fingerprint(root)["digest"], "ablation_matrix": runner_files},
                                    sort_keys=True))


def prune_task(root: Path, row: dict) -> None:
    """Delete the task's archive and both source trees (plain and with SCIP inputs)."""
    _prune(root, row)
    shutil.rmtree(root / "data" / "repositories" / "trees" / (runner.key_of(row) + TREE_SUFFIX), ignore_errors=True)


def _terminate(signum: int, _frame: Any) -> None:
    raise SystemExit(128 + signum)   # SIGTERM / SIGHUP go through run_child's cleanup like Ctrl-C


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Command line; resolver limits default to the server's (``layer_config.py``)."""
    from vgar.graph.layer_config import add_layer_options

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", type=Path, help="file of instance ids to run")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--budgets", type=lambda text: tuple(int(x) for x in text.split(",")), default=(4000, 12000))
    parser.add_argument("--task", help="child mode: evaluate this one instance id")
    parser.add_argument("--task-timeout", type=float, default=3600)
    parser.add_argument("--node", default="node")
    parser.add_argument("--scip-entry", type=Path)
    parser.add_argument("--scip-timeout", type=float, default=600)
    parser.add_argument("--lsp-entry", type=Path)
    parser.add_argument("--lsp-timeout", type=float, default=30)
    parser.add_argument("--lsp-max-requests", type=int, default=200)
    add_layer_options(parser)
    return parser.parse_args(argv)


def _base_record(row: dict, builder_hash: str) -> dict[str, Any]:
    keys = ("instance_id", "repo", "stage", "is_multi_file", "n_source_files", "seen_in_dev")
    return {key: row[key] for key in keys} | {"builder_hash": builder_hash}


def _source_roots(files: list[str]) -> list[str]:
    return sorted({path.split("/", 1)[0] if "/" in path else path for path in files})


def served_layers(args: argparse.Namespace):
    """``run_layers`` with LSP as SCIP's fallback only, as the server's ``layer_configs`` sets it (spec §5.1)."""
    from dataclasses import replace

    layers = run_layers(args)
    return replace(layers, lsp=replace(layers.lsp, fallback_only=True)) if layers.scip and layers.lsp else layers


def evaluate_live_task(root: Path, row: dict, args: argparse.Namespace) -> dict[str, Any]:
    """Build one task's graph once and score R1 (every budget), trace links and I1 on it.

    Args:
        root: Evaluation root holding ``data/``.
        row: Live manifest task.
        args: Parsed command line.
    """
    from vgar.graph.layer_config import layer_summary

    started = time.perf_counter()
    patch = (root / row["gold_patch_path"]).read_text(encoding="utf-8")
    if runner.sha256(patch) != row["patch_hash"] or runner.sha256(row["problem_statement"]) != row["query_hash"]:
        raise ValueError("Manifest patch/query hash mismatch")
    sources, provenance = read_repository_sources(row, root / "data" / "repositories", network=not args.offline)
    tree = root / "data" / "repositories" / "trees" / (runner.key_of(row) + TREE_SUFFIX)
    extract_python_tree(provenance["cache_path"], row["repo"], row["base_commit"], tree, include_scip_inputs=True)
    layers = served_layers(args)
    builder_hash = code_hash(ROOT)
    document, graph_meta = runner.load_or_build_graph(root, row, tree, rebuild=False, builder_hash=builder_hash,
                                                      cache=False, layers=layers)
    prune_layer_runs(layers)   # SCIP/LSP run folders (index.scip, ~20 MB each) would pile up over 500 tasks
    corpus = CorpusIndex(sources)
    nodes = {node["id"]: node for node in document["nodes"]}
    metrics, result = {}, None
    for budget in args.budgets:
        # Every ranking is computed before the gold patch is parsed.
        outputs = variant_outputs(document, tree, row["problem_statement"], include=make_include(corpus),
                                  count_tokens=bytes_div4_counter, counter_label=FALLBACK_COUNTER_LABEL,
                                  budget_tokens=budget, arms=(ARM,), sources=sources)
        context = outputs[ARM].pop("context")
        scored = evaluate_graph_task(dict(row, patch=patch), sources, corpus, nodes, outputs, budget_tokens=budget,
                                     counter=bytes_div4_counter, counter_label=FALLBACK_COUNTER_LABEL, frontier=True)
        arm = scored["arms"][ARM]
        arm["metrics"].update(native_context_metrics(context, scored["gold"], corpus))
        arm["metrics"].update(component_metrics(document, [r["path"] for r in arm["ranked"]],
                                                gold_files=scored["gold"]["gold_files"]))
        metrics[str(budget)] = arm["metrics"]
        result = result or scored
    record = _base_record(row, builder_hash) | {
        "status": "SUCCEEDED", "graph": {k: graph_meta[k] for k in ("build_seconds", "nodes", "edges", "graph_version")},
        "source_file_count": provenance["source_file_count"], "layer_status": layer_summary(document, layers),
        "tools": {"resolver_report": graph_meta.get("resolver_report"),
                  "tsg": (graph_meta.get("statistics") or {}).get("tsg")},
        "gold": result["gold"],
        "ranked": result["arms"][ARM]["ranked"][:100], "metrics": metrics}
    try:
        overlay = TaskOverlayBuilder(document).build(row["instance_id"], row["problem_statement"])
        record["trace"] = asdict(score_task(document, overlay, row["changed_source_files"]))
    except Exception as error:  # noqa: BLE001 - a trace failure keeps the R1 numbers
        record["trace_error"] = f"{type(error).__name__}: {error}"
    impact_row = {"patch": patch, "test_patch": (root / row["test_patch_path"]).read_text(encoding="utf-8"),
                  "FAIL_TO_PASS": row["fail_to_pass"]}
    record["i1"] = impact_on_document(row["instance_id"], document, tree, _source_roots(row["changed_source_files"]),
                                      impact_row)
    record["duration_seconds"] = time.perf_counter() - started
    return record


def child_argv(argv: list[str], instance_id: str) -> list[str]:
    """Command of the child process for one task: this script, same options, plus ``--task``."""
    return [sys.executable, str(Path(__file__).resolve()), *argv, "--task", instance_id]


def run_child(argv: list[str], timeout: float) -> tuple[int, str | None, float, float]:
    """Run one child; kill its whole process group past ``timeout``.

    Returns:
        Exit code (negative signal when killed), kill reason or ``None``, wall seconds, peak RSS in MB
        (largest single process among the child and the descendants it waited for, not a sum).
    """
    _become_subreaper()
    proc = subprocess.Popen(argv, start_new_session=True)
    started, reason = time.monotonic(), None
    try:
        while True:
            pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                break
            if time.monotonic() - started > timeout:
                os.killpg(proc.pid, signal.SIGKILL)   # a plain kill leaves the child's own children running
                reason = "TimeoutExpired"
                _, status, usage = os.wait4(proc.pid, 0)
                break
            time.sleep(0.5)
    except BaseException:   # Ctrl-C, SIGTERM/SIGHUP (via _terminate): never leave the task running behind us
        os.killpg(proc.pid, signal.SIGKILL)
        _, status, _ = os.wait4(proc.pid, 0)
        proc.returncode = os.waitstatus_to_exitcode(status)
        _kill_orphans()
        raise
    proc.returncode = os.waitstatus_to_exitcode(status)   # reaped by wait4: keep Popen from waiting again
    _kill_orphans()
    return proc.returncode, reason, time.monotonic() - started, usage.ru_maxrss / 1024


def _become_subreaper() -> None:
    """Adopt orphaned descendants: scip-python and pyright start their own session, out of the child's group."""
    import ctypes

    ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)


def _kill_orphans() -> None:
    """Kill and reap every process adopted after the task child ended (none when the task finished cleanly)."""
    me = str(os.getpid())
    for _ in range(10):   # killing one may orphan its own children onto us again
        adopted = []
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                fields = stat.read_text().rsplit(")", 1)[1].split()
            except OSError:
                continue
            if fields[1] == me:
                adopted.append(int(stat.parent.name))
        for pid in adopted:
            try:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            except (ProcessLookupError, ChildProcessError):
                pass
        if not adopted:
            return


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(argv)
    root = args.root.resolve()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    require_live(manifest)
    for task in manifest["tasks"]:
        validate_task(task)
    tasks = manifest["tasks"]
    tasks_dir = args.out / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    builder_hash = code_hash(ROOT)
    if args.task:
        row = next(task for task in tasks if task["instance_id"] == args.task)
        try:
            record = evaluate_live_task(root, row, args)
        except Exception as error:  # noqa: BLE001 - every task stays in the denominator with its reason
            record = _base_record(row, builder_hash) | {"status": "FAILED", "error_class": type(error).__name__,
                                                        "error": str(error)}
        runner.write_json(tasks_dir / f"{row['instance_id']}.json", record)
        return 0
    if args.only:
        wanted = set(args.only.read_text(encoding="utf-8").split())
        tasks = [task for task in tasks if task["instance_id"] in wanted]
    for number in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if number is not None:
            signal.signal(number, _terminate)
    counts = {"SUCCEEDED": 0, "FAILED": 0}
    for number, row in enumerate(tasks, 1):
        artifact = tasks_dir / f"{row['instance_id']}.json"
        if artifact.exists():
            if not args.resume:
                raise SystemExit(f"{artifact} exists; pass --resume")
            counts[json.loads(artifact.read_text(encoding="utf-8")).get("status", "FAILED")] += 1
            continue
        prune_task(root, row)   # a tree left by a killed run may hold a temporary pyrightconfig.json
        code, reason, wall, peak = run_child(child_argv(argv, row["instance_id"]), args.task_timeout)
        if artifact.exists():
            record = json.loads(artifact.read_text(encoding="utf-8"))
        else:
            record = _base_record(row, builder_hash) | {"status": "FAILED", "error_class": reason or f"ChildExit:{code}",
                                                        "error": f"child left no result (exit {code})"}
        record.update(wall_seconds=wall, peak_rss_mb=peak)
        runner.write_json(artifact, record)
        counts[record["status"]] += 1
        print(f"[{number}/{len(tasks)}] {row['instance_id']}: {record['status']} {wall:.0f}s {peak:.0f}MB", flush=True)
        if args.prune:
            prune_task(root, row)
    runner.write_json(args.out / f"summary_run_{args.manifest.stem}.json", {
        "counts": counts, "builder_hash": builder_hash, "manifest": str(args.manifest),
        "manifest_hash": runner.sha256(args.manifest.read_bytes()), "budgets": list(args.budgets), "argv": argv})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
