from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agents.structured_output import StructuredOutputError
from app.agents.v2 import turn_interpreter as interpreter
from app.agents.v2.semantic_context import (
    SemanticContext,
    build_semantic_context,
    ground_turn_references,
)
from app.agents.v2.semantic_state_view import with_safe_action_context
from app.agents.v2.turn_contract import (
    AppointmentSelector,
    DateConstraint,
    EntityReference,
    TiaTurnUnderstanding,
    TimeConstraint,
    TurnEntities,
    TurnOperation,
)
from app.agents.v2.turn_interpreter import (
    _build_interpreter_messages,
    interpret_customer_turn_v2,
    merge_verified_action_context,
    merge_verified_read_context,
)
from app.services.agent_v2.planner import PlannerContext, plan_turn


def _catalog() -> dict[str, object]:
    return {
        "services": [
            {
                "id": "11111111-1111-4111-8111-111111111111",
                "name": "ليزر إبط",
                "category": "laser",
                "requires_laser_device": True,
                "laser_devices": [
                    {"device_key": "candela_gentle", "device_name": "Candela Gentle"}
                ],
            }
        ],
        "doctors": [
            {
                "id": "22222222-2222-4222-8222-222222222222",
                "name": "مريم",
                "service_ids": ["11111111-1111-4111-8111-111111111111"],
            }
        ],
        "appointments": [
            {
                "appointment_id": "33333333-3333-4333-8333-333333333333",
                "service_id": "11111111-1111-4111-8111-111111111111",
                "doctor_id": "22222222-2222-4222-8222-222222222222",
                "status": "confirmed",
                "start_local": "2026-09-17T19:00:00+03:00",
            }
        ],
    }


def _context_with_verified_availability(*, option_count: int) -> SemanticContext:
    context = build_semantic_context(_catalog())
    return SemanticContext(
        model_input={
            **context.model_input,
            "recent_verified_read": {
                "operation_type": "availability",
                "service_ref": "S1",
                "date": {
                    "mode": "range",
                    "start_date": "2026-09-12",
                    "end_date": "2026-09-14",
                },
                "availability_option_count": option_count,
                "availability_found": option_count > 0,
            },
        },
        reference_map=context.reference_map,
    )


def _next_available_turn(*, condition: str) -> TiaTurnUnderstanding:
    return TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="availability",
                entities=TurnEntities(date=DateConstraint(mode="next_available")),
                selection=None,
                package_usage="unspecified",
                continues_previous=True,
                continuation_condition=condition,
            )
        ],
        safety_signals=[],
    )


def test_new_search_time_filter_merges_into_continuing_book_operation() -> None:
    context = build_semantic_context(_catalog())
    displayed_date = {
        "mode": "exact",
        "start_date": "2026-09-12",
    }
    context = SemanticContext(
        model_input={
            **context.model_input,
            "presented_availability": {
                "service_ref": "S1",
                "date": displayed_date,
                "doctor_ref": "D1",
                "availability_reference_options": [{"option_ref": "slot-1"}],
            },
            "availability_followup_intent": {
                "action": "new_search",
                "time_constraint": {
                    "mode": "after",
                    "start_time": "18:00",
                },
            },
        },
        reference_map=context.reference_map,
    )
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(),
                continues_previous=True,
                active_task_relationship="continue",
            )
        ],
        safety_signals=[],
    )

    merged = interpreter.merge_presented_availability_context(turn, context)

    operation = merged.operations[0]
    assert operation.type == "book"
    assert operation.continues_previous is True
    assert operation.entities.service is not None
    assert operation.entities.service.ref == "S1"
    assert operation.entities.date == DateConstraint.model_validate(displayed_date)
    assert operation.entities.time == TimeConstraint(mode="after", start_time="18:00")


def test_semantic_context_hides_canonical_ids_and_keeps_ephemeral_refs() -> None:
    context = build_semantic_context(_catalog())
    serialized = json.dumps(context.model_input, ensure_ascii=False)

    assert "11111111-1111-4111-8111-111111111111" not in serialized
    assert "22222222-2222-4222-8222-222222222222" not in serialized
    assert "33333333-3333-4333-8333-333333333333" not in serialized
    assert context.resolve("S1", expected_kind="service") == (
        "11111111-1111-4111-8111-111111111111"
    )
    assert context.resolve("D1", expected_kind="doctor") == (
        "22222222-2222-4222-8222-222222222222"
    )
    assert context.resolve("A1", expected_kind="appointment") == (
        "33333333-3333-4333-8333-333333333333"
    )


def test_interpreter_messages_preserve_native_conversation_roles() -> None:
    context = build_semantic_context(_catalog(), active_task={"type": "booking"})
    history = [
        HumanMessage(content="عايزة أحجز جلسة"),
        AIMessage(content="تمام، أنهي خدمة؟"),
        HumanMessage(content="ليزر الإبط"),
    ]
    messages = _build_interpreter_messages(
        history=history,
        semantic_context=context,
        timezone_name="Africa/Cairo",
        local_now=datetime.fromisoformat("2026-09-11T15:00:00+03:00"),
    )

    assert isinstance(messages[0], SystemMessage)
    system_prompt = str(messages[0].content)
    assert "presented_availability is a server-owned view" in system_prompt
    assert "selection kind=ref" in system_prompt
    assert "Never invent an option ref" in system_prompt
    assert "old appointments and any that were cancelled" in str(messages[0].content)
    assert "own scheduled appointment/date/time" in str(messages[0].content)
    assert "availability means open/bookable" in str(messages[0].content)
    assert "requested_patient_details controls" in str(messages[0].content)
    assert "requested_package_details controls the exact read scope" in str(messages[0].content)
    assert "recent_verified_action is a completed book" in str(messages[0].content)
    assert "customer order: cancel_appointment" in str(messages[0].content)
    assert "then availability" in str(messages[0].content)
    assert "review its details before" in system_prompt
    assert "until that exact proposal is" in system_prompt
    assert "retain this authorization across continuations" in system_prompt
    assert "without redundant confirmation" in system_prompt
    assert "selection alone must not grant it" in system_prompt
    assert "use `book` with `execution_intent=informational`" in system_prompt
    assert "one trip, one" in system_prompt
    assert "a short reply selecting a time" in system_prompt
    assert "Preserve identity provenance in each EntityReference" in system_prompt
    assert "hypothetical/read-only reschedule-options request" in system_prompt
    assert "replacement date is never the source appointment date" in system_prompt
    assert "financial_ownership=none" in system_prompt
    assert "Leave `text` null when the entity is present only as inherited/contextual information" in system_prompt
    assert isinstance(messages[1], SystemMessage)
    assert isinstance(messages[2], HumanMessage)
    assert isinstance(messages[3], AIMessage)
    assert isinstance(messages[4], HumanMessage)
    assert messages[4].content == "ليزر الإبط"



def test_grounding_preserves_explicit_candidate_set_when_ref_repeats_one_member() -> None:
    context = build_semantic_context(
        {
            "services": [
                {"id": "svc-one", "name": "One"},
                {"id": "svc-two", "name": "Two"},
                {"id": "svc-underarm", "name": "Underarm"},
                {"id": "svc-bikini", "name": "Bikini"},
            ],
            "doctors": [],
            "appointments": [],
        }
    )
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(
                        text="\u0644\u064a\u0632\u0631 \u0625\u0628\u0637",
                        ref="S3",
                        candidate_refs=["S3", "S4"],
                        candidate_mode="set",
                    )
                ),
                selection=None,
                package_usage="unspecified",
            )
        ],
        safety_signals=[],
    )

    grounded = ground_turn_references(turn, context)
    entity = grounded.operations[0].entities.service
    assert entity is not None
    assert entity.ref is None
    assert entity.candidate_refs == ["S3", "S4"]
    assert entity.candidate_mode == "set"


def test_grounding_keeps_candidate_set_without_ref_unchanged() -> None:
    context = build_semantic_context(
        {
            "services": [
                {"id": "svc-one", "name": "One"},
                {"id": "svc-two", "name": "Two"},
                {"id": "svc-underarm", "name": "Underarm"},
                {"id": "svc-bikini", "name": "Bikini"},
            ],
            "doctors": [],
            "appointments": [],
        }
    )
    turn = TiaTurnUnderstanding(
        operations=[TurnOperation(type="book", entities=TurnEntities(service=EntityReference(candidate_refs=["S3", "S4"], candidate_mode="set")))],
        safety_signals=[],
    )
    entity = ground_turn_references(turn, context).operations[0].entities.service
    assert entity is not None
    assert entity.ref is None
    assert entity.candidate_refs == ["S3", "S4"]
    assert entity.candidate_mode == "set"


@pytest.mark.parametrize(
    ("candidate_refs", "candidate_mode", "expected_candidates"),
    [
        ([], "ambiguous", []),
        (["S3", "S4"], "ambiguous", []),
    ],
)
def test_grounding_preserves_existing_single_identity_authority(
    candidate_refs: list[str], candidate_mode: str, expected_candidates: list[str]
) -> None:
    context = build_semantic_context(
        {
            "services": [
                {"id": "svc-one", "name": "One"},
                {"id": "svc-two", "name": "Two"},
                {"id": "svc-underarm", "name": "Underarm"},
                {"id": "svc-bikini", "name": "Bikini"},
            ],
            "doctors": [],
            "appointments": [],
        }
    )
    turn = TiaTurnUnderstanding(
        operations=[TurnOperation(type="book", entities=TurnEntities(service=EntityReference(ref="S3", candidate_refs=candidate_refs, candidate_mode=candidate_mode)))],
        safety_signals=[],
    )
    entity = ground_turn_references(turn, context).operations[0].entities.service
    assert entity is not None
    assert entity.ref == "S3"
    assert entity.candidate_refs == expected_candidates
    assert entity.candidate_mode == candidate_mode


def test_grounding_filters_invalid_member_but_keeps_valid_explicit_set() -> None:
    context = build_semantic_context(
        {
            "services": [
                {"id": "svc-one", "name": "One"},
                {"id": "svc-two", "name": "Two"},
                {"id": "svc-underarm", "name": "Underarm"},
                {"id": "svc-bikini", "name": "Bikini"},
            ],
            "doctors": [],
            "appointments": [],
        }
    )
    turn = TiaTurnUnderstanding(
        operations=[TurnOperation(type="book", entities=TurnEntities(service=EntityReference(candidate_refs=["S3", "S99", "S4"], candidate_mode="set")))],
        safety_signals=[],
    )
    entity = ground_turn_references(turn, context).operations[0].entities.service
    assert entity is not None
    assert entity.ref is None
    assert entity.candidate_refs == ["S3", "S4"]


def test_grounding_preserves_single_member_explicit_set_as_set_authority() -> None:
    context = build_semantic_context(
        {"services": [{"id": "svc-underarm", "name": "Underarm"}], "doctors": [], "appointments": []}
    )
    turn = TiaTurnUnderstanding(
        operations=[TurnOperation(type="book", entities=TurnEntities(service=EntityReference(ref="S1", candidate_refs=["S1"], candidate_mode="set")))],
        safety_signals=[],
    )
    entity = ground_turn_references(turn, context).operations[0].entities.service
    assert entity is not None
    assert entity.ref is None
    assert entity.candidate_refs == ["S1"]
    assert entity.candidate_mode == "set"


def test_grounding_preserves_explicit_doctor_set_generically() -> None:
    context = build_semantic_context(
        {
            "services": [{"id": "svc-underarm", "name": "Underarm"}],
            "doctors": [
                {"id": "doc-one", "name": "Doctor One", "service_ids": ["svc-underarm"]},
                {"id": "doc-two", "name": "Doctor Two", "service_ids": ["svc-underarm"]},
            ],
            "appointments": [],
        }
    )
    turn = TiaTurnUnderstanding(
        operations=[TurnOperation(type="availability", execution_intent="informational", entities=TurnEntities(doctor=EntityReference(ref="D1", candidate_refs=["D1", "D2"], candidate_mode="set")))],
        safety_signals=[],
    )
    entity = ground_turn_references(turn, context).operations[0].entities.doctor
    assert entity is not None
    assert entity.ref is None
    assert entity.candidate_refs == ["D1", "D2"]
    assert entity.candidate_mode == "set"

def test_invented_or_wrong_kind_refs_are_removed_without_text_recovery() -> None:
    context = build_semantic_context(_catalog())
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(text="ليزر الإبط", ref="D1", candidate_refs=["S99"])
                ),
                selection=None,
                package_usage="unspecified",
            )
        ],
        safety_signals=[],
    )

    grounded = ground_turn_references(turn, context)
    entity = grounded.operations[0].entities.service
    assert entity is not None
    assert entity.text == "ليزر الإبط"
    assert entity.ref is None
    assert entity.candidate_refs == []


def test_conditional_fallback_keeps_verified_date_when_previous_availability_succeeded() -> None:
    merged = merge_verified_read_context(
        _next_available_turn(condition="if_previous_no_availability"),
        _context_with_verified_availability(option_count=2),
    )

    date = merged.operations[0].entities.date
    assert date is not None
    assert date.mode == "range"
    assert date.start_date == "2026-09-12"
    assert date.end_date == "2026-09-14"


def test_conditional_fallback_activates_when_previous_availability_was_empty() -> None:
    merged = merge_verified_read_context(
        _next_available_turn(condition="if_previous_no_availability"),
        _context_with_verified_availability(option_count=0),
    )

    date = merged.operations[0].entities.date
    assert date is not None
    assert date.mode == "next_available"


def test_unconditional_nearest_request_is_not_suppressed_by_previous_success() -> None:
    merged = merge_verified_read_context(
        _next_available_turn(condition="always"),
        _context_with_verified_availability(option_count=2),
    )

    date = merged.operations[0].entities.date
    assert date is not None
    assert date.mode == "next_available"


def test_same_turn_pulse_purchase_device_carries_to_laser_booking_only(monkeypatch) -> None:
    context = build_semantic_context(_catalog())
    semantic_result = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="buy_pulse_pack",
                entities=TurnEntities(
                    device=EntityReference(
                        text="Candela Gentle",
                        ref="V1",
                        candidate_refs=[],
                    ),
                    pulse_count=1000,
                ),
                execution_intent="execute",
            ),
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(
                        text="ليزر إبط",
                        ref="S1",
                        candidate_refs=[],
                    ),
                    date=DateConstraint(
                        mode="exact",
                        start_date="2026-09-25",
                    ),
                ),
                package_usage="unspecified",
                execution_intent="execute",
            ),
        ],
        safety_signals=[],
    )
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: object())
    monkeypatch.setattr(
        interpreter,
        "invoke_with_model_chain",
        lambda **_kwargs: SimpleNamespace(
            value=semantic_result,
            model_name="test-model",
        ),
    )

    turn = interpret_customer_turn_v2(
        history=[
            HumanMessage(
                content=(
                    "اشتريلي باقة 1000 Pulse على Candela Gentle "
                    "واحجزيلي ليزر الإبط يوم 25 سبتمبر"
                )
            )
        ],
        semantic_context=context,
        timezone_name="Africa/Cairo",
        local_now=datetime(2026, 9, 22, 10, 0, tzinfo=UTC),
    )

    booking = turn.operations[1]
    assert booking.entities.device is not None
    assert booking.entities.device.ref == "V1"
    assert booking.package_usage == "unspecified"


def test_same_turn_explicit_booking_device_overrides_pulse_purchase_device(monkeypatch) -> None:
    catalog = _catalog()
    catalog["services"][0]["laser_devices"].append(
        {"device_key": "prime_lase", "device_name": "Prime Lase"}
    )
    context = build_semantic_context(catalog)
    semantic_result = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="buy_pulse_pack",
                entities=TurnEntities(
                    device=EntityReference(text="Candela Gentle", ref="V1"),
                    pulse_count=1000,
                ),
                execution_intent="execute",
            ),
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(text="ليزر إبط", ref="S1"),
                    device=EntityReference(text="Prime Lase", ref="V2"),
                    date=DateConstraint(mode="exact", start_date="2026-09-25"),
                ),
                package_usage="unspecified",
                execution_intent="execute",
            ),
        ],
        safety_signals=[],
    )
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: object())
    monkeypatch.setattr(
        interpreter,
        "invoke_with_model_chain",
        lambda **_kwargs: SimpleNamespace(
            value=semantic_result,
            model_name="test-model",
        ),
    )

    turn = interpret_customer_turn_v2(
        history=[
            HumanMessage(
                content=(
                    "اشتريلي باقة 1000 Pulse على Candela Gentle "
                    "واحجزيلي ليزر الإبط على Prime Lase يوم 25 سبتمبر"
                )
            )
        ],
        semantic_context=context,
        timezone_name="Africa/Cairo",
        local_now=datetime(2026, 9, 22, 10, 0, tzinfo=UTC),
    )

    booking = turn.operations[1]
    assert booking.entities.device is not None
    assert booking.entities.device.ref == "V2"
    assert booking.package_usage == "unspecified"


def test_device_followup_uses_canonical_ref_and_inherits_verified_service(monkeypatch) -> None:
    catalog = {
        "services": [
            {
                "id": "11111111-1111-4111-8111-111111111111",
                "name": "ليزر إبط",
                "requires_laser_device": True,
                "laser_devices": [
                    {"device_key": "prime_lase", "device_name": "Prime Lase"},
                    {"device_key": "candela_gentle", "device_name": "Candela Gentle"},
                ],
            }
        ],
        "doctors": [],
        "appointments": [],
    }
    base = build_semantic_context(catalog)
    context = SemanticContext(
        model_input={
            **base.model_input,
            "recent_verified_read": {
                "operation_type": "pricing",
                "service_ref": "S1",
            },
        },
        reference_map=base.reference_map,
    )
    semantic_result = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="pricing",
                entities=TurnEntities(
                    device=EntityReference(
                        text="Candela",
                        ref="V2",
                        candidate_refs=[],
                    )
                ),
                selection=None,
                package_usage="unspecified",
                requested_service_details=["price"],
                execution_intent="informational",
                continues_previous=True,
            )
        ],
        safety_signals=[],
    )
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: object())
    monkeypatch.setattr(
        interpreter,
        "invoke_with_model_chain",
        lambda **_kwargs: SimpleNamespace(
            value=semantic_result,
            model_name="test-model",
        ),
    )

    turn = interpret_customer_turn_v2(
        history=[
            HumanMessage(content="ليزر الإبط بكام؟"),
            AIMessage(content="Prime Lase — 550 جنيه، Candela Gentle — 650 جنيه. تحب أي جهاز؟"),
            HumanMessage(content="طب Candela؟"),
        ],
        semantic_context=context,
        timezone_name="Africa/Cairo",
        local_now=datetime(2026, 9, 22, 10, 0, tzinfo=UTC),
    )
    operation = turn.operations[0]
    assert operation.entities.service is not None
    assert operation.entities.service.ref == "S1"
    assert operation.entities.device is not None
    assert operation.entities.device.ref == "V2"

    step = plan_turn(
        turn,
        PlannerContext(
            semantic_context=context,
            active_task=None,
            now=datetime(2026, 9, 22, 10, 0, tzinfo=UTC),
        ),
    ).steps[0]
    assert step.facts["service_id"] == "11111111-1111-4111-8111-111111111111"
    assert step.facts["device_key"] == "candela_gentle"


def _context_with_recent_verified_booking() -> SemanticContext:
    context = build_semantic_context(_catalog())
    return with_safe_action_context(
        context,
        action_context={
            "operation_type": "book",
            "appointment_id": "33333333-3333-4333-8333-333333333333",
            "service_id": "11111111-1111-4111-8111-111111111111",
            "doctor_id": "22222222-2222-4222-8222-222222222222",
            "start_at": "2026-09-17T16:00:00+00:00",
            "status": "confirmed",
            "date": {"mode": "exact", "start_date": "2026-09-17"},
            "time": {"mode": "exact", "start_time": "19:00"},
            "package_usage": "unspecified",
        },
    )


def test_recent_completed_booking_revocation_binds_verified_appointment_target() -> None:
    context = _context_with_recent_verified_booking()
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="cancel_appointment",
                entities=TurnEntities(),
                source_appointment=AppointmentSelector(
                    appointment=EntityReference(
                        text=None,
                        ref=None,
                        candidate_refs=[],
                    )
                ),
                execution_intent="execute",
                continues_previous=True,
            )
        ],
        safety_signals=[],
    )

    merged = merge_verified_action_context(turn, context)

    selector = merged.operations[0].source_appointment
    assert selector is not None
    assert selector.appointment is not None
    assert selector.appointment.ref == "A1"


def test_recent_completed_booking_time_correction_normalizes_model_book_to_reschedule() -> None:
    context = _context_with_recent_verified_booking()
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(ref="S1"),
                    doctor=EntityReference(ref="D1"),
                    date=DateConstraint(mode="exact", start_date="2026-09-17"),
                    time=TimeConstraint(mode="exact", start_time="19:15"),
                ),
                execution_intent="execute",
                continues_previous=True,
                fresh_task=False,
            )
        ],
        safety_signals=[],
    )

    merged = merge_verified_action_context(turn, context)

    operation = merged.operations[0]
    assert operation.type == "reschedule"
    assert operation.entities.time is not None
    assert operation.entities.time.start_time == "19:15"
    assert operation.source_appointment is not None
    assert operation.source_appointment.appointment is not None
    assert operation.source_appointment.appointment.ref == "A1"


def test_recent_completed_booking_same_time_repeat_stays_book_for_duplicate_guard() -> None:
    context = _context_with_recent_verified_booking()
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(ref="S1"),
                    doctor=EntityReference(ref="D1"),
                    date=DateConstraint(mode="exact", start_date="2026-09-17"),
                    time=TimeConstraint(mode="exact", start_time="19:00"),
                ),
                execution_intent="execute",
                continues_previous=True,
            )
        ]
    )

    merged = merge_verified_action_context(turn, context)

    assert merged.operations[0].type == "book"
    assert merged.operations[0].source_appointment is None


def test_explicit_fresh_booking_after_recent_booking_is_not_converted_to_reschedule() -> None:
    context = _context_with_recent_verified_booking()
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(ref="S1"),
                    doctor=EntityReference(ref="D1"),
                    date=DateConstraint(mode="exact", start_date="2026-09-17"),
                    time=TimeConstraint(mode="exact", start_time="19:15"),
                ),
                execution_intent="execute",
                continues_previous=True,
                fresh_task=True,
                fresh_task_explicit_fields=["time"],
            )
        ]
    )

    merged = merge_verified_action_context(turn, context)

    assert merged.operations[0].type == "book"
    assert merged.operations[0].source_appointment is None


def test_recent_booking_context_does_not_create_cancellation_for_informational_followup() -> None:
    context = _context_with_recent_verified_booking()
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="pricing",
                entities=TurnEntities(
                    service=EntityReference(text="ليزر إبط", ref="S1")
                ),
                requested_service_details=["price"],
                execution_intent="informational",
                continues_previous=False,
            )
        ],
        safety_signals=[],
    )

    merged = merge_verified_action_context(turn, context)

    assert [operation.type for operation in merged.operations] == ["pricing"]


def test_recent_booking_context_requires_semantic_continuation_before_binding_cancel_target() -> None:
    context = _context_with_recent_verified_booking()
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="cancel_appointment",
                entities=TurnEntities(),
                execution_intent="execute",
                continues_previous=False,
            )
        ],
        safety_signals=[],
    )

    merged = merge_verified_action_context(turn, context)

    assert merged.operations[0].source_appointment is None


def test_recent_booking_context_never_overrides_an_explicit_cancel_target() -> None:
    catalog = _catalog()
    catalog["appointments"].append(
        {
            "appointment_id": "44444444-4444-4444-8444-444444444444",
            "service_id": "11111111-1111-4111-8111-111111111111",
            "doctor_id": "22222222-2222-4222-8222-222222222222",
            "status": "confirmed",
            "start_local": "2026-09-18T19:00:00+03:00",
        }
    )
    context = build_semantic_context(catalog)
    context = with_safe_action_context(
        context,
        action_context={
            "operation_type": "book",
            "appointment_id": "33333333-3333-4333-8333-333333333333",
            "service_id": "11111111-1111-4111-8111-111111111111",
            "doctor_id": "22222222-2222-4222-8222-222222222222",
            "start_at": "2026-09-17T16:00:00+00:00",
            "status": "confirmed",
            "package_usage": "unspecified",
        },
    )
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="cancel_appointment",
                entities=TurnEntities(),
                source_appointment=AppointmentSelector(
                    appointment=EntityReference(ref="A2")
                ),
                execution_intent="execute",
                continues_previous=True,
            )
        ],
        safety_signals=[],
    )

    merged = merge_verified_action_context(turn, context)

    selector = merged.operations[0].source_appointment
    assert selector is not None
    assert selector.appointment is not None
    assert selector.appointment.ref == "A2"


def test_recent_booking_revocation_targets_new_booking_when_older_appointment_exists() -> None:
    context = build_semantic_context(_catalog())
    context = with_safe_action_context(
        context,
        action_context={
            "operation_type": "book",
            "appointment_id": "44444444-4444-4444-8444-444444444444",
            "service_id": "11111111-1111-4111-8111-111111111111",
            "doctor_id": "22222222-2222-4222-8222-222222222222",
            "start_at": "2026-09-18T16:00:00+00:00",
            "status": "confirmed",
            "package_usage": "unspecified",
        },
    )
    recent_ref = context.model_input["recent_verified_action"]["appointment_ref"]
    assert recent_ref == "A2"
    assert context.resolve("A1", expected_kind="appointment") == (
        "33333333-3333-4333-8333-333333333333"
    )
    assert context.resolve("A2", expected_kind="appointment") == (
        "44444444-4444-4444-8444-444444444444"
    )

    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="cancel_appointment",
                entities=TurnEntities(),
                execution_intent="execute",
                continues_previous=True,
            )
        ],
        safety_signals=[],
    )
    merged = merge_verified_action_context(turn, context)

    selector = merged.operations[0].source_appointment
    assert selector is not None
    assert selector.appointment is not None
    assert selector.appointment.ref == "A2"


def test_recent_booking_revocation_preserves_compound_cancel_then_availability_order() -> None:
    context = _context_with_recent_verified_booking()
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="cancel_appointment",
                entities=TurnEntities(),
                execution_intent="execute",
                continues_previous=True,
            ),
            TurnOperation(
                type="availability",
                entities=TurnEntities(
                    service=EntityReference(text="ليزر إبط", ref="S1")
                ),
                execution_intent="informational",
            ),
        ],
        safety_signals=[],
    )

    merged = merge_verified_action_context(turn, context)

    assert [operation.type for operation in merged.operations] == [
        "cancel_appointment",
        "availability",
    ]
    cancel_selector = merged.operations[0].source_appointment
    assert cancel_selector is not None
    assert cancel_selector.appointment is not None
    assert cancel_selector.appointment.ref == "A1"
    assert merged.operations[1].source_appointment is None



def _minimal_semantic_turn() -> TiaTurnUnderstanding:
    return TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="social",
                entities=TurnEntities(),
                execution_intent="informational",
            )
        ]
    )



def _clock_semantic_turn(clock: str, *, hint: str = "none") -> TiaTurnUnderstanding:
    return TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    time=TimeConstraint(
                        mode="exact",
                        start_time=clock,
                        spoken_period_hint=hint,
                    )
                ),
            )
        ]
    )


def _run_clock_interpreter(
    monkeypatch: pytest.MonkeyPatch,
    *,
    customer_text: str,
    semantic_results: list[TiaTurnUnderstanding],
) -> tuple[TiaTurnUnderstanding, list[str]]:
    model = object()
    calls: list[str] = []
    queue = list(semantic_results)
    monkeypatch.setattr(interpreter.settings, "llm_provider", "openai")
    monkeypatch.setattr(interpreter.settings, "openai_model", "primary-test")
    monkeypatch.setattr(interpreter.settings, "openai_fallback_model", "primary-test")
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: model)
    monkeypatch.setattr(
        interpreter,
        "_messages_for_prompt_cache",
        lambda _model, messages, **_kwargs: messages,
    )
    monkeypatch.setattr(interpreter, "merge_presented_availability_context", lambda value, _context: value)
    monkeypatch.setattr(interpreter, "enforce_unscoped_task_boundary", lambda value, _context: value)
    monkeypatch.setattr(interpreter, "isolate_fresh_task_context", lambda value: value)
    monkeypatch.setattr(interpreter, "merge_verified_read_context", lambda value, _context: value)
    monkeypatch.setattr(interpreter, "merge_verified_action_context", lambda value, _context: value)
    monkeypatch.setattr(interpreter, "merge_automation_context", lambda value, _context, **_kwargs: value)
    monkeypatch.setattr(interpreter, "ground_turn_references", lambda value, _context: value)
    monkeypatch.setattr(interpreter, "merge_same_turn_pulse_device_context", lambda value, _context: value)
    monkeypatch.setattr(interpreter, "normalize_semantic_invariants", lambda value: value)
    monkeypatch.setattr(interpreter, "resolve_turn_times_by_clinic_hours", lambda value, _context: value)
    monkeypatch.setattr(interpreter, "dedupe_exact_operations", lambda value: value)

    def invoke(*, model: object, **_kwargs) -> TiaTurnUnderstanding:
        calls.append("primary")
        assert queue, "unexpected extra structured-output attempt"
        return queue.pop(0)

    monkeypatch.setattr(interpreter, "invoke_typed_structured_output", invoke)
    result = interpret_customer_turn_v2(
        history=[HumanMessage(content=customer_text)],
        semantic_context=build_semantic_context({"services": [], "doctors": [], "appointments": []}),
        timezone_name="Africa/Cairo",
        local_now=datetime(2026, 10, 10, 12, 0, tzinfo=UTC),
    )
    return result, calls


def test_explicit_nonliteral_2200_period_is_recovered_without_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, calls = _run_clock_interpreter(
        monkeypatch,
        customer_text="احجز لي بكرة الساعة 10 بالليل",
        semantic_results=[_clock_semantic_turn("22:00")],
    )
    assert calls == ["primary"]
    constraint = result.operations[0].entities.time
    assert constraint is not None
    assert constraint.start_time == "10:00"
    assert constraint.start_time_ambiguity == "twelve_hour"
    assert constraint.spoken_period_hint == "pm"


def test_incomplete_nonliteral_2230_is_retried_before_acceptance(monkeypatch: pytest.MonkeyPatch) -> None:
    result, calls = _run_clock_interpreter(
        monkeypatch,
        customer_text="عايزة أحجز ليزر بكيني الساعة 10 ونص بالليل",
        semantic_results=[_clock_semantic_turn("22:30"), _clock_semantic_turn("22:30", hint="pm")],
    )
    assert calls == ["primary", "primary"]
    constraint = result.operations[0].entities.time
    assert constraint is not None
    assert constraint.spoken_period_hint == "pm"


def test_bare_ten_cannot_promote_incomplete_2200_to_pm(monkeypatch: pytest.MonkeyPatch) -> None:
    result, calls = _run_clock_interpreter(
        monkeypatch,
        customer_text="احجز لي بكرة الساعة 10",
        semantic_results=[_clock_semantic_turn("22:00"), _clock_semantic_turn("10:00")],
    )
    assert calls == ["primary", "primary"]
    constraint = result.operations[0].entities.time
    assert constraint is not None
    assert constraint.start_time == "10:00"
    assert constraint.start_time_ambiguity == "twelve_hour"
    assert constraint.spoken_period_hint == "none"


def test_literal_2200_without_period_hint_remains_exact_24_hour_time(monkeypatch: pytest.MonkeyPatch) -> None:
    result, calls = _run_clock_interpreter(
        monkeypatch,
        customer_text="احجز لي بكرة 22:00",
        semantic_results=[_clock_semantic_turn("22:00")],
    )
    assert calls == ["primary"]
    constraint = result.operations[0].entities.time
    assert constraint is not None
    assert constraint.start_time == "22:00"
    assert constraint.start_time_ambiguity == "none"
    assert constraint.spoken_period_hint == "none"


def test_nonliteral_2200_with_pm_authority_preserves_period_until_clinic_hours_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    result, calls = _run_clock_interpreter(
        monkeypatch,
        customer_text="احجز لي بكرة الساعة 10 بالليل",
        semantic_results=[_clock_semantic_turn("22:00", hint="pm")],
    )
    assert calls == ["primary"]
    constraint = result.operations[0].entities.time
    assert constraint is not None
    assert constraint.start_time == "10:00"
    assert constraint.start_time_ambiguity == "twelve_hour"
    assert constraint.spoken_period_hint == "pm"


def test_nonliteral_1000_without_period_hint_keeps_existing_ambiguity(monkeypatch: pytest.MonkeyPatch) -> None:
    result, calls = _run_clock_interpreter(
        monkeypatch,
        customer_text="احجز لي بكرة الساعة 10",
        semantic_results=[_clock_semantic_turn("10:00")],
    )
    assert calls == ["primary"]
    constraint = result.operations[0].entities.time
    assert constraint is not None
    assert constraint.start_time == "10:00"
    assert constraint.start_time_ambiguity == "twelve_hour"
    assert constraint.spoken_period_hint == "none"


def test_interpreter_structured_primary_exhaustion_uses_configured_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = object()
    fallback = object()
    calls: list[str] = []
    semantic_result = _minimal_semantic_turn()
    monkeypatch.setattr(interpreter.settings, "llm_provider", "openai")
    monkeypatch.setattr(interpreter.settings, "openai_model", "primary-test")
    monkeypatch.setattr(interpreter.settings, "openai_fallback_model", "fallback-test")
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: primary)
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_fallback_model", lambda: fallback)
    monkeypatch.setattr(
        interpreter,
        "_messages_for_prompt_cache",
        lambda _model, messages, **_kwargs: messages,
    )

    def invoke(*, model, **_kwargs):
        if model is primary:
            calls.append("primary")
            raise StructuredOutputError("primary invalid")
        assert model is fallback
        calls.append("fallback")
        return semantic_result

    monkeypatch.setattr(interpreter, "invoke_typed_structured_output", invoke)
    result = interpret_customer_turn_v2(
        history=[HumanMessage(content="ممكن توضحي؟")],
        semantic_context=build_semantic_context({"services": [], "doctors": [], "appointments": []}),
        timezone_name="Africa/Cairo",
        local_now=datetime(2026, 10, 10, 12, 0, tzinfo=UTC),
    )

    assert result == semantic_result
    assert calls == ["primary", "primary", "fallback"]


def test_interpreter_all_bounded_structured_attempts_still_raise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = object()
    fallback = object()
    calls: list[str] = []
    monkeypatch.setattr(interpreter.settings, "llm_provider", "openai")
    monkeypatch.setattr(interpreter.settings, "openai_model", "primary-test")
    monkeypatch.setattr(interpreter.settings, "openai_fallback_model", "fallback-test")
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: primary)
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_fallback_model", lambda: fallback)
    monkeypatch.setattr(
        interpreter,
        "_messages_for_prompt_cache",
        lambda _model, messages, **_kwargs: messages,
    )

    def invoke(*, model, **_kwargs):
        calls.append("primary" if model is primary else "fallback")
        raise StructuredOutputError("invalid")

    monkeypatch.setattr(interpreter, "invoke_typed_structured_output", invoke)
    with pytest.raises(StructuredOutputError):
        interpret_customer_turn_v2(
            history=[HumanMessage(content="التاني")],
            semantic_context=build_semantic_context({"services": [], "doctors": [], "appointments": []}),
            timezone_name="Africa/Cairo",
            local_now=datetime(2026, 10, 10, 12, 0, tzinfo=UTC),
        )

    assert calls == ["primary", "primary", "fallback", "fallback"]



def test_interpreter_output_parser_failure_uses_same_bounded_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = object()
    fallback = object()
    calls: list[str] = []
    semantic_result = _minimal_semantic_turn()
    monkeypatch.setattr(interpreter.settings, "llm_provider", "openai")
    monkeypatch.setattr(interpreter.settings, "openai_model", "primary-test")
    monkeypatch.setattr(interpreter.settings, "openai_fallback_model", "fallback-test")
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: primary)
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_fallback_model", lambda: fallback)
    monkeypatch.setattr(
        interpreter,
        "_messages_for_prompt_cache",
        lambda _model, messages, **_kwargs: messages,
    )

    def invoke(*, model, **_kwargs):
        if model is primary:
            calls.append("primary")
            raise OutputParserException("invalid provider json")
        assert model is fallback
        calls.append("fallback")
        return semantic_result

    monkeypatch.setattr(interpreter, "invoke_typed_structured_output", invoke)
    result = interpret_customer_turn_v2(
        history=[HumanMessage(content="الحجز التاني")],
        semantic_context=build_semantic_context({"services": [], "doctors": [], "appointments": []}),
        timezone_name="Africa/Cairo",
        local_now=datetime(2026, 10, 10, 12, 0, tzinfo=UTC),
    )

    assert result == semantic_result
    assert calls == ["primary", "primary", "fallback"]


def _doctor_conflict_context() -> SemanticContext:
    return build_semantic_context(
        {
            "doctors": [
                {"id": "doctor-other", "name": "أحمد محمود"},
                {"id": "doctor-intended", "name": "يوسف سمير"},
            ],
        }
    )


def _doctor_conflict_turn(ref: str, name: str | None = "يوسف سمير") -> TiaTurnUnderstanding:
    return TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                fresh_task=True,
                fresh_task_explicit_fields=["doctor"] if name else [],
                entities=TurnEntities(doctor=EntityReference(ref=ref, text=name)),
            )
        ],
    )


def test_exact_doctor_name_conflict_rejects_wrong_valid_reference() -> None:
    context = _doctor_conflict_context()
    with pytest.raises(StructuredOutputError) as exc:
        interpreter._validate_explicit_doctor_reference(
            _doctor_conflict_turn("D1"), semantic_context=context
        )
    assert exc.value.validation_category == "doctor_reference_conflict"


@pytest.mark.parametrize(
    ("ref", "name"),
    [("D2", "يوسف سمير"), ("D1", "أحمد"), ("D1", None)],
)
def test_doctor_reference_validation_does_not_override_semantic_identity(
    ref: str, name: str | None
) -> None:
    interpreter._validate_explicit_doctor_reference(
        _doctor_conflict_turn(ref, name), semantic_context=_doctor_conflict_context()
    )


def test_conflicting_doctor_reference_retries_existing_structured_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = object()
    replies = iter([_doctor_conflict_turn("D1"), _doctor_conflict_turn("D2")])
    calls = []
    monkeypatch.setattr(interpreter.settings, "llm_provider", "openai")
    monkeypatch.setattr(interpreter.settings, "openai_model", "primary-test")
    monkeypatch.setattr(interpreter.settings, "openai_fallback_model", "primary-test")
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: primary)
    monkeypatch.setattr(
        interpreter, "_messages_for_prompt_cache", lambda _model, messages, **_kwargs: messages
    )

    def invoke(**_kwargs):
        calls.append(True)
        return next(replies)

    monkeypatch.setattr(interpreter, "invoke_typed_structured_output", invoke)
    result = interpret_customer_turn_v2(
        history=[HumanMessage(content="احجزي مع يوسف سمير")],
        semantic_context=_doctor_conflict_context(),
        timezone_name="Africa/Cairo",
        local_now=datetime(2026, 10, 10, 12, 0, tzinfo=UTC),
    )
    assert calls == [True, True]
    assert result.operations[0].entities.doctor.ref == "D2"


def test_conflicting_doctor_reference_exhaustion_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary = object()
    calls = []
    monkeypatch.setattr(interpreter.settings, "llm_provider", "openai")
    monkeypatch.setattr(interpreter.settings, "openai_model", "primary-test")
    monkeypatch.setattr(interpreter.settings, "openai_fallback_model", "primary-test")
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: primary)
    monkeypatch.setattr(
        interpreter, "_messages_for_prompt_cache", lambda _model, messages, **_kwargs: messages
    )

    def invoke(**_kwargs):
        calls.append(True)
        return _doctor_conflict_turn("D1")

    monkeypatch.setattr(interpreter, "invoke_typed_structured_output", invoke)
    with pytest.raises(StructuredOutputError) as exc:
        interpret_customer_turn_v2(
            history=[HumanMessage(content="احجزي مع يوسف سمير")],
            semantic_context=_doctor_conflict_context(),
            timezone_name="Africa/Cairo",
            local_now=datetime(2026, 10, 10, 12, 0, tzinfo=UTC),
        )
    assert calls == [True, True]
    assert exc.value.validation_category == "doctor_reference_conflict"


@pytest.mark.parametrize("failure_kind", ["schema", "provider"])
def test_muse_interpreter_never_builds_openai_fallback(monkeypatch, failure_kind) -> None:
    from app.agents.llm_runtime import LLMProviderError

    primary = object()
    calls = []
    monkeypatch.setattr(interpreter.settings, "llm_provider", "meta")
    monkeypatch.setattr(interpreter.settings, "meta_model", "muse-ember-1.1")
    monkeypatch.setattr(interpreter.settings, "openai_fallback_model", "gpt-5-mini")
    monkeypatch.setattr(interpreter.settings, "llm_realtime_circuit_breaker_cooldown_seconds", 0)
    monkeypatch.setattr(interpreter, "build_realtime_interpreter_model", lambda: primary)
    monkeypatch.setattr(
        interpreter, "build_realtime_interpreter_fallback_model",
        lambda: pytest.fail("Muse must not build an OpenAI fallback"),
    )
    monkeypatch.setattr(
        interpreter, "_messages_for_prompt_cache",
        lambda _model, messages, **_kwargs: messages,
    )

    def invoke(*, model, **_kwargs):
        assert model is primary
        calls.append(model)
        if failure_kind == "schema":
            raise StructuredOutputError("invalid")
        raise LLMProviderError("unavailable", status_code=503, retryable=True)

    monkeypatch.setattr(interpreter, "invoke_typed_structured_output", invoke)
    expected_error = StructuredOutputError if failure_kind == "schema" else LLMProviderError
    with pytest.raises(expected_error):
        interpret_customer_turn_v2(
            history=[HumanMessage(content="ممكن توضحي؟")],
            semantic_context=build_semantic_context(
                {"services": [], "doctors": [], "appointments": []}
            ),
            timezone_name="Africa/Cairo",
            local_now=datetime(2026, 10, 10, 12, 0, tzinfo=UTC),
        )
    assert len(calls) == (2 if failure_kind == "schema" else 1)
