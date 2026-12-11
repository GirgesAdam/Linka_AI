from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.agents.v2.package_compare_composer import deterministic_package_comparison_reply
from app.agents.v2.responder import _deterministic_availability_reference_reply
from app.agents.v2.semantic_context import build_semantic_context
from app.agents.v2.semantic_state_view import (
    presented_availability_semantic_view,
    verified_read_semantic_view,
    with_safe_availability_reference_context,
    with_safe_read_context,
)
from app.agents.v2.turn_contract import (
    DateConstraint,
    EntityReference,
    Selection,
    TiaTurnUnderstanding,
    TurnEntities,
    TurnOperation,
)
from app.agents.v2.turn_interpreter import merge_presented_availability_context
from app.agents.v2.turn_normalization import normalize_semantic_invariants
from app.services.agent_v2.live_chat import (
    _availability_reference_context_from_turn,
    _verified_read_context_from_turn,
)
from app.services.agent_v2.orchestrator import V2OrchestratedTurn, V2RuntimeStepTrace
from app.services.agent_v2.outcome import TurnOutcome
from app.services.agent_v2.outcome_builder import build_step_outcome
from app.services.agent_v2.planner import (
    PlannerContext,
    PlanStep,
    ReadRequest,
    TurnPlan,
    plan_turn,
)
from app.services.agent_v2.read_executor import ReadExecutionBundle, ReadResult
from app.services.agent_v2.reference_resolution import (
    build_availability_reference_options,
    customer_safe_reference_option,
    resolve_verified_availability_reference,
    resolve_verified_availability_scope,
)
from app.services.agent_v2.state import (
    BookingTaskState,
    CustomerConstraints,
    OptionChoice,
    OptionSnapshot,
    WriteAuthorization,
)

NOW = datetime(2026, 10, 9, 21, 0, tzinfo=UTC)
SERVICE_ID = "service-hydra"
DOCTOR_ID = "doctor-yusuf"
DEVICE_KEY = "candela"


def _semantic():
    return build_semantic_context(
        {
            "services": [
                {"id": SERVICE_ID, "name": "HydraFacial"},
                {"id": "service-laser", "name": "ليزر إزالة الشعر - إبط"},
            ],
            "doctors": [
                {
                    "id": DOCTOR_ID,
                    "name": "يوسف",
                    "service_ids": [SERVICE_ID],
                }
            ],
            "laser_devices": [
                {"device_key": DEVICE_KEY, "device_name": "Candela"},
            ],
        }
    )


def _slot(time_value: str, *, end: str | None = None) -> dict[str, object]:
    hour, minute = [int(part) for part in time_value.split(":")]
    if end is None:
        total = hour * 60 + minute + 30
        end_time = f"{(total // 60) % 24:02d}:{total % 60:02d}"
    else:
        end_time = end
    return {
        "branch_id": "branch-1",
        "service_id": SERVICE_ID,
        "service_name": "HydraFacial",
        "doctor_id": DOCTOR_ID,
        "doctor_name": "يوسف",
        "laser_device_key": DEVICE_KEY,
        "laser_device_name": "Candela",
        "start_at": f"2026-10-10T{time_value}:00+03:00",
        "end_at": f"2026-10-10T{end_time}:00+03:00",
        "start_local": f"2026-10-10T{time_value}:00+03:00",
        "end_local": f"2026-10-10T{end_time}:00+03:00",
        "start_time_24h": time_value,
        "end_time_24h": end_time,
        "duration_minutes": 30,
    }


def _window(slot: dict[str, object]) -> dict[str, object]:
    # Customer-facing single-slot windows represent one verified bookable start,
    # so their start/end are the same clock even though the appointment has duration.
    return {
        "start_local": slot["start_local"],
        "end_local": slot["start_local"],
        "start_time_24h": slot["start_time_24h"],
        "end_time_24h": slot["start_time_24h"],
        "doctor_name": slot["doctor_name"],
        "laser_device_name": slot["laser_device_name"],
    }


def _reference_context(*, anchor: int | None = None) -> dict[str, object]:
    slots = [_slot("12:00"), _slot("14:00"), _slot("15:30", end="16:00")]
    options = build_availability_reference_options(
        displayed_windows=[_window(slot) for slot in slots],
        verified_slots=slots,
    )
    context: dict[str, object] = {
        "operation_type": "availability",
        "service_id": SERVICE_ID,
        "doctor_id": DOCTOR_ID,
        "device_key": DEVICE_KEY,
        "date": {"mode": "exact", "start_date": "2026-10-10", "end_date": None},
        "availability_reference_options": options,
    }
    if anchor is not None:
        context["availability_reference_anchor_index"] = anchor
    return context


@pytest.mark.parametrize(
    ("selection", "anchor", "expected_index", "expected_time"),
    [
        (Selection(kind="ref", ref="opt_2"), None, 2, "14:00"),
        (Selection(kind="index", index=2), None, 2, "14:00"),
        (Selection(kind="relative", relative="next"), 1, 2, "14:00"),
        (Selection(kind="relative", relative="previous"), 3, 2, "14:00"),
        (Selection(kind="relative", relative="first"), None, 1, "12:00"),
        (Selection(kind="relative", relative="last"), None, 3, "15:30"),
    ],
)
def test_verified_reference_resolution_uses_server_owned_options(
    selection: Selection,
    anchor: int | None,
    expected_index: int,
    expected_time: str,
) -> None:
    resolved = resolve_verified_availability_reference(
        selection,
        _reference_context(anchor=anchor),
    )
    assert resolved["status"] == "resolved"
    assert resolved["index"] == expected_index
    option = resolved["option"]
    assert isinstance(option, dict)
    slot = option["slot"]
    assert isinstance(slot, dict)
    assert slot["start_time_24h"] == expected_time
    assert slot["doctor_id"] == DOCTOR_ID
    assert slot["laser_device_key"] == DEVICE_KEY


def test_next_without_anchor_clarifies_instead_of_guessing_or_rereading() -> None:
    operation = TurnOperation(
        type="availability",
        continues_previous=True,
        entities=TurnEntities(),
        selection=Selection(kind="relative", relative="next"),
    )
    turn = TiaTurnUnderstanding(operations=[operation])
    context = PlannerContext(
        semantic_context=_semantic(),
        active_task=None,
        now=NOW,
        recent_read_context=_reference_context(),
    )
    step = plan_turn(turn, context).steps[0]
    assert step.disposition == "clarify"
    assert step.reads == []
    assert step.facts["availability_reference_reason"] == "needs_anchor"


def test_second_option_makes_progress_without_identical_availability_replay() -> None:
    operation = TurnOperation(
        type="availability",
        continues_previous=True,
        entities=TurnEntities(),
        selection=Selection(kind="index", index=2),
    )
    turn = TiaTurnUnderstanding(operations=[operation])
    step = plan_turn(
        turn,
        PlannerContext(
            semantic_context=_semantic(),
            active_task=None,
            now=NOW,
            recent_read_context=_reference_context(),
        ),
    ).steps[0]
    assert step.disposition == "respond"
    assert step.reads == []
    assert step.response_goal == "availability_reference"
    selected = step.facts["availability_reference_option"]
    assert isinstance(selected, dict)
    assert selected["start_time_24h"] == "14:00"
    assert selected["doctor_name"] == "يوسف"
    assert selected["laser_device_name"] == "Candela"


def test_compressed_availability_window_never_becomes_invented_slot() -> None:
    first = _slot("14:15", end="14:45")
    second = _slot("14:45", end="15:15")
    compressed = {
        "start_local": first["start_local"],
        "end_local": second["start_local"],
        "start_time_24h": "14:15",
        "end_time_24h": "14:45",
        "doctor_name": "يوسف",
        "laser_device_name": "Candela",
    }
    options = build_availability_reference_options(
        displayed_windows=[compressed],
        verified_slots=[first, second],
    )
    assert options[0]["concrete"] is False
    assert "slot" not in options[0]
    resolved = resolve_verified_availability_reference(
        Selection(kind="index", index=1),
        {"availability_reference_options": options},
    )
    assert resolved["status"] == "window_ambiguous"



def _compressed_window_for_slots(
    slots: list[dict[str, object]],
    *,
    doctor_name: str | None = None,
    device_name: str | None = None,
) -> dict[str, object]:
    return {
        "start_local": slots[0]["start_local"],
        "end_local": slots[-1]["start_local"],
        "start_time_24h": slots[0]["start_time_24h"],
        "end_time_24h": slots[-1]["start_time_24h"],
        **({"doctor_name": doctor_name} if doctor_name is not None else {}),
        **({"laser_device_name": device_name} if device_name is not None else {}),
    }


def test_compressed_window_exact_clock_resolves_one_canonical_candidate() -> None:
    slots = [_slot("17:00"), _slot("17:30"), _slot("18:00"), _slot("18:30")]
    options = build_availability_reference_options(
        displayed_windows=[
            _compressed_window_for_slots(
                slots,
                doctor_name=str(slots[0]["doctor_name"]),
                device_name="Candela",
            )
        ],
        verified_slots=slots,
    )
    assert options[0]["concrete"] is False
    assert "slot" not in options[0]

    resolved = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_1"),
        {"availability_reference_options": options},
        explicit_user_time="18:00",
    )

    assert resolved["status"] == "resolved"
    option = resolved["option"]
    assert isinstance(option, dict)
    assert option["concrete"] is True
    assert option["slot"]["start_time_24h"] == "18:00"
    assert option["slot"]["doctor_id"] == DOCTOR_ID
    assert option["slot"]["laser_device_key"] == DEVICE_KEY


def test_compressed_window_exact_clock_zero_match_never_snaps_to_neighbor() -> None:
    slots = [_slot("17:00"), _slot("17:30"), _slot("18:00")]
    options = build_availability_reference_options(
        displayed_windows=[_compressed_window_for_slots(slots)],
        verified_slots=slots,
    )

    resolved = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_1"),
        {"availability_reference_options": options},
        explicit_user_time="18:15",
    )

    assert resolved["status"] == "explicit_time_mismatch"
    assert "slot" not in resolved["option"]


def test_compressed_window_same_clock_multiple_candidates_preserves_clock_and_dimension() -> None:
    first = _slot("18:00")
    second = _slot("18:00")
    second["doctor_id"] = "doctor-sara"
    second["doctor_name"] = "Sara"
    options = build_availability_reference_options(
        displayed_windows=[
            {
                "start_local": first["start_local"],
                "end_local": first["start_local"],
                "start_time_24h": "18:00",
                "end_time_24h": "18:00",
                "laser_device_name": "Candela",
            }
        ],
        verified_slots=[first, second],
    )

    resolved = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_1"),
        {"availability_reference_options": options},
        explicit_user_time="18:00",
    )

    assert resolved["status"] == "window_ambiguous"
    assert resolved["exact_time"] == "18:00"
    assert resolved["ambiguous_dimensions"] == ["doctor"]
    assert "slot" not in resolved["option"]


def test_compressed_doctor_and_device_windows_resolve_exact_clock_without_invention() -> None:
    doctor_slots = [_slot("17:00"), _slot("17:30")]
    device_slots = [_slot("19:30"), _slot("20:00")]
    doctor_options = build_availability_reference_options(
        displayed_windows=[
            _compressed_window_for_slots(doctor_slots, doctor_name=str(doctor_slots[0]["doctor_name"]))
        ],
        verified_slots=doctor_slots,
    )
    device_options = build_availability_reference_options(
        displayed_windows=[
            _compressed_window_for_slots(device_slots, device_name="Candela")
        ],
        verified_slots=device_slots,
    )

    doctor = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_1"),
        {"availability_reference_options": doctor_options},
        explicit_user_time="17:00",
    )
    device = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_1"),
        {"availability_reference_options": device_options},
        explicit_user_time="20:00",
    )

    assert doctor["status"] == "resolved"
    assert doctor["option"]["slot"]["doctor_id"] == DOCTOR_ID
    assert doctor["option"]["slot"]["start_time_24h"] == "17:00"
    assert device["status"] == "resolved"
    assert device["option"]["slot"]["laser_device_key"] == DEVICE_KEY
    assert device["option"]["slot"]["start_time_24h"] == "20:00"



def test_semantic_exact_clock_reaches_reference_planner_without_raw_colon_authority() -> None:
    slots = [_slot("17:00"), _slot("18:30"), _slot("20:00")]
    options = build_availability_reference_options(
        displayed_windows=[_compressed_window_for_slots(slots)],
        verified_slots=slots,
    )
    operation = TurnOperation(
        type="availability",
        entities=TurnEntities(),
        selection=Selection(kind="ref", ref="opt_1"),
        execution_intent="informational",
        continues_previous=True,
    )
    step = plan_turn(
        TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(
            semantic_context=_semantic(),
            active_task=None,
            now=NOW,
            explicit_user_time=None,
            availability_reference_exact_time="18:30",
            availability_reference_context={"availability_reference_options": options},
        ),
    ).steps[0]

    assert step.disposition == "respond"
    selected = step.facts["availability_reference_option"]
    assert selected["start_time_24h"] == "18:30"


def test_same_clock_multi_candidate_planner_preserves_time_and_asks_only_doctor() -> None:
    first = _slot("20:00")
    second = _slot("20:00")
    second["doctor_id"] = "doctor-sara"
    second["doctor_name"] = "Sara"
    options = build_availability_reference_options(
        displayed_windows=[
            {
                "start_local": first["start_local"],
                "end_local": first["start_local"],
                "start_time_24h": "20:00",
                "end_time_24h": "20:00",
                "laser_device_name": "Candela",
            }
        ],
        verified_slots=[first, second],
    )
    operation = TurnOperation(
        type="availability",
        entities=TurnEntities(),
        selection=Selection(kind="ref", ref="opt_1"),
        execution_intent="informational",
        continues_previous=True,
    )
    step = plan_turn(
        TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(
            semantic_context=_semantic(),
            active_task=None,
            now=NOW,
            explicit_user_time=None,
            availability_reference_exact_time="20:00",
            availability_reference_context={"availability_reference_options": options},
        ),
    ).steps[0]

    assert step.disposition == "clarify"
    assert step.clarification_field == "doctor"
    assert step.facts["availability_reference_pending_time"] == "20:00"


def test_compressed_window_exposes_only_internal_unique_scope_authority() -> None:
    first = _slot("14:15", end="14:45")
    second = _slot("14:45", end="15:15")
    compressed = {
        "start_local": first["start_local"],
        "end_local": second["start_local"],
        "start_time_24h": "14:15",
        "end_time_24h": "14:45",
        "doctor_name": "يوسف",
        "laser_device_name": "Candela",
    }
    options = build_availability_reference_options(
        displayed_windows=[compressed],
        verified_slots=[first, second],
    )
    option = options[0]
    assert option["concrete"] is False
    assert option["doctor_id"] == DOCTOR_ID
    assert option["device_key"] == DEVICE_KEY
    assert "slot" not in option
    assert len(option["canonical_candidates"]) == 2

    safe = customer_safe_reference_option(option)
    assert "doctor_id" not in safe
    assert "device_key" not in safe
    assert "canonical_candidates" not in safe
    model_safe = presented_availability_semantic_view(
        {"availability_reference_options": options},
        context=_semantic(),
    )
    assert "canonical_candidates" not in model_safe["options"][0]
    assert safe["doctor_name"] == "يوسف"
    assert safe["laser_device_name"] == "Candela"

    device = resolve_verified_availability_scope(
        option_ref="opt_1",
        selection_scope="device",
        read_context={"availability_reference_options": options},
    )
    assert device == {
        "status": "resolved",
        "index": 1,
        "option_ref": "opt_1",
        "field": "device_key",
        "value": DEVICE_KEY,
    }
    doctor = resolve_verified_availability_scope(
        option_ref="opt_1",
        selection_scope="doctor",
        read_context={"availability_reference_options": options},
    )
    assert doctor["status"] == "resolved"
    assert doctor["field"] == "doctor_id"
    assert doctor["value"] == DOCTOR_ID


def test_compressed_scope_resolution_fails_closed_when_candidate_scope_is_not_unique() -> None:
    first = _slot("14:15", end="14:45")
    second = _slot("14:45", end="15:15")
    second["doctor_id"] = "doctor-other"
    second["laser_device_key"] = "device-other"
    compressed = {
        "start_local": first["start_local"],
        "end_local": second["start_local"],
        "start_time_24h": "14:15",
        "end_time_24h": "14:45",
        "doctor_name": "mixed",
        "laser_device_name": "mixed",
    }
    options = build_availability_reference_options(
        displayed_windows=[compressed],
        verified_slots=[first, second],
    )
    assert "doctor_id" not in options[0]
    assert "device_key" not in options[0]
    context = {"availability_reference_options": options}
    assert resolve_verified_availability_scope(
        option_ref="opt_1",
        selection_scope="device",
        read_context=context,
    )["status"] == "unavailable"
    assert resolve_verified_availability_scope(
        option_ref="opt_1",
        selection_scope="doctor",
        read_context=context,
    )["status"] == "unavailable"


def test_verified_compressed_device_selection_persists_canonical_device_scope() -> None:
    previous = _reference_context()
    previous.pop("device_key", None)
    step = PlanStep(
        operation_index=0,
        operation_type="availability",
        disposition="clarify",
        response_goal="clarification",
        clarification_field="availability_reference",
        facts={
            "verified_availability_reference": True,
            "availability_reference_reason": "window_ambiguous",
            "availability_reference_index": 1,
            "availability_reference_option_ref": "opt_1",
            "availability_reference_scope_field": "device_key",
            "availability_reference_scope_value": DEVICE_KEY,
        },
    )
    turn = SimpleNamespace(
        plan=TurnPlan(steps=[step]),
        outcomes=(TurnOutcome(status="needs_input", response_goal="clarification"),),
    )
    updated = _availability_reference_context_from_turn(
        turn,
        previous_context=previous,
        verified_read_context=None,
    )
    assert updated is not None
    assert updated["device_key"] == DEVICE_KEY
    assert updated["last_selected_option_ref"] == "opt_1"
    assert updated["availability_reference_options"] == previous["availability_reference_options"]


def test_verified_doctor_scope_does_not_invent_device_scope() -> None:
    previous = _reference_context()
    previous.pop("doctor_id", None)
    previous.pop("device_key", None)
    step = PlanStep(
        operation_index=0,
        operation_type="availability",
        disposition="clarify",
        response_goal="clarification",
        clarification_field="availability_reference",
        facts={
            "verified_availability_reference": True,
            "availability_reference_reason": "window_ambiguous",
            "availability_reference_index": 1,
            "availability_reference_option_ref": "opt_1",
            "availability_reference_scope_field": "doctor_id",
            "availability_reference_scope_value": DOCTOR_ID,
        },
    )
    turn = SimpleNamespace(
        plan=TurnPlan(steps=[step]),
        outcomes=(TurnOutcome(status="needs_input", response_goal="clarification"),),
    )
    updated = _availability_reference_context_from_turn(
        turn,
        previous_context=previous,
        verified_read_context=None,
    )
    assert updated is not None
    assert updated["doctor_id"] == DOCTOR_ID
    assert "device_key" not in updated


def test_new_verified_date_context_replaces_old_reference_options() -> None:
    old = _reference_context(anchor=2)
    new = dict(_reference_context())
    new["date"] = {"mode": "exact", "start_date": "2026-10-11", "end_date": None}
    new_slots = [_slot("10:00"), _slot("11:00")]
    for slot in new_slots:
        slot["start_local"] = str(slot["start_local"]).replace("2026-10-10", "2026-10-11")
        slot["end_local"] = str(slot["end_local"]).replace("2026-10-10", "2026-10-11")
    new["availability_reference_options"] = build_availability_reference_options(
        displayed_windows=[_window(slot) for slot in new_slots],
        verified_slots=new_slots,
    )
    new.pop("availability_reference_anchor_index", None)

    resolved = resolve_verified_availability_reference(
        Selection(kind="index", index=2),
        new,
    )
    assert resolved["status"] == "resolved"
    assert resolved["option"]["slot"]["start_time_24h"] == "11:00"
    assert old["availability_reference_options"] != new["availability_reference_options"]


def test_verified_read_semantic_view_exposes_safe_positions_but_not_slot_ids() -> None:
    context = _semantic()
    raw = _reference_context(anchor=1)
    safe = verified_read_semantic_view(raw, context=context)
    assert safe["availability_reference_anchor_index"] == 1
    assert safe["availability_reference_options"][1]["start_time_24h"] == "14:00"
    assert "slot" not in safe["availability_reference_options"][1]
    assert "doctor_id" not in safe["availability_reference_options"][1]
    with_read = with_safe_read_context(context, read_context=raw)
    assert with_read.model_input["recent_verified_read"] == safe


def test_reference_reply_is_deterministic_and_grounded() -> None:
    outcome = TurnOutcome(
        status="answered",
        response_goal="availability_reference",
        facts={
            "verified_availability_reference": True,
            "availability_reference_index": 2,
            "availability_reference_option": {
                "index": 2,
                "start_time_24h": "14:00",
                "doctor_name": "يوسف",
                "laser_device_name": "Candela",
            },
        },
    )
    reply = _deterministic_availability_reference_reply([outcome])
    assert reply is not None
    assert "14:00" in reply[0]
    assert "يوسف" in reply[0]
    assert "Candela" in reply[0]


def _package_compare_outcome(packages: list[dict[str, object]], *, price: str | None = "1,200 EGP") -> TurnOutcome:
    service: dict[str, object] = {"name": "ليزر إزالة الشعر - إبط"}
    if price is not None:
        service["price"] = price
        service["currency"] = "EGP"
    return TurnOutcome(
        status="answered",
        response_goal="package_comparison",
        facts={
            "customer_packages": {"packages": packages},
            "service_catalog": {"service": service},
        },
    )


def test_package_compare_semantics_are_deterministically_informational() -> None:
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="package_compare",
                execution_intent="execute",
                package_usage="use_existing",
                entities=TurnEntities(service=EntityReference(ref="S2")),
            )
        ]
    )
    normalized = normalize_semantic_invariants(turn)
    operation = normalized.operations[0]
    assert operation.type == "package_compare"
    assert operation.execution_intent == "informational"
    assert operation.package_usage == "unspecified"


def test_package_compare_plan_reads_owned_package_and_single_session_price_only() -> None:
    semantic = _semantic()
    operation = TurnOperation(
        type="package_compare",
        execution_intent="informational",
        entities=TurnEntities(service=EntityReference(ref="S2")),
    )
    step = plan_turn(
        TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=semantic, active_task=None, now=NOW),
    ).steps[0]
    assert step.disposition == "read"
    assert step.write_intent is None
    assert [read.kind for read in step.reads] == ["customer_packages", "service_catalog"]
    assert "package_offers" not in [read.kind for read in step.reads]
    assert step.response_goal == "package_comparison"


def test_applicable_active_package_answers_actual_comparison() -> None:
    outcome = _package_compare_outcome(
        [
            {
                "name": "Underarm 6",
                "sessions_purchased": 6,
                "sessions_remaining": 3,
                "effective_status": "active",
            }
        ]
    )
    reply = deterministic_package_comparison_reply([outcome])
    assert reply is not None
    assert "1,200 EGP" in reply[0]
    assert "3 جلسة" in reply[0]
    assert "بدل دفع جلسة منفصلة" in reply[0]


def test_no_applicable_package_is_grounded_without_offer_dump() -> None:
    reply = deterministic_package_comparison_reply([_package_compare_outcome([])])
    assert reply is not None
    assert "مش ظاهر عندك" in reply[0]
    assert "باكدج" in reply[0]


@pytest.mark.parametrize(
    ("package", "expected"),
    [
        ({"name": "P", "sessions_remaining": 0, "effective_status": "exhausted"}, "مفيهاش جلسات متبقية"),
        ({"name": "P", "sessions_remaining": 2, "effective_status": "expired"}, "منتهية الصلاحية"),
    ],
)
def test_exhausted_or_expired_package_answer_is_grounded(package: dict[str, object], expected: str) -> None:
    reply = deterministic_package_comparison_reply([_package_compare_outcome([package])])
    assert reply is not None
    assert expected in reply[0]


def test_single_session_price_unavailable_is_stated_not_invented() -> None:
    outcome = _package_compare_outcome(
        [{"name": "P", "sessions_remaining": 1, "effective_status": "active"}],
        price=None,
    )
    reply = deterministic_package_comparison_reply([outcome])
    assert reply is not None
    assert "مش ظاهر عندي بشكل مؤكد" in reply[0]


def test_multiple_applicable_packages_are_not_silently_selected() -> None:
    packages = [
        {"name": "P1", "sessions_remaining": 1, "effective_status": "active"},
        {"name": "P2", "sessions_remaining": 2, "effective_status": "active"},
    ]
    reply = deterministic_package_comparison_reply([_package_compare_outcome(packages)])
    assert reply is not None
    assert "أكتر من باكدج" in reply[0]
    assert "مش هختار" in reply[0]


def test_package_comparison_outcome_contains_no_write_authority() -> None:
    semantic = _semantic()
    operation = TurnOperation(
        type="package_compare",
        execution_intent="informational",
        entities=TurnEntities(service=EntityReference(ref="S2")),
    )
    step = plan_turn(
        TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=semantic, active_task=None, now=NOW),
    ).steps[0]
    assert step.write_intent is None
    assert all(read.kind not in {"package_offers"} for read in step.reads)


def test_later_explicit_package_booking_is_not_blocked_by_prior_comparison_contract() -> None:
    semantic = _semantic()
    later = TurnOperation(
        type="book",
        execution_intent="execute",
        package_usage="use_existing",
        entities=TurnEntities(
            service=EntityReference(ref="S2"),
            date=DateConstraint(mode="exact", start_date="2026-10-10"),
        ),
    )
    step = plan_turn(
        TiaTurnUnderstanding(operations=[later]),
        PlannerContext(semantic_context=semantic, active_task=None, now=NOW),
    ).steps[0]
    assert step.operation_type == "book"
    assert step.response_goal != "package_comparison"
    # The booking flow is allowed to continue through verification; no sticky informational state exists.
    assert step.disposition in {"read", "clarify"}


def _availability_turn_for_context(*, date_value: str, times: list[str]) -> V2OrchestratedTurn:
    raw_slots = []
    windows = []
    for time_value in times:
        slot = _slot(time_value)
        slot["start_local"] = str(slot["start_local"]).replace("2026-10-10", date_value)
        slot["end_local"] = str(slot["end_local"]).replace("2026-10-10", date_value)
        slot["start_at"] = str(slot["start_at"]).replace("2026-10-10", date_value)
        slot["end_at"] = str(slot["end_at"]).replace("2026-10-10", date_value)
        raw_slots.append(slot)
        windows.append(_window(slot))
    operation = TurnOperation(
        type="availability",
        entities=TurnEntities(
            service=EntityReference(ref="S1"),
            doctor=EntityReference(ref="D1"),
            date=DateConstraint(mode="exact", start_date=date_value),
        ),
    )
    step = PlanStep(
        operation_index=0,
        operation_type="availability",
        disposition="read",
        reads=[
            ReadRequest(
                kind="availability",
                parameters={
                    "service_id": SERVICE_ID,
                    "doctor_id": DOCTOR_ID,
                    "device_key": DEVICE_KEY,
                    "date": {"mode": "exact", "start_date": date_value, "end_date": None},
                },
            )
        ],
        response_goal="present_availability",
        facts={
            "service_id": SERVICE_ID,
            "doctor_id": DOCTOR_ID,
            "device_key": DEVICE_KEY,
            "date": {"mode": "exact", "start_date": date_value, "end_date": None},
        },
    )
    outcome = TurnOutcome(
        status="answered",
        response_goal="present_availability",
        facts={
            "availability": {
                "service_name": "HydraFacial",
                "available_option_count": len(raw_slots),
                "availability_windows": windows,
            }
        },
    )
    trace = V2RuntimeStepTrace(
        operation_index=0,
        operation_type="availability",
        disposition_before="read",
        disposition_after="read",
        read_kinds=("availability",),
        outcome=outcome,
        availability_slots=tuple(raw_slots),
    )
    return V2OrchestratedTurn(
        understanding=TiaTurnUnderstanding(operations=[operation]),
        plan=TurnPlan(steps=[step]),
        traces=(trace,),
        outcomes=(outcome,),
        reply="verified availability",
        responder_model=None,
        active_task=None,
        persisted_task=None,
        pending_write=None,
    )


def test_live_read_context_persists_only_displayed_verified_concrete_options() -> None:
    turn = _availability_turn_for_context(
        date_value="2026-10-10",
        times=["12:00", "14:00", "15:30"],
    )
    context = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=turn,
    )
    assert context is not None
    assert context["service_id"] == SERVICE_ID
    assert context["doctor_id"] == DOCTOR_ID
    assert context["device_key"] == DEVICE_KEY
    options = context["availability_reference_options"]
    assert [item["slot"]["start_time_24h"] for item in options] == ["12:00", "14:00", "15:30"]


def test_availability_reference_context_carries_server_owned_presentation_has_more() -> None:
    turn = _availability_turn_for_context(
        date_value="2026-10-10",
        times=["09:00", "10:00", "11:00", "12:00", "13:00", "14:00"],
    )
    verified = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=turn,
    )
    assert verified is not None
    assert verified["availability_presentation_has_more"] is True
    availability = turn.outcomes[0].facts["availability"]
    availability["checked_dates"] = ["2026-10-10"]
    availability["search_truncated"] = True
    verified = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=turn,
    )
    assert verified is not None
    assert verified["availability_checked_dates"] == ["2026-10-10"]
    assert verified["availability_search_truncated"] is True

    reference = _availability_reference_context_from_turn(
        turn,
        previous_context=None,
        verified_read_context=verified,
    )
    assert reference is not None
    assert reference["availability_presentation_has_more"] is True
    assert reference["availability_checked_dates"] == ["2026-10-10"]
    assert reference["availability_search_truncated"] is True
    assert "last_selected_option_ref" not in reference


def test_reference_only_turn_carries_snapshot_and_updates_anchor_without_read() -> None:
    previous = _reference_context()
    step = PlanStep(
        operation_index=0,
        operation_type="availability",
        disposition="respond",
        response_goal="availability_reference",
        facts={
            "verified_availability_reference": True,
            "availability_reference_index": 2,
            "availability_reference_option": {"index": 2, "start_time_24h": "14:00"},
        },
    )
    turn = SimpleNamespace(
        plan=TurnPlan(steps=[step]),
        traces=(),
        understanding=TiaTurnUnderstanding(
            operations=[TurnOperation(type="availability", entities=TurnEntities())]
        ),
    )
    context = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=turn,
        previous_read_context=previous,
    )
    assert context is not None
    assert context["availability_reference_anchor_index"] == 2
    assert context["service_id"] == SERVICE_ID
    assert context["doctor_id"] == DOCTOR_ID
    assert context["device_key"] == DEVICE_KEY


def test_new_date_live_read_context_invalidates_old_anchor_and_options() -> None:
    previous = _reference_context(anchor=2)
    turn = _availability_turn_for_context(date_value="2026-10-11", times=["10:00", "11:00"])
    context = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=turn,
        previous_read_context=previous,
    )
    assert context is not None
    assert context["date"]["start_date"] == "2026-10-11"
    assert "availability_reference_anchor_index" not in context
    assert [item["slot"]["start_time_24h"] for item in context["availability_reference_options"]] == ["10:00", "11:00"]


def test_package_comparison_outcome_builder_carries_owned_state_and_single_price() -> None:
    operation = TurnOperation(
        type="package_compare",
        execution_intent="informational",
        entities=TurnEntities(service=EntityReference(ref="S2")),
    )
    semantic = _semantic()
    step = plan_turn(
        TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=semantic, active_task=None, now=NOW),
    ).steps[0]
    reads = ReadExecutionBundle(
        results=[
            ReadResult(
                kind="customer_packages",
                ok=True,
                payload={
                    "packages": [
                        {
                            "name": "Underarm 6",
                            "sessions_purchased": 6,
                            "sessions_remaining": 3,
                            "effective_status": "active",
                        }
                    ]
                },
            ),
            ReadResult(
                kind="service_catalog",
                ok=True,
                payload={
                    "service": {
                        "id": "service-laser",
                        "name": "ليزر إزالة الشعر - إبط",
                        "price_minor": 120000,
                        "currency": "EGP",
                    }
                },
            ),
        ]
    )
    outcome = build_step_outcome(
        step,
        turn=TiaTurnUnderstanding(operations=[operation]),
        semantic_context=semantic,
        reads=reads,
    )
    assert outcome.response_goal == "package_comparison"
    assert outcome.facts["customer_packages"]["packages"][0]["sessions_remaining"] == 3
    assert outcome.facts["service_catalog"]["service"]["price"] == "1200.00 EGP"
    reply = deterministic_package_comparison_reply([outcome])
    assert reply is not None
    assert "1200.00 EGP" in reply[0]
    assert "3 جلسة" in reply[0]


def test_opaque_option_ref_is_server_validated_and_invalid_ref_fails_closed() -> None:
    context = _reference_context()
    resolved = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_2"),
        context,
    )
    assert resolved["status"] == "resolved"
    assert resolved["option"]["option_ref"] == "opt_2"
    assert resolved["option"]["slot"]["start_time_24h"] == "14:00"

    invalid = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_99"),
        context,
    )
    assert invalid == {"status": "unavailable"}


def test_explicit_hhmm_guard_rejects_different_presented_option() -> None:
    context = _reference_context()
    mismatch = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_3"),
        context,
        explicit_user_time="03:00",
    )
    assert mismatch["status"] == "explicit_time_mismatch"

    exact = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_1"),
        context,
        explicit_user_time="12:00",
    )
    assert exact["status"] == "resolved"


def _context_with_canonical_slot_time(*, start_local: object) -> dict[str, object]:
    context = _reference_context()
    options = [dict(item) for item in context["availability_reference_options"]]
    option = dict(options[0])
    slot = dict(option["slot"])
    slot.pop("start_time_24h", None)
    if start_local is None:
        slot.pop("start_local", None)
    else:
        slot["start_local"] = start_local
    option["slot"] = slot
    options[0] = option
    return {**context, "availability_reference_options": options}


def test_explicit_time_guard_uses_canonical_slot_start_local_when_clock_missing() -> None:
    resolved = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_1"),
        _context_with_canonical_slot_time(start_local="2026-10-10T12:00:00+03:00"),
        explicit_user_time="12:00",
    )
    assert resolved["status"] == "resolved"


def test_explicit_time_guard_rejects_mismatch_from_canonical_slot_start_local() -> None:
    resolved = resolve_verified_availability_reference(
        Selection(kind="ref", ref="opt_1"),
        _context_with_canonical_slot_time(start_local="2026-10-10T20:00:00+03:00"),
        explicit_user_time="08:00",
    )
    assert resolved["status"] == "explicit_time_mismatch"


def test_explicit_time_guard_fails_closed_when_canonical_slot_clock_is_unavailable() -> None:
    for start_local in (None, "not-a-date"):
        resolved = resolve_verified_availability_reference(
            Selection(kind="ref", ref="opt_1"),
            _context_with_canonical_slot_time(start_local=start_local),
            explicit_user_time="12:00",
        )
        assert resolved["status"] == "explicit_time_mismatch"


def test_presented_availability_semantic_view_exposes_opaque_refs_not_canonical_slots() -> None:
    semantic = _semantic()
    raw = _reference_context()
    raw["last_selected_option_ref"] = "opt_2"
    safe = presented_availability_semantic_view(raw, context=semantic)
    assert safe["last_selected_option_ref"] == "opt_2"
    assert safe["options"][1]["option_ref"] == "opt_2"
    assert safe["options"][1]["start_time_24h"] == "14:00"
    assert "slot" not in safe["options"][1]
    assert "doctor_id" not in safe["options"][1]

    with_context = with_safe_availability_reference_context(
        semantic,
        availability_context=raw,
    )
    assert with_context.model_input["presented_availability"] == safe


def test_side_question_preserves_last_presented_availability_snapshot() -> None:
    previous = _reference_context()
    previous["last_selected_option_ref"] = "opt_1"
    side_turn = SimpleNamespace(
        plan=TurnPlan(
            steps=[
                PlanStep(
                    operation_index=0,
                    operation_type="pricing",
                    disposition="read",
                    reads=[ReadRequest(kind="service_catalog", parameters={"service_id": SERVICE_ID})],
                    response_goal="answer_price",
                )
            ]
        ),
        outcomes=(TurnOutcome(status="answered", response_goal="answer_price"),),
    )
    carried = _availability_reference_context_from_turn(
        side_turn,
        previous_context=previous,
        verified_read_context={"operation_type": "pricing", "service_id": SERVICE_ID},
    )
    assert carried == previous


def test_fresh_task_service_change_drops_stale_availability_snapshot() -> None:
    previous = _reference_context()
    turn = SimpleNamespace(
        plan=TurnPlan(
            steps=[
                PlanStep(
                    operation_index=0,
                    operation_type="book",
                    disposition="clarify",
                    response_goal="ask_device_choice",
                )
            ]
        ),
        outcomes=(),
        active_task=SimpleNamespace(
            constraints=SimpleNamespace(service_id="fresh-service-id")
        ),
        reference_semantic_path_used=True,
        reference_action="normal",
    )

    assert _availability_reference_context_from_turn(
        turn,
        previous_context=previous,
        verified_read_context=None,
    ) is None


def test_reference_selection_updates_only_last_selected_option_ref() -> None:
    previous = _reference_context()
    step = PlanStep(
        operation_index=0,
        operation_type="availability",
        disposition="respond",
        response_goal="availability_reference",
        facts={
            "verified_availability_reference": True,
            "availability_reference_index": 2,
            "availability_reference_option_ref": "opt_2",
            "availability_reference_option": {
                "option_ref": "opt_2",
                "index": 2,
                "start_time_24h": "14:00",
            },
        },
    )
    turn = SimpleNamespace(
        plan=TurnPlan(steps=[step]),
        outcomes=(TurnOutcome(status="answered", response_goal="availability_reference"),),
    )
    updated = _availability_reference_context_from_turn(
        turn,
        previous_context=previous,
        verified_read_context=None,
    )
    assert updated is not None
    assert updated["last_selected_option_ref"] == "opt_2"
    assert updated["availability_reference_options"] == previous["availability_reference_options"]


def test_new_availability_replaces_snapshot_and_clears_selected_ref() -> None:
    previous = _reference_context()
    previous["last_selected_option_ref"] = "opt_3"
    new_turn = _availability_turn_for_context(
        date_value="2026-10-11",
        times=["10:00", "11:00"],
    )
    verified = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=new_turn,
        previous_read_context=None,
    )
    assert verified is not None
    updated = _availability_reference_context_from_turn(
        new_turn,
        previous_context=previous,
        verified_read_context=verified,
    )
    assert updated is not None
    assert "last_selected_option_ref" not in updated
    assert updated["date"]["start_date"] == "2026-10-11"
    assert [item["option_ref"] for item in updated["availability_reference_options"]] == [
        "opt_1",
        "opt_2",
    ]

def test_full_booking_interpreter_can_bind_last_presented_option_without_stale_prose() -> None:
    raw = _reference_context()
    raw["last_selected_option_ref"] = "opt_2"
    semantic = with_safe_availability_reference_context(
        _semantic(),
        availability_context=raw,
    )
    model_turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(),
                execution_intent="execute",
                continues_previous=True,
                selection=Selection(kind="ref", ref="opt_2"),
                fresh_task=True,
                fresh_task_explicit_fields=[],
            )
        ]
    )

    bound = merge_presented_availability_context(model_turn, semantic)
    operation = bound.operations[0]
    assert operation.selection == Selection(kind="ref", ref="opt_2")
    assert operation.continues_previous is True
    assert operation.fresh_task is False
    assert operation.entities.date is not None
    assert operation.entities.date.start_date == "2026-10-10"
    assert operation.entities.time is not None
    assert operation.entities.time.start_time == "14:00"
    assert operation.entities.time.start_time_ambiguity == "none"
    assert operation.entities.service is not None
    assert operation.entities.service.ref is not None
    assert operation.entities.doctor is not None
    assert operation.entities.doctor.ref is not None

    step = plan_turn(
        bound,
        PlannerContext(
            semantic_context=semantic,
            active_task=None,
            now=NOW,
            availability_reference_context=raw,
        ),
    ).steps[0]
    assert step.operation_type == "book"
    assert step.state_action == "start_booking"
    assert any(read.kind == "availability" for read in step.reads)
    assert step.facts["time"]["start_time"] == "14:00"


def test_booking_with_invalid_or_compressed_option_ref_cannot_reach_write_path() -> None:
    first = _slot("14:15", end="14:45")
    second = _slot("14:45", end="15:15")
    raw = _reference_context()
    raw["availability_reference_options"] = build_availability_reference_options(
        displayed_windows=[
            {
                "start_local": first["start_local"],
                "end_local": second["end_local"],
                "start_time_24h": "14:15",
                "end_time_24h": "15:15",
                "doctor_name": "Mariam",
                "laser_device_name": "Candela",
            }
        ],
        verified_slots=[first, second],
    )
    semantic = with_safe_availability_reference_context(
        _semantic(),
        availability_context=raw,
    )
    operation = TurnOperation(
        type="book",
        entities=TurnEntities(),
        execution_intent="execute",
        continues_previous=True,
        selection=Selection(kind="ref", ref="opt_1"),
    )
    bound = merge_presented_availability_context(
        TiaTurnUnderstanding(operations=[operation]),
        semantic,
    )
    step = plan_turn(
        bound,
        PlannerContext(
            semantic_context=semantic,
            active_task=None,
            now=NOW,
            availability_reference_context=raw,
        ),
    ).steps[0]
    assert step.disposition == "clarify"
    assert step.clarification_field == "availability_reference"
    assert step.reads == []
    assert step.write_intent is None
    assert step.facts["availability_reference_reason"] == "window_ambiguous"



def test_new_search_semantic_turn_invalidates_stale_presented_snapshot() -> None:
    previous = _reference_context(anchor=2)
    turn = SimpleNamespace(
        plan=TurnPlan(
            steps=[
                PlanStep(
                    operation_index=0,
                    operation_type="availability",
                    disposition="clarify",
                    response_goal="clarification",
                    clarification_field="service",
                )
            ]
        ),
        outcomes=(TurnOutcome(status="needs_input", response_goal="clarification"),),
        reference_semantic_path_used=True,
        reference_action="new_search",
    )
    updated = _availability_reference_context_from_turn(
        turn,
        previous_context=previous,
        verified_read_context=None,
    )
    assert updated is None


def test_clarifying_availability_turn_still_persists_displayed_verified_options() -> None:
    turn = _availability_turn_for_context(
        date_value="2026-10-10",
        times=["12:00", "14:00", "15:30"],
    )
    raw_slots = [dict(item) for item in turn.traces[0].availability_slots]
    choices = []
    for index, row in enumerate(raw_slots, start=1):
        payload = dict(row)
        if payload.get("laser_device_key") not in (None, ""):
            payload["device_key"] = payload["laser_device_key"]
        choices.append(OptionChoice(ref=f"slot-{index}", label=str(index), payload=payload))
    task = BookingTaskState(
        status="awaiting_choice",
        write_authorization=WriteAuthorization(
            operation="booking",
            authorized=True,
            source_turn_id="turn-presented",
            granted_at=NOW,
        ),
        constraints=CustomerConstraints(
            service_id=SERVICE_ID,
            doctor_id=DOCTOR_ID,
            device_key=DEVICE_KEY,
            date={"mode": "exact", "start_date": "2026-10-10"},
        ),
        option_snapshot=OptionSnapshot(
            snapshot_id="snapshot-presented",
            purpose="booking_slot",
            task_version=4,
            created_at=NOW,
            expires_at=datetime(2026, 10, 10, 23, 0, tzinfo=UTC),
            options=choices,
        ),
        version=4,
    )
    original = turn.plan.steps[0]
    clarify_step = original.model_copy(
        update={
            "disposition": "clarify",
            "reads": [],
            "response_goal": "clarification",
            "clarification_field": "service",
        }
    )
    turn = replace(
        turn,
        plan=TurnPlan(steps=[clarify_step]),
        active_task=task,
        persisted_task=task,
    )

    context = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=turn,
    )

    assert context is not None
    assert context["service_id"] == SERVICE_ID
    assert context["doctor_id"] == DOCTOR_ID
    assert context["device_key"] == DEVICE_KEY
    options = context["availability_reference_options"]
    assert [item["slot"]["start_time_24h"] for item in options] == [
        "12:00",
        "14:00",
        "15:30",
    ]

    carried = _availability_reference_context_from_turn(
        turn,
        previous_context=None,
        verified_read_context=context,
    )
    assert carried is not None
    assert [
        item["slot"]["start_time_24h"]
        for item in carried["availability_reference_options"]
    ] == ["12:00", "14:00", "15:30"]


def test_reference_clarification_carries_only_verified_pending_exact_time() -> None:
    previous = _reference_context()
    step = PlanStep(
        operation_index=0,
        operation_type="availability",
        disposition="clarify",
        response_goal="clarification",
        clarification_field="availability_reference",
        facts={
            "verified_availability_reference": True,
            "availability_reference_reason": "semantic_clarification",
            "availability_reference_pending_time": "16:00",
        },
    )
    turn = SimpleNamespace(
        plan=TurnPlan(steps=[step]),
        outcomes=(),
        active_task=None,
        reference_semantic_path_used=True,
        reference_action="clarify",
    )
    updated = _availability_reference_context_from_turn(
        turn,
        previous_context=previous,
        verified_read_context=None,
    )
    assert updated is not None
    assert updated["pending_exact_time"] == "16:00"
    assert updated["availability_reference_options"] == previous["availability_reference_options"]


def test_successful_reference_selection_clears_pending_exact_time() -> None:
    previous = _reference_context()
    previous["pending_exact_time"] = "16:00"
    step = PlanStep(
        operation_index=0,
        operation_type="book",
        disposition="state_update",
        response_goal="clarification",
        facts={
            "verified_availability_reference": True,
            "availability_reference_option_ref": "opt_2",
        },
    )
    turn = SimpleNamespace(
        plan=TurnPlan(steps=[step]),
        outcomes=(),
        active_task=None,
        reference_semantic_path_used=True,
        reference_action="select_presented_option",
    )
    updated = _availability_reference_context_from_turn(
        turn,
        previous_context=previous,
        verified_read_context=None,
    )
    assert updated is not None
    assert updated["last_selected_option_ref"] == "opt_2"
    assert "pending_exact_time" not in updated


def test_newly_presented_availability_replaces_stale_reference_context_after_selection() -> None:
    previous = _reference_context()
    turn = _availability_turn_for_context(
        date_value="2026-10-11",
        times=["17:00", "17:15"],
    )
    original = turn.plan.steps[0]
    selected_step = original.model_copy(
        update={
            "facts": {
                **original.facts,
                "verified_availability_reference": True,
                "availability_reference_option_ref": "opt_2",
            }
        }
    )
    turn = replace(turn, plan=TurnPlan(steps=[selected_step]))
    verified = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=turn,
        previous_read_context=previous,
    )
    assert verified is not None
    assert [
        item["slot"]["start_time_24h"]
        for item in verified["availability_reference_options"]
    ] == ["17:00", "17:15"]

    updated = _availability_reference_context_from_turn(
        turn,
        previous_context=previous,
        verified_read_context=verified,
    )
    assert updated is not None
    assert [
        item["slot"]["start_time_24h"]
        for item in updated["availability_reference_options"]
    ] == ["17:00", "17:15"]
    assert "last_selected_option_ref" not in updated



def test_multiservice_availability_context_preserves_all_displayed_service_memberships() -> None:
    first = _availability_turn_for_context(date_value="2026-10-10", times=["19:00", "20:00"])
    second = _availability_turn_for_context(date_value="2026-10-10", times=["20:00"])
    second_operation = second.understanding.operations[0].model_copy(
        update={
            "entities": second.understanding.operations[0].entities.model_copy(
                update={"service": EntityReference(ref="S2")}
            )
        }
    )
    second_step = second.plan.steps[0].model_copy(
        update={
            "operation_index": 1,
            "facts": {**second.plan.steps[0].facts, "service_id": "service-bikini"},
            "reads": [
                request.model_copy(
                    update={"parameters": {**request.parameters, "service_id": "service-bikini"}}
                )
                for request in second.plan.steps[0].reads
            ],
        }
    )
    second_outcome = second.outcomes[0].model_copy(
        update={
            "facts": {
                **second.outcomes[0].facts,
                "availability": {
                    **second.outcomes[0].facts["availability"],
                    "service_name": "Bikini Laser",
                },
            }
        }
    )
    second_slots = []
    for slot in second.traces[0].availability_slots:
        row = dict(slot)
        row["service_id"] = "service-bikini"
        row["service_name"] = "Bikini Laser"
        second_slots.append(row)
    second_trace = replace(
        second.traces[0],
        operation_index=1,
        outcome=second_outcome,
        availability_slots=tuple(second_slots),
    )
    combined = V2OrchestratedTurn(
        understanding=TiaTurnUnderstanding(
            operations=[first.understanding.operations[0], second_operation]
        ),
        plan=TurnPlan(steps=[first.plan.steps[0], second_step]),
        traces=(first.traces[0], second_trace),
        outcomes=(first.outcomes[0], second_outcome),
        reply="grouped availability",
        responder_model=None,
        active_task=BookingTaskState(
            status="awaiting_choice",
            write_authorization=WriteAuthorization(operation="booking", authorized=False),
            constraints=CustomerConstraints(service_id="service-bikini"),
            requested_service_ids=[SERVICE_ID, "service-bikini"],
        ),
        persisted_task=None,
        pending_write=None,
    )

    context = _verified_read_context_from_turn(
        None,
        workspace=SimpleNamespace(id="workspace"),
        turn=combined,
    )

    assert context is not None
    options = context["availability_reference_options"]
    assert {item["slot"]["service_id"] for item in options} == {
        SERVICE_ID,
        "service-bikini",
    }
    assert context["requested_service_ids"] == [SERVICE_ID, "service-bikini"]



def _grouped_reference_side_turn(
    task: BookingTaskState,
    operation_type: str,
) -> V2OrchestratedTurn:
    operation = TurnOperation(
        type=operation_type,
        entities=TurnEntities(),
        execution_intent="informational",
    )
    step = PlanStep(
        operation_index=0,
        operation_type=operation_type,
        disposition="read",
        reads=[ReadRequest(kind="service_catalog_set")],
        response_goal="answer_price" if operation_type == "pricing" else "answer_service",
    )
    return V2OrchestratedTurn(
        understanding=TiaTurnUnderstanding(operations=[operation]),
        plan=TurnPlan(steps=[step]),
        traces=(),
        outcomes=(),
        reply="side answer",
        responder_model=None,
        active_task=task,
        persisted_task=None,
        pending_write=None,
    )


def _grouped_reference_context() -> dict[str, object]:
    return {
        "operation_type": "availability",
        "requested_service_ids": [SERVICE_ID, "service-bikini"],
        "multi_service_single_appointment": True,
        "date": {"mode": "exact", "start_date": "2026-10-10", "end_date": None},
        "availability_reference_options": [
            {
                "option_ref": "opt_1",
                "index": 1,
                "service_id": SERVICE_ID,
                "start_time_24h": "20:00",
            },
            {
                "option_ref": "opt_2",
                "index": 2,
                "service_id": "service-bikini",
                "start_time_24h": "20:00",
            },
        ],
    }


def test_h3_r1_long_side_question_chain_preserves_grouped_selection_context() -> None:
    task = BookingTaskState(
        status="awaiting_choice",
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
        constraints=CustomerConstraints(service_id="service-bikini"),
        requested_service_ids=[SERVICE_ID, "service-bikini"],
    )
    context = _grouped_reference_context()

    for operation_type in ("doctor_info", "clinic_info", "pricing"):
        context = _availability_reference_context_from_turn(
            _grouped_reference_side_turn(task, operation_type),
            previous_context=context,
            verified_read_context=None,
        )
        assert context is not None
        assert context["requested_service_ids"] == [SERVICE_ID, "service-bikini"]
        assert {
            item["service_id"]
            for item in context["availability_reference_options"]
            if isinstance(item, dict)
        } == {SERVICE_ID, "service-bikini"}


def test_h3_r3_pricing_side_question_does_not_stale_grouped_selection_context() -> None:
    task = BookingTaskState(
        status="awaiting_choice",
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
        constraints=CustomerConstraints(service_id="service-bikini"),
        requested_service_ids=[SERVICE_ID, "service-bikini"],
    )
    before = _grouped_reference_context()
    after = _availability_reference_context_from_turn(
        _grouped_reference_side_turn(task, "pricing"),
        previous_context=before,
        verified_read_context=None,
    )

    assert after == before


def test_availability_reference_context_preserves_verified_branch_scope() -> None:
    turn = SimpleNamespace(
        plan=TurnPlan(steps=[]),
        outcomes=(TurnOutcome(status="answered", response_goal="present_availability"),),
    )
    updated = _availability_reference_context_from_turn(
        turn,
        previous_context=None,
        verified_read_context={
            "availability_reference_options": [{"option_ref": "opt_1"}],
            "branch_id": "branch-nasr-city",
        },
    )
    assert updated is not None
    assert updated["branch_id"] == "branch-nasr-city"


def test_new_search_merges_typed_time_and_branch_into_active_booking() -> None:
    context = build_semantic_context(
        {
            "services": [{"id": SERVICE_ID, "name": "HydraFacial"}],
            "branches": [{"id": "branch-nasr-city", "name": "Nasr City"}],
        }
    )
    context = with_safe_availability_reference_context(
        context,
        availability_context={
            "availability_reference_options": [
                {
                    "option_ref": "opt_1",
                    "start_local": "2026-10-10 18:00",
                    "end_local": "2026-10-10 18:30",
                }
            ],
            "service_id": SERVICE_ID,
            "branch_id": "branch-nasr-city",
        },
    )
    model_input = {
        **context.model_input,
        "active_task": {"task_type": "booking", "status": "collecting"},
        "availability_followup_intent": {
            "action": "new_search",
            "time_constraint": {
                "mode": "after",
                "start_time": "18:00",
                "end_time": None,
            },
        },
    }
    context = replace(context, model_input=model_input)
    operation = TurnOperation(
        type="book",
        entities=TurnEntities(),
        execution_intent="execute",
        continues_previous=False,
        active_task_relationship="unspecified",
    )
    merged = merge_presented_availability_context(
        TiaTurnUnderstanding(operations=[operation]),
        context,
    )
    result = merged.operations[0]
    assert result.continues_previous is True
    assert result.entities.branch is not None
    assert result.entities.branch.ref == context.model_input["presented_availability"]["branch_ref"]
    assert result.entities.time is not None
    assert result.entities.time.mode == "after"
    assert result.entities.time.start_time == "18:00"


def test_selected_displayed_availability_inherits_verified_branch_for_booking() -> None:
    context = build_semantic_context(
        {
            "services": [{"id": SERVICE_ID, "name": "HydraFacial"}],
            "branches": [{"id": "branch-nasr-city", "name": "Nasr City"}],
        }
    )
    context = with_safe_availability_reference_context(
        context,
        availability_context={
            "availability_reference_options": [
                {
                    "option_ref": "opt_1",
                    "start_local": "2026-10-10 18:00",
                    "end_local": "2026-10-10 18:30",
                }
            ],
            "service_id": SERVICE_ID,
            "branch_id": "branch-nasr-city",
        },
    )
    operation = TurnOperation(
        type="book",
        entities=TurnEntities(),
        selection=Selection(kind="ref", ref="opt_1"),
        execution_intent="execute",
    )
    merged = merge_presented_availability_context(
        TiaTurnUnderstanding(operations=[operation]),
        context,
    )
    result = merged.operations[0]
    assert result.entities.branch is not None
    assert result.entities.branch.ref == context.model_input["presented_availability"]["branch_ref"]
