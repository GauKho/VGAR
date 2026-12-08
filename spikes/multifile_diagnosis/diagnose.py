"""Spike: where the missed gold files of multi-file tasks sit on the code graph.

For each task of the 28-task dev manifest (tasks with at least two changed source
files) this reads the graph cached by ``run_r1_ablation.py --cache-graphs``, runs
the frozen ``task_trace`` arm exactly as ``evaluate_task`` does, and writes one
row per gold file other than **G1** (the best-ranked gold file). A row records:

- whether the file is a candidate and its file rank in the *full* candidate list;
- the shortest undirected graph distance from G1 and from the task anchors, with
  the relation names of that path (``max_hops`` 3 by default);
- whether the file shares a component or a directory with G1.

The spike must run from the same source tree the graph cache was built from
(``~/vgar-mf`` for the cached run), because the cache key includes
``source_fingerprint(tree)``. A missing or mismatched cache entry stops the run
with the identity of every missing key; it never rebuilds a graph.

Nothing is printed to stdout: the summary goes to stderr through the module
logger and the rows go to the JSON file.

Usage:
    PYTHONPATH=src python spikes/multifile_diagnosis/diagnose.py \
        <root> <manifest> <out.json> [--budget-tokens 12000] [--max-hops 3]
"""
from __future__ import annotations

import argparse
import gc
import json
import logging
import sys
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_BUDGET_TOKENS = 12000
DEFAULT_MAX_HOPS = 3


def shortest_hops(adjacency: Mapping[str, Iterable[tuple[str, float, str]]], sources: set[str],
                  targets: set[str], max_hops: int = 3) -> tuple[int, tuple[str, ...]] | None:
    """Fewest hops from any source node to any target node, and the relations of one such path.

    Breadth-first over ``adjacency``, which already holds both directions of every
    edge, so the distance is undirected. The walk stops at the first target it
    meets; relations are the edge names of that path, in order.

    Args:
        adjacency: Neighbours of each node id as ``(target, confidence, relation)``.
        sources: Node ids to start from.
        targets: Node ids to reach.
        max_hops: Largest distance to report; a farther target counts as unreached.

    Returns:
        ``(hops, relations)``, ``(0, ())`` when the two sets intersect, or ``None``.
    """
    start, goal = set(sources), set(targets)
    if not start or not goal:
        return None
    if start & goal:
        return (0, ())
    seen = set(start)
    frontier = deque((node_id, ()) for node_id in sorted(start))
    for hops in range(1, max_hops + 1):
        next_frontier: deque[tuple[str, tuple[str, ...]]] = deque()
        while frontier:
            node_id, relations = frontier.popleft()
            for target, _confidence, relation in adjacency.get(node_id, ()):
                if target in seen:
                    continue
                path = relations + (relation,)
                if target in goal:
                    return (hops, path)
                seen.add(target)
                next_frontier.append((target, path))
        frontier = next_frontier
        if not frontier:
            break
    return None


def _directory(path: str) -> str:
    return PurePosixPath(path).parent.as_posix()


def rows_for(gold: Iterable[str], file_rank: Mapping[str, int], adjacency: Mapping[str, Iterable[tuple[str, float, str]]],
             node_path: Mapping[str, str], anchors: Iterable[str], *, instance_id: str = "",
             components: Mapping[str, Iterable[str]] | None = None,
             max_hops: int = DEFAULT_MAX_HOPS) -> list[dict[str, Any]]:
    """Diagnostic rows of one task, one per gold file other than G1; pure, no disk access.

    Args:
        gold: Gold files of the task (relative POSIX paths).
        file_rank: Best 1-based file rank of each candidate path in the full candidate list.
        adjacency: Retriever adjacency, both edge directions present.
        node_path: Path of every graph node id.
        anchors: Node ids of the task anchors.
        instance_id: Task id recorded in every row.
        components: Component ids that contain each path (``Component.properties.files``).
        max_hops: Largest distance reported as a hop count.

    Returns:
        One dict per gold file except G1, with the keys of the diagnosis table.
        When no gold file is a candidate, G1 is ``None`` and every gold file gets a row.
    """
    nodes_of: dict[str, set[str]] = defaultdict(set)
    for node_id, path in node_path.items():
        nodes_of[path].add(node_id)
    gold = list(gold)
    ranked = [name for name in gold if name in file_rank]
    g1 = min(ranked, key=lambda name: (file_rank[name], name)) if ranked else None
    anchor_ids = set(anchors)
    component_sets = {path: set(ids) for path, ids in (components or {}).items()}
    rows: list[dict[str, Any]] = []
    for gold_file in gold:
        if gold_file == g1:
            continue
        from_g1 = from_anchors = None
        same_component = same_dir = False
        if g1 is not None:
            from_g1 = shortest_hops(adjacency, nodes_of.get(g1, set()), nodes_of.get(gold_file, set()), max_hops)
            same_component = bool(component_sets.get(g1, set()) & component_sets.get(gold_file, set()))
            same_dir = _directory(g1) == _directory(gold_file)
        if anchor_ids:
            from_anchors = shortest_hops(adjacency, anchor_ids, nodes_of.get(gold_file, set()), max_hops)
        rank = file_rank.get(gold_file)
        rows.append({
            "instance_id": instance_id,
            "gold_file": gold_file,
            "g1_file": g1,
            "candidate_file_rank": rank,
            "top100": rank is not None and rank <= 100,
            "hops_from_g1": from_g1[0] if from_g1 else None,
            "relations_from_g1": list(from_g1[1]) if from_g1 else [],
            "hops_from_anchors": from_anchors[0] if from_anchors else None,
            "relations_from_anchors": list(from_anchors[1]) if from_anchors else [],
            "same_component": same_component,
            "same_dir": same_dir,
        })
    return rows


def _bootstrap_paths() -> Path:
    """Put ``src``, ``ablation_matrix`` and ``scripts`` on ``sys.path``; returns the repository root."""
    root = Path(__file__).resolve().parents[2]
    for entry in (root / "src", root / "ablation_matrix", root / "scripts"):
        if str(entry) not in sys.path:
            sys.path.insert(0, str(entry))
    return root


def _tree_of(root: Path, row: dict[str, Any]) -> Path:
    return root / "data" / "repositories" / "trees" / f"{row['repo'].replace('/', '__')}-{row['base_commit']}"


def _ensure_tree(root: Path, row: dict[str, Any]) -> Path:
    """Extract the task's source tree (idempotent) without touching the graph cache."""
    from vgar.evaluation.retrieval.graph_arm import extract_python_tree

    tree = _tree_of(root, row)
    if (tree / ".vgar_tree.json").exists():
        return tree
    archive = (root / "data" / "repositories" / "archives"
               / f"{row['repo'].replace('/', '__')}-{row['base_commit']}.tar.gz")
    if not archive.exists():
        raise FileNotFoundError(f"source archive missing (run once with network): {archive}")
    extract_python_tree(archive, row["repo"], row["base_commit"], tree)
    return tree


def cache_identity(tree: Path, row: dict[str, Any], builder_hash: str, layers: Any) -> str:
    """Cache file stem of one task's graph, computed exactly as ``load_or_build_graph`` does.

    Args:
        tree: Extracted source tree of the task.
        row: Gold manifest task.
        builder_hash: Fingerprint of the vgar source tree.
        layers: ``LayerConfigs`` of the run (all off for the freeze configuration).
    """
    from run_graph_retrieval import sha256

    from vgar.evaluation.retrieval.resolver_comparison import resolver_cache_key
    from vgar.graph.layer_config import layer_profile
    from vgar.graph.scip_profile import auxiliary_fingerprint
    from vgar.graph.scip_resolver import current_fingerprint

    profile: dict[str, Any] = {"resolver": "static"}
    configured = layer_profile(layers)
    if configured is not None:
        profile = dict(profile, layers=configured)
    source_digest = sha256(json.dumps(current_fingerprint(tree), sort_keys=True))
    auxiliary_digest = sha256(json.dumps(auxiliary_fingerprint(tree), sort_keys=True))
    return resolver_cache_key(row["repo"], row["base_commit"], source_digest, builder_hash,
                              dict(profile, auxiliary_digest=auxiliary_digest))


def missing_cache_keys(root: Path, tasks: Iterable[dict[str, Any]], builder_hash: str, layers: Any) -> list[str]:
    """Cache identities that are absent under ``<root>/data/graphs``; never builds a graph.

    Args:
        root: Evaluation root holding ``data/``.
        tasks: Gold manifest tasks.
        builder_hash: Fingerprint of the vgar source tree.
        layers: ``LayerConfigs`` of the run.
    """
    missing = []
    for row in tasks:
        identity = cache_identity(_ensure_tree(root, row), row, builder_hash, layers)
        graph = root / "data" / "graphs" / f"{identity}.json"
        if not graph.exists() or not graph.with_suffix(".meta.json").exists():
            missing.append(f"{row['instance_id']} {identity}")
    return missing


def diagnose_task(root: Path, row: dict[str, Any], *, builder_hash: str, layers: Any = None,
                  budget_tokens: int = DEFAULT_BUDGET_TOKENS,
                  max_hops: int = DEFAULT_MAX_HOPS) -> list[dict[str, Any]]:
    """Build one task's graph pipeline from cache and return its diagnostic rows.

    The build steps mirror ``evaluate_task`` (``ablation_matrix/run_r1_ablation.py``):
    the same ``include``, ``sources``, counter and arm flags, so the candidate
    list equals the baseline run's. A cache miss is an error, never a rebuild.

    Args:
        root: Evaluation root holding ``data/``.
        row: Gold manifest task.
        builder_hash: Fingerprint of the vgar source tree.
        layers: ``LayerConfigs`` of the run (``None`` means all layers off).
        budget_tokens: Context budget of the arm run.
        max_hops: Largest graph distance reported as a hop count.

    Raises:
        RuntimeError: The task's graph is not in the cache (the key is in the message).
    """
    _bootstrap_paths()
    import retrieval_variants as variants
    import run_graph_retrieval as runner

    from vgar.evaluation.retrieval.dataset import read_repository_sources
    from vgar.evaluation.retrieval.gold_labels import extract_gold
    from vgar.evaluation.retrieval.scoring import (
        FALLBACK_COUNTER_LABEL,
        CorpusIndex,
        bytes_div4_counter,
        make_include,
    )
    from vgar.graph.retrieval import GraphContextRetriever

    patch = (root / row["gold_patch_path"]).read_text(encoding="utf-8")
    if runner.sha256(patch) != row["patch_hash"] or runner.sha256(row["problem_statement"]) != row["query_hash"]:
        raise ValueError("Manifest patch/query hash mismatch")
    tree = _ensure_tree(root, row)
    identity = cache_identity(tree, row, builder_hash, layers)
    graph_path = root / "data" / "graphs" / f"{identity}.json"
    if not graph_path.exists() or not graph_path.with_suffix(".meta.json").exists():
        raise RuntimeError(f"graph cache missing for {row['instance_id']}: {identity}")
    sources, _provenance = read_repository_sources(row, root / "data" / "repositories", network=False)
    document, _meta = runner.load_or_build_graph(root, row, tree, rebuild=False, builder_hash=builder_hash,
                                                 cache=False, layers=layers)
    corpus = CorpusIndex(sources)
    include = make_include(corpus)
    # ``variant_outputs`` deep-copies the graph for its retriever anyway; capturing that instance avoids a
    # second multi-GB copy on sympy-sized graphs. The capture is removed before anything else runs.
    built: list[GraphContextRetriever] = []

    class _Capture(GraphContextRetriever):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            built.append(self)

    original = variants.GraphContextRetriever
    variants.GraphContextRetriever = _Capture
    try:
        outputs = variants.variant_outputs(document, tree, row["problem_statement"], include=include,
                                           count_tokens=bytes_div4_counter, counter_label=FALLBACK_COUNTER_LABEL,
                                           budget_tokens=budget_tokens, arms=("task_trace",), sources=sources)
    finally:
        variants.GraphContextRetriever = original
    if len(built) != 1:
        raise RuntimeError(f"expected one task_trace retriever, built {len(built)}")
    retriever = built[0]
    candidates = outputs["task_trace"]["candidates"]
    anchors = {anchor["node_id"] for anchor in outputs["task_trace"]["anchors"]}
    file_rank: dict[str, int] = {}
    for rank, candidate in enumerate(candidates, 1):
        file_rank.setdefault(candidate["path"], rank)
    node_path = {node["id"]: node["path"] for node in document["nodes"] if node.get("path")}
    components: dict[str, set[str]] = defaultdict(set)
    for node in document["nodes"]:
        if node["type"] == "Component":
            for path in node["properties"].get("files", []):
                components[path].add(node["id"])
    gold = extract_gold(patch, sources)["gold_files"]
    adjacency = retriever.adjacency
    del outputs, candidates, retriever, document, sources, corpus, include
    built.clear()
    gc.collect()
    return rows_for(gold, file_rank, adjacency, node_path, anchors, instance_id=row["instance_id"],
                    components=components, max_hops=max_hops)


def _distribution(rows: list[dict[str, Any]], key: str, max_hops: int) -> dict[str, int]:
    counts = {str(value): 0 for value in range(max_hops + 1)} | {"unreached": 0}
    for row in rows:
        value = row[key]
        counts["unreached" if value is None else str(value)] += 1
    return counts


def _summary(rows: list[dict[str, Any]], max_hops: int = DEFAULT_MAX_HOPS) -> dict[str, Any]:
    one_step: dict[str, int] = defaultdict(int)
    all_relations: dict[str, int] = defaultdict(int)
    for row in rows:
        for relation in row["relations_from_g1"]:
            all_relations[relation] += 1
        if row["hops_from_g1"] == 1 and row["relations_from_g1"]:
            one_step[row["relations_from_g1"][0]] += 1
    # A row without G1 has ``hops_from_g1=None`` by design; it is not "unreached from G1", so it gets its
    # own bucket instead of inflating the ``unreached`` count.
    with_g1 = [row for row in rows if row["g1_file"] is not None]
    hops_from_g1 = _distribution(with_g1, "hops_from_g1", max_hops)
    hops_from_g1["no_g1"] = len(rows) - len(with_g1)
    return {
        "tasks": len({row["instance_id"] for row in rows}),
        "rows": len(rows),
        "tasks_without_g1": len({row["instance_id"] for row in rows if row["g1_file"] is None}),
        "candidates": sum(row["candidate_file_rank"] is not None for row in rows),
        "top100": sum(bool(row["top100"]) for row in rows),
        "hops_from_g1": hops_from_g1,
        "hops_from_anchors": _distribution(rows, "hops_from_anchors", max_hops),
        "same_component": sum(bool(row["same_component"]) for row in rows),
        "same_dir": sum(bool(row["same_dir"]) for row in rows),
        "one_step_relations_from_g1": dict(sorted(one_step.items(), key=lambda item: (-item[1], item[0]))),
        "all_relations_from_g1": dict(sorted(all_relations.items(), key=lambda item: (-item[1], item[0]))),
    }


def _log_summary(summary: dict[str, Any]) -> None:
    logger.info("tasks with rows=%d/%d rows=%d tasks_without_g1=%d", summary["tasks"], summary["manifest_tasks"],
                summary["rows"], summary["tasks_without_g1"])
    logger.info("missed gold files: candidates=%d top100=%d not_candidates=%d", summary["candidates"],
                summary["top100"], summary["rows"] - summary["candidates"])
    for key in ("hops_from_g1", "hops_from_anchors"):
        logger.info("%s: %s", key, " ".join(f"{name}={value}" for name, value in summary[key].items()))
    logger.info("same_component=%d same_dir=%d", summary["same_component"], summary["same_dir"])
    logger.info("one-step relations from G1: %s", summary["one_step_relations_from_g1"])
    logger.info("all relations from G1: %s", summary["all_relations_from_g1"])


def _ablation_args(root: Path, manifest: Path, out_json: Path) -> argparse.Namespace:
    """The R1 runner's own command line (defaults: no layers, no history), for identical builds."""
    import run_r1_ablation

    return run_r1_ablation.parse_args([str(root), str(manifest), "--out", str(out_json.parent),
                                       "--allow-fallback-counter"])


def main(root: str | Path, manifest: str | Path, out_json: str | Path, *, budget_tokens: int = DEFAULT_BUDGET_TOKENS,
         max_hops: int = DEFAULT_MAX_HOPS) -> int:
    """Diagnose every task of the manifest, write ``out_json`` and log the summary to stderr.

    Args:
        root: Evaluation root holding ``data/`` (e.g. ``~/rtmf``).
        manifest: Gold manifest of the 28-task dev split.
        out_json: File that receives the list of diagnostic rows.
        budget_tokens: Context budget of the arm run.
        max_hops: Largest graph distance reported as a hop count.

    Raises:
        SystemExit: The graph cache does not cover every task; the message lists the missing keys.
    """
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
    repo_root = _bootstrap_paths()
    import run_graph_retrieval as runner

    from vgar.evaluation.retrieval.dataset import require_split, validate_task

    root, manifest, out_json = Path(root).resolve(), Path(manifest), Path(out_json)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for task in data["tasks"]:
        validate_task(task)
    require_split(data, allowed=("dev",), protocol="r1")
    args = _ablation_args(root, manifest, out_json)
    import run_r1_ablation

    layers = run_r1_ablation.run_layers(args)
    builder_hash = runner.source_fingerprint(repo_root)["digest"]
    tasks = data["tasks"]
    missing = missing_cache_keys(root, tasks, builder_hash, layers)
    if missing:
        raise SystemExit("BLOCKED: graph cache does not cover every task (not rebuilding).\n"
                         + "\n".join(missing))
    rows: list[dict[str, Any]] = []
    for number, row in enumerate(tasks, 1):
        task_rows = diagnose_task(root, row, builder_hash=builder_hash, layers=layers,
                                  budget_tokens=budget_tokens, max_hops=max_hops)
        logger.info("[%d/%d] %s: %d row(s)", number, len(tasks), row["instance_id"], len(task_rows))
        if not task_rows:
            logger.warning("[%d/%d] %s: no gold file other than G1", number, len(tasks), row["instance_id"])
        rows.extend(task_rows)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = _summary(rows, max_hops) | {"manifest_tasks": len(tasks)}
    _log_summary(summary)
    logger.info("wrote %s", out_json)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", type=Path, help="evaluation root holding data/ (e.g. ~/rtmf)")
    parser.add_argument("manifest", type=Path, help="gold manifest (dev split)")
    parser.add_argument("out_json", type=Path, help="file that receives the diagnostic rows")
    parser.add_argument("--budget-tokens", type=int, default=DEFAULT_BUDGET_TOKENS)
    parser.add_argument("--max-hops", type=int, default=DEFAULT_MAX_HOPS)
    _args = parser.parse_args()
    raise SystemExit(main(_args.root, _args.manifest, _args.out_json,
                          budget_tokens=_args.budget_tokens, max_hops=_args.max_hops))
