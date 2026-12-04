"""Impact and test selection reach related tests (spec 2026-12-03-impact-reaches-tests-design.md)."""
from __future__ import annotations

import pytest

from vgar.graph.builder import PythonGraphBuilder
from vgar.graph.impact import analyze_patch_impact
from vgar.graph.test_selection import named_test_files, select_related_tests
from vgar.graph.test_selection import tests_named_for as named_tests
from vgar.repair.patch import PatchPolicy

SOURCES = {
    "lib/box.py": "class Box:\n    def integrate(self):\n        return 1\n\n\ndef run(obj):\n    return obj.integrate()\n",
    "lib/perm.py": "class Perm:\n    def __new__(cls, n):\n        return object.__new__(cls)\n",
    # Reaches Box.integrate only through run -> MAY_CALL; reaches Perm only through its constructor.
    "tests/test_runner.py": "from lib.box import Box, run\nfrom lib.perm import Perm\n\n\ndef test_run():\n"
                            "    assert run(Box()) == 1\n\n\ndef test_make():\n    assert Perm(3)\n",
    # Named after lib/box.py: one test calls nothing of box, one mentions the changed name.
    "tests/test_box.py": "def test_alpha_unrelated():\n    assert True\n\n\ndef test_zeta_mentions(helper):\n"
                         "    helper.integrate()\n",
    "tests/test_other.py": "def test_elsewhere():\n    assert True\n",
}
BOX_DIFF = "--- a/lib/box.py\n+++ b/lib/box.py\n@@ -3 +3 @@\n-        return 1\n+        return 2\n"
PERM_DIFF = ("--- a/lib/perm.py\n+++ b/lib/perm.py\n@@ -3 +3 @@\n-        return object.__new__(cls)\n"
             "+        return object.__new__(cls)  # changed\n")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for relative, content in SOURCES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root, PythonGraphBuilder(repo_key="t/reach", repository_revision="v1").build(root)


def _impact(repo, diff, **limits):
    root, document = repo
    return analyze_patch_impact(diff, document, root, patch_policy=PatchPolicy(("lib/box.py", "lib/perm.py"), ()),
                                **limits)


def _relations(report) -> dict[str, str]:
    return {item.qualified_name: item.relation for item in report.impacted.items}


def _id(document, qualified_name):
    return next(n["id"] for n in document["nodes"] if n["qualified_name"] == qualified_name)


# ---- shared name rule ------------------------------------------------------------------------------------------------

def test_named_test_files_follow_pytest_convention():
    assert named_test_files(["lib/box.py", "src/a/core.py"]) == {"test_box.py", "box_test.py", "test_core.py",
                                                                 "core_test.py"}


def test_tests_named_for_orders_mentions_first(repo):
    _, document = repo
    named = named_tests(document, ["lib/box.py"], ["integrate"])
    assert [document_name(document, i) for i in named] == ["tests.test_box.test_zeta_mentions",
                                                           "tests.test_box.test_alpha_unrelated"]
    assert [document_name(document, i) for i in named_tests(document, ["lib/box.py"])] == [
        "tests.test_box.test_alpha_unrelated", "tests.test_box.test_zeta_mentions"]  # no names: path, qualified_name order


def document_name(document, node_id):
    return next(n["qualified_name"] for n in document["nodes"] if n["id"] == node_id)


# ---- compute_impact --------------------------------------------------------------------------------------------------

def test_impact_follows_may_call_to_test(repo):
    relations = _relations(_impact(repo, BOX_DIFF))
    assert relations["lib.box.run"] == "MAY_CALL"
    assert relations["tests.test_runner.test_run"] == "CALLS"


def test_impact_constructor_seed_reaches_class_callers(repo):
    relations = _relations(_impact(repo, PERM_DIFF))
    assert relations["tests.test_runner.test_make"] == "CALLS"


def test_impact_adds_named_tests(repo):
    report = _impact(repo, BOX_DIFF)
    relations = _relations(report)
    assert relations["tests.test_box.test_alpha_unrelated"] == "NAMED_TEST"
    assert "tests.test_other.test_elsewhere" not in relations
    named = next(i for i in report.impacted.items if i.qualified_name == "tests.test_box.test_alpha_unrelated")
    assert named.hops == 1 and named.via == _id(repo[1], "lib.box")
    assert {"MAY_CALL", "NAMED_TEST"} <= set(report.impacted.traversed)


def test_impact_call_relation_wins_over_name(repo):
    relations = _relations(_impact(repo, BOX_DIFF))
    # test_zeta_mentions calls helper.integrate(): a MAY_CALL to the changed method, so it is a caller, not a name match.
    assert relations["tests.test_box.test_zeta_mentions"] == "MAY_CALL"
    assert list(relations).count("tests.test_box.test_zeta_mentions") == 1


def test_impact_named_tests_cut_first_under_max_nodes(repo):
    full = _impact(repo, BOX_DIFF)
    called = [i.qualified_name for i in full.impacted.items if i.relation != "NAMED_TEST"]
    cut = _impact(repo, BOX_DIFF, max_nodes=len(called))
    assert [i.qualified_name for i in cut.impacted.items] == called
    assert cut.impacted.status == "PARTIAL"


# ---- select_related_tests --------------------------------------------------------------------------------------------

def test_selection_follows_may_call(repo):
    _, document = repo
    selected = select_related_tests(document, [_id(document, "lib.box.Box.integrate")])
    assert "tests/test_runner.py::test_run" in selected["tests"]


def test_selection_constructor_symbol(repo):
    _, document = repo
    selected = select_related_tests(document, [_id(document, "lib.perm.Perm.__new__")])
    assert "tests/test_runner.py::test_make" in selected["tests"]


def test_selection_naming_convention_reason(repo):
    _, document = repo
    selected = select_related_tests(document, [_id(document, "lib.box.Box.integrate")], changed_paths=["lib/box.py"])
    by_selector = {c["selector"]: c for c in selected["candidates"]}
    unrelated = by_selector["tests/test_box.py::test_alpha_unrelated"]
    assert (unrelated["reason"], unrelated["distance"], unrelated["confidence"]) == ("naming_convention", 1, 0.3)
    assert by_selector["tests/test_box.py::test_zeta_mentions"]["reason"] != "naming_convention"
    assert "tests/test_other.py::test_elsewhere" not in by_selector


def test_selection_changed_test_file_is_not_name_matched(repo):
    _, document = repo
    selected = select_related_tests(document, [], changed_paths=["tests/test_box.py"])
    assert {c["reason"] for c in selected["candidates"]} == {"changed_test"}
