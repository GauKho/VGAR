"""SWE-bench-Live ``verified`` for the generalisation run (spec 2026-12-06): pinned rows, stage manifests, own guard.

Live manifests carry ``split = "live"``: the SWE-bench Verified split guard (``require_split``) refuses them and is not
changed; ``require_live`` is the guard of the Live runner.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from vgar.evaluation.retrieval.dataset import changed_source_files, download, validate_task
from vgar.evaluation.retrieval.evidence import sha256, write_json

logger = logging.getLogger(__name__)

LIVE_DATASET_ID = "SWE-bench-Live/SWE-bench-Live"
LIVE_HF_SPLIT = "verified"
LIVE_SPLIT = "live"
QUERY_POLICY = "problem_statement_only_no_hints_or_gold"


def pick_parquet_files(siblings: list[dict], hf_split: str) -> list[str]:
    """Parquet files of one split in a Hugging Face dataset listing.

    Args:
        siblings: ``siblings`` of the Hugging Face dataset API answer.
        hf_split: Split name, e.g. ``verified``.

    Raises:
        ValueError: No file of that split; the message lists every file.
    """
    pattern = re.compile(rf"data/{re.escape(hf_split)}-\d+-of-\d+\.parquet")
    names = [s["rfilename"] for s in siblings]
    picked = sorted(name for name in names if pattern.fullmatch(name))
    if not picked:
        raise ValueError(f"no parquet for split {hf_split!r}; files: {names}")
    return picked


def fetch_live_rows(root: Path, revision: str | None = None) -> tuple[list[dict], dict]:
    """Download the pinned ``verified`` parquet and read its rows.

    Args:
        root: Evaluation root; files go to ``root/data/downloads/swelive/<sha>/``.
        revision: Dataset commit SHA; the current one when ``None``.

    Raises:
        ValueError: Revision not a 40-character SHA, or the resolved revision differs from the one asked.
    """
    import urllib.request

    import pyarrow.parquet as parquet

    if revision is not None and not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Dataset revision must be 40-character SHA")
    url = f"https://huggingface.co/api/datasets/{LIVE_DATASET_ID}" + (f"/revision/{revision}" if revision else "")
    with urllib.request.urlopen(url, timeout=60) as response:
        metadata = json.load(response)
    resolved = metadata["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", resolved) or (revision and resolved != revision):
        raise ValueError("Dataset revision mismatch")
    snapshot = Path(root) / "data" / "downloads" / "swelive" / resolved
    rows, downloads = [], []
    for name in pick_parquet_files(metadata["siblings"], LIVE_HF_SPLIT):
        local = snapshot / Path(name).name
        if not local.exists():
            download(f"https://huggingface.co/datasets/{LIVE_DATASET_ID}/resolve/{resolved}/{name}", local,
                     max_bytes=500_000_000)
        downloads.append({"path": local.relative_to(root).as_posix(), "hash": sha256(local.read_bytes())})
        rows.extend(parquet.read_table(local).to_pylist())
    logger.info("read %d rows of %s@%s", len(rows), LIVE_DATASET_ID, resolved)
    return rows, {"dataset_id": LIVE_DATASET_ID, "dataset_revision": resolved, "downloads": downloads}


def select_stage(rows: list[dict], sample_ids: set[str], stage: int) -> list[dict]:
    """Stage 1: every multi-file task plus the single-file tasks of the sample; stage 2: every other task.

    Args:
        rows: Dataset rows.
        sample_ids: Instance ids of the earlier one-task-per-repo sample.
        stage: 1 or 2.
    """
    def first(row: dict) -> bool:
        files = len(changed_source_files(row["patch"]))
        return files >= 2 or (files == 1 and row["instance_id"] in sample_ids)

    if stage not in (1, 2):
        raise ValueError("stage must be 1 or 2")
    return sorted((row for row in rows if first(row) == (stage == 1)), key=lambda row: row["instance_id"])


def _list(value: Any) -> list[str]:
    return json.loads(value) if isinstance(value, str) else list(value)


def write_live_manifest(root: Path, rows: list[dict], *, provenance: dict, stage: int, dev_repos: set[str]) -> Path:
    """Write the gold and test patches and the locked stage manifest.

    Args:
        root: Evaluation root.
        rows: The stage's dataset rows.
        provenance: ``fetch_live_rows`` provenance.
        stage: Stage number.
        dev_repos: Repositories of the earlier dev set (``seen_in_dev``).

    Raises:
        ValueError: A manifest of the same name with other content exists.
    """
    root = Path(root)
    tasks = []
    for row in rows:
        validate_task(row)
        files = changed_source_files(row["patch"])
        paths = {}
        for key, folder in (("patch", "live_patches"), ("test_patch", "live_test_patches")):
            path = root / "data" / "gold" / folder / f"{row['instance_id']}.patch"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(row[key], encoding="utf-8", newline="\n")
            paths[key] = path.relative_to(root).as_posix()
        tasks.append({k: row[k] for k in ("instance_id", "repo", "base_commit", "problem_statement")} | {
            "query_hash": sha256(row["problem_statement"]), "patch_hash": sha256(row["patch"]),
            "gold_patch_path": paths["patch"], "test_patch_path": paths["test_patch"],
            "fail_to_pass": _list(row["FAIL_TO_PASS"]), "changed_source_files": files, "n_source_files": len(files),
            "is_multi_file": len(files) >= 2, "seen_in_dev": row["repo"] in dev_repos, "stage": stage,
            "split": LIVE_SPLIT})
    manifest = {"dataset_id": provenance["dataset_id"], "dataset_revision": provenance["dataset_revision"],
                "hf_split": LIVE_HF_SPLIT, "split": LIVE_SPLIT, "stage": stage, "query_policy": QUERY_POLICY,
                "downloads": provenance["downloads"], "tasks": tasks}
    destination = (root / "data" / "manifests" /
                   f"swelive-{provenance['dataset_revision'][:12]}-stage{stage}-{len(tasks)}.json")
    if destination.exists() and json.loads(destination.read_text(encoding="utf-8")) != manifest:
        raise ValueError(f"Existing locked manifest differs: {destination}")
    write_json(destination, manifest)
    return destination


def require_live(manifest: dict) -> None:
    """Guard of the Live runner: a SWE-bench-Live manifest whose every task is labelled ``live``.

    Args:
        manifest: Loaded manifest.

    Raises:
        ValueError: Another dataset, split or task label.
    """
    if manifest.get("dataset_id") != LIVE_DATASET_ID or manifest.get("split") != LIVE_SPLIT:
        raise ValueError(f"not a SWE-bench-Live manifest: {manifest.get('dataset_id')!r} / {manifest.get('split')!r}")
    for task in manifest.get("tasks", []):
        if task.get("split") != LIVE_SPLIT:
            raise ValueError(f"task {task.get('instance_id')} is labelled {task.get('split')!r}, not {LIVE_SPLIT!r}")
