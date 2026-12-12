from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.agents.explicit_time import (
    extract_explicit_hhmm_values,
    extract_single_explicit_hhmm,
)
from app.agents.v2.turn_contract import (
    TiaTurnUnderstanding,
    TimeConstraint,
    TurnEntities,
    TurnOperation,
)
from app.agents.v2.turn_interpreter import _normalize_time_semantics_v2
from app.services.agent_v2.planner import (
    _EXPLICIT_TIME_AUTHORITY_PARAM,
    PlannerContext,
    _explicit_time_authority_parameters,
)
from app.services.agent_v2.state import (
    BookingTaskState,
    CustomerConstraints,
    WriteAuthorization,
)

SERVICE_ID = "22222222-2222-4222-8222-222222222222"
DOCTOR_ID = "11111111-1111-4111-8111-111111111111"
DATE = "2026-10-10"








@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("?????? 03:00", "03:00"),
        ("?????? 15:00", "15:00"),
        ("?????? 03:30", "03:30"),
        ("?????? 23:00", "23:00"),
        ("\u0627\u0644\u0633\u0627\u0639\u0629 \u0660\u0663:\u0660\u0660", "03:00"),
        ("\u0627\u0644\u0633\u0627\u0639\u0629 \u0661\u0665:\u0663\u0660", "15:30"),
        ("?????? 3:05", "03:05"),
    ],
)
def test_explicit_hhmm_extraction_preserves_clock_value(text: str, expected: str) -> None:
    assert extract_single_explicit_hhmm(text) == expected


@pytest.mark.parametrize("text", ["?????? 3", "3 ?????", "3 ?????", "????? 3", "??? 3"])
def test_colloquial_hours_are_not_claimed_by_explicit_hhmm_guard(text: str) -> None:
    assert extract_explicit_hhmm_values(text) == []
















def _v2_turn(*, value: str, ambiguity: str = "twelve_hour", operation_type: str = "book") -> TiaTurnUnderstanding:
    return TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type=operation_type,
                entities=TurnEntities(
                    time=TimeConstraint(
                        mode="exact",
                        start_time=value,
                        start_time_ambiguity=ambiguity,
                    )
                ),
            )
        ]
    )


def test_v2_explicit_03_disables_twelve_hour_resolution_before_clinic_hours() -> None:
    corrected = _normalize_time_semantics_v2(
        _v2_turn(value="03:00", ambiguity="twelve_hour"),
        latest_customer_text="????? PRP ?????? ???? ?????? 03:00 ?? ???",
    )
    constraint = corrected.operations[0].entities.time
    assert constraint is not None
    assert constraint.start_time == "03:00"
    assert constraint.start_time_ambiguity == "none"


def test_v2_explicit_arabic_indic_time_is_canonical_and_unambiguous() -> None:
    corrected = _normalize_time_semantics_v2(
        _v2_turn(value="15:30", ambiguity="twelve_hour"),
        latest_customer_text="\u0627\u0644\u0633\u0627\u0639\u0629 \u0660\u0663:\u0660\u0660",
    )
    constraint = corrected.operations[0].entities.time
    assert constraint is not None
    assert constraint.start_time == "03:00"
    assert constraint.start_time_ambiguity == "none"


def test_v2_colloquial_three_keeps_existing_ambiguity_contract() -> None:
    original = _v2_turn(value="03:00", ambiguity="twelve_hour")
    corrected = _normalize_time_semantics_v2(
        original, latest_customer_text="?????? 3"
    )
    assert corrected == original


def test_v2_planner_carries_server_owned_explicit_time_only_for_matching_exact_intent() -> None:
    operation = _v2_turn(value="03:00", ambiguity="none").operations[0]
    context = PlannerContext(
        semantic_context=SimpleNamespace(),
        active_task=None,
        now=datetime(2026, 10, 9, 21, 0),
        explicit_user_time="03:00",
    )
    assert _explicit_time_authority_parameters(operation, context) == {
        _EXPLICIT_TIME_AUTHORITY_PARAM: "03:00"
    }


def test_v2_planner_does_not_carry_stale_authority_for_different_time() -> None:
    operation = _v2_turn(value="15:00", ambiguity="none").operations[0]
    context = PlannerContext(
        semantic_context=SimpleNamespace(),
        active_task=None,
        now=datetime(2026, 10, 9, 21, 0),
        explicit_user_time="03:00",
    )
    assert _explicit_time_authority_parameters(operation, context) == {}


def test_v2_confirmation_turn_keeps_persisted_exact_time_as_write_authority() -> None:
    active = BookingTaskState(
        write_authorization=WriteAuthorization(operation="booking"),
        constraints=CustomerConstraints(
            time=TimeConstraint(
                mode="exact",
                start_time="15:00",
                start_time_ambiguity="none",
            )
        ),
    )
    operation = TurnOperation(type="book", execution_intent="execute", entities=TurnEntities())
    context = PlannerContext(
        semantic_context=SimpleNamespace(),
        active_task=active,
        now=datetime(2026, 10, 9, 21, 0),
        explicit_user_time=None,
    )
    assert _explicit_time_authority_parameters(operation, context) == {
        _EXPLICIT_TIME_AUTHORITY_PARAM: "15:00"
    }


def test_v2_new_explicit_alternative_replaces_persisted_exact_authority() -> None:
    active = BookingTaskState(
        write_authorization=WriteAuthorization(operation="booking"),
        constraints=CustomerConstraints(
            time=TimeConstraint(
                mode="exact",
                start_time="03:00",
                start_time_ambiguity="none",
            )
        ),
    )
    operation = _v2_turn(value="15:00", ambiguity="none").operations[0]
    context = PlannerContext(
        semantic_context=SimpleNamespace(),
        active_task=active,
        now=datetime(2026, 10, 9, 21, 0),
        explicit_user_time="15:00",
    )
    assert _explicit_time_authority_parameters(operation, context) == {
        _EXPLICIT_TIME_AUTHORITY_PARAM: "15:00"
    }


def test_v2_single_explicit_time_does_not_leak_into_unrelated_compound_operation() -> None:
    first = TurnOperation(
        type="book",
        entities=TurnEntities(
            time=TimeConstraint(
                mode="exact",
                start_time="15:00",
                start_time_ambiguity="twelve_hour",
            )
        ),
    )
    second = TurnOperation(type="book", entities=TurnEntities())
    turn = TiaTurnUnderstanding(operations=[first, second])
    corrected = _normalize_time_semantics_v2(
        turn, latest_customer_text="?????? ?????? 03:00 ???????? ??? ?????"
    )
    assert corrected.operations[0].entities.time is not None
    assert corrected.operations[0].entities.time.start_time == "03:00"
    assert corrected.operations[1].entities.time is None


@pytest.mark.parametrize("operation_type", ["availability", "reschedule"])
def test_v2_explicit_03_is_preserved_for_read_and_reschedule_semantics(operation_type: str) -> None:
    corrected = _normalize_time_semantics_v2(
        _v2_turn(value="15:00", ambiguity="twelve_hour", operation_type=operation_type),
        latest_customer_text="????? ???? ?????? 03:00",
    )
    constraint = corrected.operations[0].entities.time
    assert constraint is not None
    assert constraint.start_time == "03:00"
    assert constraint.start_time_ambiguity == "none"
