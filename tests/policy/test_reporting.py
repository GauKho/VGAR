"""Regression cases for confusing valid handoff with error-free/correct localization."""
import json

from vgar_policy.reporting import assess, failure


def test_latest_file_only_after_tool_errors_is_partial_not_success():
    raw = {"status": "OK", "stop_reason": "TOOL_ERRORS", "metrics": {"tool_errors": 2},
        "finalization": {"outcome": "VALID_JSON"}, "warnings": [],
        "files": [{"path": "sample.py", "evidence_ids": ["E1"]}], "functions": []}
    saved = json.dumps(raw, sort_keys=True)
    report = assess(raw, "function")
    assert report["status"] == "PARTIAL"
    assert report["execution_status"] == "COMPLETED_WITH_TOOL_ERRORS"
    assert report["handoff_status"] == "VALID_FILES_ONLY"
    assert report["localization_status"] == "NOT_EVALUATED"
    assert not report["handoff_contract_met"] and report["fallback_required"]
    assert "FUNCTION_EVIDENCE_REQUIRED" in report["fallback_reasons"]
    assert json.dumps(raw, sort_keys=True) == saved


def test_clean_valid_function_handoff_is_ready_for_review_not_semantic_pass():
    raw = {"stop_reason": "MODEL_FINAL", "answer_received": True,
        "files": [], "functions": [{"node_id": "observed", "evidence_ids": ["E1"]}],
        "warnings": [], "metrics": {"tool_errors": 0}}
    report = assess(raw, "function")
    assert report["status"] == "HANDOFF_READY_FOR_REVIEW"
    assert report["execution_status"] == "COMPLETED" and report["handoff_contract_met"]
    assert not report["fallback_required"] and report["review_required"]
    assert report["localization_status"] == "NOT_EVALUATED"


def test_file_level_requirement_must_be_explicit_and_still_requires_review():
    raw = {"stop_reason": "MODEL_FINAL", "answer_received": True, "files": [{"path": "config.txt"}],
           "functions": [], "warnings": [], "metrics": {"tool_errors": 0}}
    assert assess(raw, "function")["fallback_required"]
    report = assess(raw, "file")
    assert report["status"] == "HANDOFF_READY_FOR_REVIEW" and report["review_required"]
    assert report["handoff_status"] == "VALID_FILES_ONLY" and report["localization_status"] == "NOT_EVALUATED"


def test_timeout_does_not_become_complete_handoff():
    raw = {"stop_reason": "TIMEOUT", "answer_received": False, "observed_source": [{"id": "E1"}],
           "files": [], "functions": [], "metrics": {"tool_errors": 0}}
    report = assess(raw, "function")
    assert report["status"] == "NO_ANSWER" and report["fallback_required"]
    assert "TIMEOUT" in report["fallback_reasons"]
    assert report["localization_status"] == "NOT_EVALUATED"


def test_host_failure_has_all_three_status_dimensions():
    report = failure("WORKER_EXIT", "Worker failed")
    assert report["execution_status"] == "ERROR" and report["handoff_status"] == "NO_HANDOFF"
    assert report["localization_status"] == "NOT_EVALUATED" and report["fallback_required"]
