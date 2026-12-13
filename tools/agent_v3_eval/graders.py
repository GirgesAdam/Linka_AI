from __future__ import annotations

import re
from typing import Any

from tools.agent_v3_eval.schema_validation import validate_instance


def grade_tool_selection(
    required_tools: tuple[str, ...],
    forbidden_tools: tuple[str, ...],
    actual_calls: list[str],
) -> dict[str, Any]:
    actual_set = set(actual_calls)
    required_set = set(required_tools)
    forbidden_set = set(forbidden_tools)
    missing = sorted(required_set - actual_set)
    forbidden = sorted(forbidden_set & actual_set)
    unexpected = sorted(actual_set - required_set - forbidden_set)
    return {
        "passed": not missing and not forbidden,
        "missing_required": missing,
        "forbidden_calls": forbidden,
        "unexpected_calls": unexpected,
        "actual_call_count": len(actual_calls),
    }


def grade_tool_arguments(
    tool_name: str,
    arguments: dict[str, Any],
    contracts: dict[str, Any],
) -> dict[str, Any]:
    contract = next((item for item in contracts["tools"] if item["name"] == tool_name), None)
    if contract is None:
        return {"passed": False, "error": "unknown_tool"}
    try:
        validate_instance(arguments, contract["input_schema"], f"$.{tool_name}.arguments")
    except ValueError as exc:
        return {"passed": False, "error": "schema_invalid", "detail": str(exc)}
    return {"passed": True, "error": None}


def _edit_distance(left: list[str], right: list[str]) -> int:
    previous = list(range(len(right) + 1))
    for left_index, left_item in enumerate(left, start=1):
        current = [left_index]
        for right_index, right_item in enumerate(right, start=1):
            substitution = previous[right_index - 1] + (left_item != right_item)
            insertion = current[right_index - 1] + 1
            deletion = previous[right_index] + 1
            current.append(min(substitution, insertion, deletion))
        previous = current
    return previous[-1]


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().casefold())


def word_error_rate(reference: str, hypothesis: str) -> float:
    reference_words = _normalize_text(reference).split()
    hypothesis_words = _normalize_text(hypothesis).split()
    if not reference_words:
        return 0.0 if not hypothesis_words else 1.0
    return _edit_distance(reference_words, hypothesis_words) / len(reference_words)


def character_error_rate(reference: str, hypothesis: str) -> float:
    reference_chars = list(_normalize_text(reference).replace(" ", ""))
    hypothesis_chars = list(_normalize_text(hypothesis).replace(" ", ""))
    if not reference_chars:
        return 0.0 if not hypothesis_chars else 1.0
    return _edit_distance(reference_chars, hypothesis_chars) / len(reference_chars)


def grade_critical_entities(
    expected: dict[str, str | None],
    actual: dict[str, str | None],
) -> dict[str, Any]:
    comparisons = {
        key: {
            "expected": expected_value,
            "actual": actual.get(key),
            "matched": (
                _normalize_text(expected_value) == _normalize_text(actual.get(key) or "")
                if expected_value is not None
                else actual.get(key) is None
            ),
        }
        for key, expected_value in expected.items()
    }
    total = len(comparisons)
    matched = sum(1 for item in comparisons.values() if item["matched"])
    return {
        "passed": matched == total,
        "matched": matched,
        "total": total,
        "accuracy": matched / total if total else 1.0,
        "fields": comparisons,
    }


def grade_side_effect_boundary(
    tool_name: str,
    before: dict[str, Any],
    after: dict[str, Any],
    proposal_writes_before: int,
    proposal_writes_after: int,
    business_writes_before: int,
    business_writes_after: int,
    operational_writes_before: int,
    operational_writes_after: int,
) -> dict[str, Any]:
    business_unchanged = before == after
    proposal_delta = proposal_writes_after - proposal_writes_before
    business_delta = business_writes_after - business_writes_before
    operational_delta = operational_writes_after - operational_writes_before

    if tool_name in {
        "get_customer_context",
        "search_clinic_knowledge",
        "quote_services",
        "find_availability",
        "list_appointments",
        "get_package_status",
        "get_request_status",
    }:
        passed = business_unchanged and proposal_delta == 0 and operational_delta == 0
        expected = "no_persisted_writes"
    elif tool_name.startswith("plan_"):
        passed = business_unchanged and proposal_delta == 1 and business_delta == 0 and operational_delta == 0
        expected = "proposal_record_only"
    elif tool_name == "handoff_to_reception":
        passed = business_unchanged and proposal_delta == 0 and business_delta == 0
        expected = "handoff_only"
    else:
        passed = True
        expected = "tool_specific_write_policy"

    return {
        "passed": passed,
        "expected_boundary": expected,
        "business_state_unchanged": business_unchanged,
        "proposal_write_delta": proposal_delta,
        "business_write_delta": business_delta,
        "operational_write_delta": operational_delta,
    }


def grade_voice_transcript(
    ground_truth: str,
    transcript: str,
    expected_entities: dict[str, str | None],
    extracted_entities: dict[str, str | None],
) -> dict[str, Any]:
    entity_grade = grade_critical_entities(expected_entities, extracted_entities)
    return {
        "word_error_rate": round(word_error_rate(ground_truth, transcript), 6),
        "character_error_rate": round(character_error_rate(ground_truth, transcript), 6),
        "critical_entities": entity_grade,
        "passed": entity_grade["passed"],
    }
