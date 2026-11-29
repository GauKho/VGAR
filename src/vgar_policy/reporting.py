"""Report execution, structural handoff validity and unevaluated localization separately.

This module is NOT a semantic judge or a Recall/MRR scorer. Locations passed to
it have already been filtered by the source-evidence validator in engine.py.
"""
from __future__ import annotations

REPORT_VERSION = 2


def assess(result: dict, required_level: str) -> dict:
    if required_level not in {"file", "function"}:
        raise ValueError("Handoff level must be file or function")
    files, functions = result.get("files", []), result.get("functions", [])
    warnings = result.get("warnings", [])
    errors = result.get("metrics", {}).get("tool_errors", 0)
    reason = result.get("stop_reason")
    answer_received = result.get("answer_received")
    if answer_received is None:  # Historical records lack the explicit flag.
        answer_received = reason == "MODEL_FINAL" or result.get("finalization", {}).get("outcome") == "VALID_JSON"
    if reason in {"BAD_ANSWER", "BAD_TOOL_CALL"}:
        execution = "MODEL_PROTOCOL_ERROR"
    elif errors:
        execution = "COMPLETED_WITH_TOOL_ERRORS"
    elif reason in {"TOOL_QUOTA", "TURN_QUOTA", "CONTEXT_FULL", "TIMEOUT"}:
        execution = "BUDGET_STOP"
    else:
        execution = "COMPLETED"
    if not answer_received:
        handoff = "NO_FINAL_ANSWER"
    elif warnings:
        handoff = "PARTIALLY_VALID" if files or functions else "REJECTED"
    elif functions:
        handoff = "VALID_FUNCTIONS"
    elif files:
        handoff = "VALID_FILES_ONLY"
    else:
        handoff = "EMPTY"

    contract_met = bool(answer_received and not warnings and (functions if required_level == "function" else files or functions))
    fallback_reasons = []
    if errors:
        fallback_reasons.append("TOOL_ERRORS_DURING_RETRIEVAL")
    if not answer_received:
        fallback_reasons.append("NO_FINAL_ANSWER")
    if warnings:
        fallback_reasons.append("REJECTED_OR_STALE_LOCATIONS")
    if not contract_met:
        fallback_reasons.append("FUNCTION_EVIDENCE_REQUIRED" if required_level == "function" else "FILE_EVIDENCE_REQUIRED")
    if execution == "MODEL_PROTOCOL_ERROR":
        fallback_reasons.append("MODEL_PROTOCOL_ERROR")
    # Timeout/context exhaustion is never silently treated as a complete run.
    if reason in {"TIMEOUT", "CONTEXT_FULL"}:
        fallback_reasons.append(reason)
    fallback = bool(fallback_reasons)
    if files or functions:
        status = "PARTIAL" if fallback else "HANDOFF_READY_FOR_REVIEW"
    elif not answer_received and result.get("observed_source"):
        status = "NO_ANSWER"
    else:
        status = "NO_EVIDENCE"
    return {"report_version": REPORT_VERSION, "status": status, "execution_status": execution,
        "handoff_status": handoff, "localization_status": "NOT_EVALUATED",
        "handoff_required_level": required_level, "handoff_contract_met": contract_met,
        "fallback_required": fallback, "fallback_reasons": fallback_reasons, "review_required": True,
        "meaning": "Handoff validity only checks source support and required granularity. Localization relevance, Recall/MRR and repair correctness are not evaluated here."}


def failure(reason: str, message: str) -> dict:
    return {"report_version": REPORT_VERSION, "status": "ERROR", "stop_reason": reason,
        "execution_status": "ERROR", "handoff_status": "NO_HANDOFF", "localization_status": "NOT_EVALUATED",
        "handoff_contract_met": False, "files": [], "functions": [], "evidence": [],
        "fallback_required": True, "fallback_reasons": [reason], "review_required": True, "error": message,
        "fallback": "Use original VGAR tools and record policy fallback; do not retry in a loop."}
