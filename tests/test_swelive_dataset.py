"""SWE-bench-Live stage manifests (spec 2026-12-06): parquet pick, stage split, manifest rows, guard."""
from __future__ import annotations

import json

import pytest

from vgar.evaluation.retrieval.dataset import require_split
from vgar.evaluation.swelive import (
    LIVE_DATASET_ID,
    pick_parquet_files,
    require_live,
    select_stage,
    write_live_manifest,
)

SHA = "a" * 40
PROV = {"dataset_id": LIVE_DATASET_ID, "dataset_revision": "b" * 40, "downloads": []}


def _patch(*paths: str) -> str:
    return "".join(f"diff --git a/{p} b/{p}\n--- a/{p}\n+++ b/{p}\n@@ -1 +1 @@\n-x = 1\n+x = 2\n" for p in paths)


def _row(instance_id: str, *paths: str, repo: str = "o/a") -> dict:
    return {"instance_id": instance_id, "repo": repo, "base_commit": SHA, "problem_statement": f"issue {instance_id}",
            "patch": _patch(*paths), "test_patch": _patch("tests/test_x.py"),
            "FAIL_TO_PASS": json.dumps(["tests/test_x.py::test_y"]), "hints_text": "never read"}


ROWS = [_row("m1", "pkg/a.py", "pkg/b.py"), _row("s1", "pkg/a.py", repo="o/b"), _row("s2", "pkg/c.py"),
        _row("z", "tests/test_only.py")]


def test_pick_parquet_files_only_the_split():
    siblings = [{"rfilename": "data/verified-00000-of-00001.parquet"}, {"rfilename": "data/test-00000-of-00001.parquet"},
                {"rfilename": "data/202501-00000-of-00001.parquet"}, {"rfilename": "README.md"}]
    assert pick_parquet_files(siblings, "verified") == ["data/verified-00000-of-00001.parquet"]
    with pytest.raises(ValueError, match="README.md"):
        pick_parquet_files(siblings[3:], "verified")


def test_select_stage_one_and_two_partition_the_rows():
    assert [r["instance_id"] for r in select_stage(ROWS, {"s1", "z"}, 1)] == ["m1", "s1"]
    assert [r["instance_id"] for r in select_stage(ROWS, {"s1", "z"}, 2)] == ["s2", "z"]


def test_manifest_rows_and_files(tmp_path):
    path = write_live_manifest(tmp_path, ROWS[:2], provenance=PROV, stage=1, dev_repos={"o/a"})
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert manifest["dataset_id"] == LIVE_DATASET_ID and manifest["split"] == "live" and manifest["stage"] == 1
    assert manifest["query_policy"] == "problem_statement_only_no_hints_or_gold"
    first, second = manifest["tasks"]
    assert first["split"] == "live" and first["is_multi_file"] and first["n_source_files"] == 2
    assert first["changed_source_files"] == ["pkg/a.py", "pkg/b.py"] and first["stage"] == 1
    assert first["seen_in_dev"] and not second["seen_in_dev"]
    assert first["gold_patch_path"].startswith("data/gold/live_patches/")
    assert (tmp_path / first["gold_patch_path"]).read_text(encoding="utf-8") == ROWS[0]["patch"]
    assert (tmp_path / first["test_patch_path"]).read_text(encoding="utf-8") == ROWS[0]["test_patch"]
    assert first["fail_to_pass"] == ["tests/test_x.py::test_y"]
    assert "hints_text" not in first and "patch" not in first


def test_rewriting_a_different_manifest_is_refused(tmp_path):
    write_live_manifest(tmp_path, ROWS[:2], provenance=PROV, stage=1, dev_repos=set())
    write_live_manifest(tmp_path, ROWS[:2], provenance=PROV, stage=1, dev_repos=set())   # same content: fine
    with pytest.raises(ValueError, match="differs"):
        write_live_manifest(tmp_path, [ROWS[0], ROWS[2]], provenance=PROV, stage=1, dev_repos=set())


def test_require_live_accepts_live_and_verified_guard_refuses_it(tmp_path):
    live = json.loads(write_live_manifest(tmp_path, ROWS[:2], provenance=PROV, stage=1, dev_repos=set())
                      .read_text(encoding="utf-8"))
    require_live(live)
    with pytest.raises(ValueError):
        require_live(live | {"dataset_id": "SWE-bench/SWE-bench_Verified"})
    with pytest.raises(ValueError):
        require_live({**live, "tasks": [{**live["tasks"][0], "split": "dev"}]})
    with pytest.raises(ValueError):
        require_split(live, allowed=("dev",), protocol="r1")


def test_instance_id_may_hold_a_dot_but_not_a_path_escape():
    from vgar.evaluation.retrieval.dataset import validate_task

    row = _row("qubvel-org__segmentation_models.pytorch-1108")
    validate_task(row)                                    # repo name with a dot, as in SWE-bench-Live
    for bad in ("../x", "a..b", ".hidden", "a/b", ""):
        with pytest.raises(ValueError, match="instance ID"):
            validate_task(row | {"instance_id": bad})
