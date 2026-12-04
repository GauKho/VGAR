# Impact reaches tests (hướng B) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native, chosen by the user). Steps use checkbox (`- [ ]`) syntax.

**Goal:** `compute_impact` and `select_related_tests` follow MAY_CALL, map constructor seeds to class callers, and add tests named after changed files with their own relation/reason.

**Architecture:** Read-side only: no builder, schema or graph-hash change. One shared filename rule in `graph/test_selection.py`, used by both consumers and by I1's `diff_only_tests`.

**Tech Stack:** Python 3.11, pytest.

**Spec:** `docs/superpowers/specs/2026-12-03-impact-reaches-tests-design.md`

## Global Constraints
- No new graph edges; graph documents and hashes unchanged.
- No new flags; `min_confidence`, `max_hops`, `max_nodes`, `limit` semantics unchanged except MAY_CALL ignores `min_confidence`.
- New impact relations: `MAY_CALL`, `NAMED_TEST`. New selection reason: `naming_convention` (confidence 0.5 if the test mentions a changed symbol name, else 0.3, distance 1).
- I1 "diff-only" column must not change.

## Review Focus
- A test reached by both a call and the name rule appears once, with the call relation.
- Named tests never displace call-reached nodes under `max_nodes` / `limit`.
- A changed test file (`tests/test_app.py`) does not name-match itself into `test_test_app.py`.
- MAY_CALL fan-out on common method names can grow the region (watch I1 median nodes, PARTIAL count).
- Constructor rule applies only to `__init__` / `__new__` seeds whose parent is a Class.

---

### Task 1: shared name rule
**Files:** Modify `src/vgar/graph/test_selection.py`, `src/vgar/evaluation/gold_impact.py`; Test `tests/test_test_selection.py`.
**Produces:** `named_test_files(changed_paths: Iterable[str]) -> set[str]` (file names `test_<stem>.py`, `<stem>_test.py`); `tests_named_for(document: dict, changed_paths: Iterable[str], changed_names: Iterable[str] = ()) -> list[str]` (Test node ids, mention-first, then `(path, qualified_name)`).
- [ ] Test `test_tests_named_for_orders_mentions_first` fails, then passes. `diff_only_tests` uses `named_test_files`; `tests/test_gold_impact.py` stays green.

### Task 2: compute_impact
**Files:** Modify `src/vgar/graph/impact.py`, `src/vgar/contracts/impact.py`, `docs/impact_report_schema.md`; Test `tests/test_impact_reaches_tests.py`.
**Consumes:** `tests_named_for`.
- [ ] Tests (fail first): `test_impact_follows_may_call_to_test`, `test_impact_constructor_seed_reaches_class_callers`, `test_impact_adds_named_tests`, `test_impact_call_relation_wins_over_name`, `test_impact_named_tests_cut_first_under_max_nodes`.
- [ ] Implement; `tests/test_impact*.py` green.

### Task 3: select_related_tests
**Files:** Modify `src/vgar/graph/test_selection.py`, `docs/context_payload_contract.md`; Test `tests/test_impact_reaches_tests.py`.
- [ ] Tests (fail first): `test_selection_follows_may_call`, `test_selection_constructor_symbol`, `test_selection_naming_convention_reason`.
- [ ] Implement; full suite green (known pre-existing failures listed by name).
