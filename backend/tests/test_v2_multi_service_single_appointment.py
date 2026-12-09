from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest

import app.services.agent_v2.multi_service_booking as multi_service_booking
from app.agents.v2.semantic_context import build_semantic_context
from app.agents.v2.turn_contract import (
    DateConstraint,
    EntityReference,
    TiaTurnUnderstanding,
    TimeConstraint,
    TurnEntities,
    TurnOperation,
)
from app.services.agent_v2.multi_service_booking import (
    AdditionalServiceResolution,
    execute_booking_proposal,
    select_main_service_id,
)
from app.services.agent_v2.planner import (
    PlannerContext,
    PlanStep,
    TurnPlan,
    WriteIntent,
    plan_turn,
)
from app.services.agent_v2.state import (
    BookingProposal,
    BookingTaskState,
    CustomerConstraints,
    WriteAuthorization,
)
from app.services.agent_v2.state_rules import (
    apply_booking_requested_services_change,
    attach_booking_proposal,
    booking_proposal_is_current,
    invalidate_booking_proposal,
)
from app.services.agent_v2.turn_normalization import (
    collapse_booking_service_sets,
    guard_multiple_booking_writes,
    merge_same_visit_booking_operations,
    tag_booking_service_sets,
)

NOW = datetime(2026, 10, 11, 16, 0, tzinfo=UTC)
PATIENT_ID = "11111111-1111-1111-1111-111111111111"
BRANCH_ID = "22222222-2222-2222-2222-222222222222"
DOCTOR_ID = "33333333-3333-3333-3333-333333333333"
UNDERARM = "44444444-4444-4444-4444-444444444444"
BIKINI = "55555555-5555-5555-5555-555555555555"
COMBO = "66666666-6666-6666-6666-666666666666"
FULL_ARMS = "77777777-7777-7777-7777-777777777777"


def _catalog() -> dict[str, object]:
    return {
        "services": [
            {"id": UNDERARM, "name": "Underarm", "duration_minutes": 20, "operational_category": "dermatology"},
            {"id": BIKINI, "name": "Bikini", "duration_minutes": 25, "operational_category": "dermatology"},
            {"id": COMBO, "name": "Underarm + Bikini", "duration_minutes": 45, "operational_category": "dermatology"},
            {"id": FULL_ARMS, "name": "Full Arms", "duration_minutes": 30, "operational_category": "dermatology"},
        ],
        "branches": [{"id": BRANCH_ID, "name": "New Cairo"}],
        "doctors": [
            {
                "id": DOCTOR_ID,
                "name": "Doctor",
                "service_ids": [UNDERARM, BIKINI, COMBO, FULL_ARMS],
                "branch_ids": [BRANCH_ID],
            }
        ],
    }


def _proposal(*, services: list[str] | None = None) -> BookingProposal:
    service_ids = services or [COMBO, FULL_ARMS]
    main = select_main_service_id(_catalog(), service_ids)
    return BookingProposal(
        proposal_id="proposal-1",
        patient_id=PATIENT_ID,
        service_ids=service_ids,
        main_service_id=main,
        additional_service_ids=[item for item in service_ids if item != main],
        branch_id=BRANCH_ID,
        doctor_id=DOCTOR_ID,
        start_at=NOW + timedelta(days=2),
        end_at=NOW + timedelta(days=2, minutes=45),
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=15),
    )


def _task(*, proposal: BookingProposal | None = None) -> BookingTaskState:
    service_ids = list(proposal.service_ids) if proposal is not None else [COMBO, FULL_ARMS]
    task = BookingTaskState(
        write_authorization=WriteAuthorization(
            operation="booking",
            authorized=True,
            source_turn_id="turn-1",
            granted_at=NOW,
        ),
        constraints=CustomerConstraints(service_id=COMBO, branch_id=BRANCH_ID, doctor_id=DOCTOR_ID),
        requested_service_ids=service_ids,
    )
    return attach_booking_proposal(task, proposal=proposal) if proposal is not None else task


def test_longest_service_is_main_and_request_order_breaks_ties() -> None:
    assert select_main_service_id(_catalog(), [FULL_ARMS, COMBO, UNDERARM]) == COMBO
    tied = {
        "services": [
            {"id": UNDERARM, "duration_minutes": 45},
            {"id": BIKINI, "duration_minutes": 45},
        ]
    }
    assert select_main_service_id(tied, [BIKINI, UNDERARM]) == BIKINI


def test_real_interpreter_combo_only_set_with_ref_is_preserved_as_service_set() -> None:
    semantic = build_semantic_context(_catalog())
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(
                        ref="S3",
                        candidate_refs=[],
                        candidate_mode="set",
                    )
                ),
                execution_intent="execute",
            )
        ],
        safety_signals=[],
    )

    collapsed, service_sets = collapse_booking_service_sets(
        turn,
        semantic_context=semantic,
        catalog=_catalog(),
    )

    assert service_sets == {}
    service = collapsed.operations[0].entities.service
    assert service is not None
    assert semantic.resolve(service.ref, expected_kind="service") == COMBO
    assert service.candidate_refs == []
    assert service.candidate_mode == "ambiguous"


def test_combo_only_set_stays_one_canonical_service() -> None:
    context = build_semantic_context(_catalog())
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(
                        candidate_refs=["S3"],
                        candidate_mode="set",
                    )
                ),
                execution_intent="execute",
            )
        ],
        safety_signals=[],
    )
    collapsed, sets = collapse_booking_service_sets(
        turn,
        semantic_context=context,
        catalog=_catalog(),
    )
    assert sets == {}
    service = collapsed.operations[0].entities.service
    assert service is not None
    assert context.resolve(service.ref, expected_kind="service") == COMBO
    assert service.candidate_refs == []
    assert service.candidate_mode == "ambiguous"


def test_combo_plus_full_arms_selects_combo_as_main_without_duplication() -> None:
    context = build_semantic_context(_catalog())
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(
                        candidate_refs=["S3", "S4"],
                        candidate_mode="set",
                    )
                ),
                execution_intent="execute",
            )
        ],
        safety_signals=[],
    )
    collapsed, sets = collapse_booking_service_sets(
        turn,
        semantic_context=context,
        catalog=_catalog(),
    )
    assert sets == {0: [COMBO, FULL_ARMS]}
    assert collapsed.operations[0].entities.service is not None
    assert context.resolve(collapsed.operations[0].entities.service.ref, expected_kind="service") == COMBO




def test_preserve_group_cannot_narrow_current_requested_service_set() -> None:
    context = build_semantic_context(_catalog())
    task = _task()
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(
                        ref="S4",
                        candidate_mode="set",
                    )
                ),
                execution_intent="execute",
                active_task_relationship="continue",
                grouped_booking_action="preserve_group",
            )
        ],
        safety_signals=[],
    )

    collapsed, sets = collapse_booking_service_sets(
        turn,
        semantic_context=context,
        catalog=_catalog(),
        active_task=task,
    )

    assert sets == {0: [COMBO, FULL_ARMS]}
    service = collapsed.operations[0].entities.service
    assert service is not None
    assert context.resolve(service.ref, expected_kind="service") == COMBO


def test_remove_other_components_preserves_request_order_of_retained_services() -> None:
    context = build_semantic_context(_catalog())
    task = BookingTaskState(
        write_authorization=WriteAuthorization(
            operation="booking",
            authorized=True,
            source_turn_id="turn-order",
            granted_at=NOW,
        ),
        constraints=CustomerConstraints(service_id=COMBO),
        requested_service_ids=[UNDERARM, COMBO, FULL_ARMS],
    )
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(
                        candidate_refs=["S4", "S3"],
                        candidate_mode="set",
                    )
                ),
                execution_intent="execute",
                active_task_relationship="continue",
                grouped_booking_action="remove_other_components",
            )
        ],
        safety_signals=[],
    )

    collapsed, sets = collapse_booking_service_sets(
        turn,
        semantic_context=context,
        catalog=_catalog(),
        active_task=task,
    )

    assert sets == {0: [COMBO, FULL_ARMS]}
    service = collapsed.operations[0].entities.service
    assert service is not None
    assert context.resolve(service.ref, expected_kind="service") == COMBO


def test_single_grounded_service_set_is_equivalent_to_single_ref_without_group_proposal() -> None:
    context = build_semantic_context(_catalog())
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(
                        candidate_refs=["S4"],
                        candidate_mode="set",
                    )
                ),
                execution_intent="execute",
            )
        ],
        safety_signals=[],
    )

    collapsed, service_sets = collapse_booking_service_sets(
        turn,
        semantic_context=context,
        catalog=_catalog(),
        active_task=None,
    )

    assert service_sets == {}
    service = collapsed.operations[0].entities.service
    assert service is not None
    assert context.resolve(service.ref, expected_kind="service") == FULL_ARMS
    assert service.candidate_refs == []
    assert service.candidate_mode == "ambiguous"


def test_explicit_combo_replacement_does_not_retain_covered_atomic_services() -> None:
    context = build_semantic_context(_catalog())
    task = BookingTaskState(
        write_authorization=WriteAuthorization(
            operation="booking",
            authorized=True,
            source_turn_id="turn-combo",
            granted_at=NOW,
        ),
        constraints=CustomerConstraints(service_id=BIKINI),
        requested_service_ids=[UNDERARM, BIKINI],
    )
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(ref="S3", candidate_mode="set")
                ),
                execution_intent="execute",
                active_task_relationship="continue",
                grouped_booking_action="remove_other_components",
            )
        ],
        safety_signals=[],
    )

    _, sets = collapse_booking_service_sets(
        turn,
        semantic_context=context,
        catalog=_catalog(),
        active_task=task,
    )

    assert sets == {0: [COMBO]}

def test_legacy_same_visit_operations_are_merged_before_planning() -> None:
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(service=EntityReference(ref="S3")),
                execution_intent="execute",
            ),
            TurnOperation(
                type="book",
                entities=TurnEntities(service=EntityReference(ref="S4")),
                execution_intent="execute",
            ),
        ],
        safety_signals=[],
    )
    merged = merge_same_visit_booking_operations(turn)
    assert len(merged.operations) == 1
    service = merged.operations[0].entities.service
    assert service is not None
    assert service.candidate_mode == "set"
    assert service.candidate_refs == ["S3", "S4"]


def test_real_interpreter_scheduling_entities_are_hashable_for_same_visit_merge() -> None:
    shared_entities = {
        "doctor": EntityReference(ref="D1"),
        "branch": EntityReference(ref="B1"),
        "date": DateConstraint(mode="exact", start_date="2026-10-13"),
        "time": TimeConstraint(mode="exact", start_time="11:00"),
    }
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    service=EntityReference(ref=service_ref),
                    **shared_entities,
                ),
                execution_intent="execute",
            )
            for service_ref in ("S3", "S4")
        ],
        safety_signals=[],
    )

    merged = merge_same_visit_booking_operations(turn)

    assert len(merged.operations) == 1
    service = merged.operations[0].entities.service
    assert service is not None
    assert service.candidate_refs == ["S3", "S4"]

def test_multiple_booking_write_fallback_fails_closed() -> None:
    steps = [
        PlanStep(
            operation_index=index,
            operation_type="book",
            disposition="read",
            write_intent=WriteIntent(
                kind="booking",
                authorized=True,
                parameters={"service_id": service_id},
            ),
        )
        for index, service_id in enumerate((COMBO, FULL_ARMS))
    ]
    guarded = guard_multiple_booking_writes(TurnPlan(steps=steps))
    assert len(guarded.steps) == 1
    assert guarded.steps[0].disposition == "clarify"
    assert guarded.steps[0].write_intent is None
    assert guarded.steps[0].facts["multiple_appointment_write_blocked"] is True


def test_service_correction_replaces_set_and_invalidates_proposal() -> None:
    task = _task(proposal=_proposal())
    assert task.proposal is not None
    corrected = apply_booking_requested_services_change(task, service_ids=[COMBO])
    assert corrected.requested_service_ids == [COMBO]
    assert corrected.proposal is None
    assert corrected.grouped is None
    assert FULL_ARMS not in corrected.requested_service_ids


def test_edit_invalidates_proposal_version() -> None:
    task = _task(proposal=_proposal())
    assert task.proposal is not None
    assert booking_proposal_is_current(
        task,
        proposal_id=task.proposal.proposal_id,
        now=NOW + timedelta(minutes=1),
    )
    edited = invalidate_booking_proposal(task)
    assert edited.proposal is None
    assert edited.version == task.version + 1


def test_text_confirmation_binds_current_server_proposal_without_rebuilding() -> None:
    context = build_semantic_context(_catalog())
    task = _task(proposal=_proposal())
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="confirm_booking_proposal",
                entities=TurnEntities(),
                execution_intent="execute",
            )
        ],
        safety_signals=[],
    )
    plan = plan_turn(
        turn,
        PlannerContext(
            semantic_context=context,
            active_task=task,
            now=NOW + timedelta(minutes=1),
        ),
    )
    step = plan.steps[0]
    assert step.disposition == "write_ready"
    assert step.reads == []
    assert step.write_intent is not None
    assert step.write_intent.kind == "booking_proposal"
    assert step.write_intent.parameters["proposal_id"] == task.proposal.proposal_id
    snapshot = step.write_intent.parameters["proposal"]
    assert isinstance(snapshot, dict)
    assert snapshot["service_ids"] == [COMBO, FULL_ARMS]
    assert snapshot["main_service_id"] == COMBO


def test_tagged_plan_keeps_ordered_service_set_in_backend_facts() -> None:
    step = PlanStep(
        operation_index=0,
        operation_type="book",
        disposition="read",
        write_intent=WriteIntent(
            kind="booking",
            authorized=True,
            parameters={"service_id": COMBO},
        ),
    )
    tagged = tag_booking_service_sets(
        TurnPlan(steps=[step]),
        service_sets={0: [COMBO, FULL_ARMS]},
    )
    assert tagged.steps[0].facts["requested_service_ids"] == [COMBO, FULL_ARMS]
    assert tagged.steps[0].facts["booking_proposal_required"] is True


def test_proposal_executor_creates_one_appointment_then_additional_rows(monkeypatch) -> None:
    proposal = _proposal()
    appointment = SimpleNamespace(
        id=UUID("88888888-8888-8888-8888-888888888888"),
        service_id=UUID(COMBO),
        status="pending",
        duration_minutes=45,
    )
    created: list[str] = []

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.resolve_additional_services",
        lambda *_args, **_kwargs: [
            AdditionalServiceResolution(service_id=UUID(FULL_ARMS), device_key=None)
        ],
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.resolve_booking_package",
        lambda *_args, **_kwargs: SimpleNamespace(
            package_id=None,
            package_used=False,
            package_name=None,
        ),
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking._main_appointment_device_key",
        lambda *_args, **_kwargs: None,
    )

    def fake_create(*_args, **_kwargs):
        created.append("appointment")
        return appointment

    def fake_add(*_args, **kwargs):
        created.append(f"additional:{kwargs['service_id']}")
        return SimpleNamespace(
            id=UUID("99999999-9999-9999-9999-999999999999"),
            service_id=kwargs["service_id"],
        )

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.create_appointment_operation",
        fake_create,
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.add_additional_service",
        fake_add,
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking._validate_proposal_visit_category",
        lambda *_args, **_kwargs: None,
    )

    result = execute_booking_proposal(
        SimpleNamespace(),
        workspace=SimpleNamespace(id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")),
        patient=SimpleNamespace(id=UUID(PATIENT_ID), status="active"),
        proposal=proposal,
        idempotency_key="test-proposal",
    )
    assert created == ["appointment", f"additional:{FULL_ARMS}"]
    assert result["main_service_id"] == COMBO
    assert result["additional_service_ids"] == [FULL_ARMS]
    assert result["reserved_duration_minutes"] == 45



def test_replacement_final_set_executes_one_appointment_without_removed_service(monkeypatch) -> None:
    proposal = _proposal(services=[UNDERARM, FULL_ARMS])
    assert proposal.main_service_id == FULL_ARMS
    assert BIKINI not in proposal.service_ids
    appointment = SimpleNamespace(
        id=UUID("88888888-8888-8888-8888-888888888888"),
        service_id=UUID(FULL_ARMS),
        status="pending",
        duration_minutes=30,
    )
    created: list[str] = []

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.resolve_additional_services",
        lambda *_args, **_kwargs: [
            AdditionalServiceResolution(service_id=UUID(UNDERARM), device_key=None)
        ],
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.resolve_booking_package",
        lambda *_args, **_kwargs: SimpleNamespace(
            package_id=None,
            package_used=False,
            package_name=None,
        ),
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking._main_appointment_device_key",
        lambda *_args, **_kwargs: None,
    )

    def fake_create(*_args, **_kwargs):
        created.append(f"appointment:{FULL_ARMS}")
        return appointment

    def fake_add(*_args, **kwargs):
        created.append(f"additional:{kwargs['service_id']}")
        return SimpleNamespace(
            id=UUID("99999999-9999-9999-9999-999999999999"),
            service_id=kwargs["service_id"],
        )

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.create_appointment_operation",
        fake_create,
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.add_additional_service",
        fake_add,
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking._validate_proposal_visit_category",
        lambda *_args, **_kwargs: None,
    )

    result = execute_booking_proposal(
        SimpleNamespace(),
        workspace=SimpleNamespace(id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")),
        patient=SimpleNamespace(id=UUID(PATIENT_ID), status="active"),
        proposal=proposal,
        idempotency_key="replacement-final-set",
    )

    assert proposal.service_ids == [UNDERARM, FULL_ARMS]
    assert created == [f"appointment:{FULL_ARMS}", f"additional:{UNDERARM}"]
    assert not any(BIKINI in item for item in created)
    assert result["main_service_id"] == FULL_ARMS
    assert result["additional_service_ids"] == [UNDERARM]


def test_d6_grouped_explicit_pm_executes_one_pending_appointment_with_shared_visit_device(monkeypatch) -> None:
    explicit_pm_start = datetime(2026, 10, 15, 13, 15, tzinfo=UTC)
    proposal = _proposal().model_copy(
        update={
            "start_at": explicit_pm_start,
            "end_at": explicit_pm_start + timedelta(minutes=45),
            "device_key": "candela",
            "additional_service_device_keys": {FULL_ARMS: "candela"},
        }
    )
    appointment = SimpleNamespace(
        id=UUID("88888888-8888-8888-8888-888888888888"),
        service_id=UUID(COMBO),
        status="pending",
        duration_minutes=45,
        start_at=explicit_pm_start,
        laser_device_key="candela",
    )
    created: list[tuple[str, object]] = []

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.resolve_additional_services",
        lambda *_args, **_kwargs: [
            AdditionalServiceResolution(service_id=UUID(FULL_ARMS), device_key="candela")
        ],
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.resolve_booking_package",
        lambda *_args, **_kwargs: SimpleNamespace(
            package_id=None, package_used=False, package_name=None
        ),
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking._main_appointment_device_key",
        lambda *_args, **_kwargs: "candela",
    )

    def fake_create(*_args, **kwargs):
        created.append(("appointment", kwargs.get("requested_start_at")))
        return appointment

    def fake_add(*_args, **kwargs):
        created.append((f"additional:{kwargs['service_id']}", kwargs.get("laser_device_key")))
        return SimpleNamespace(
            id=UUID("99999999-9999-9999-9999-999999999999"),
            service_id=kwargs["service_id"],
        )

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.create_appointment_operation", fake_create
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.add_additional_service", fake_add
    )

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking._validate_proposal_visit_category",
        lambda *_args, **_kwargs: None,
    )

    result = execute_booking_proposal(
        SimpleNamespace(),
        workspace=SimpleNamespace(id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")),
        patient=SimpleNamespace(id=UUID(PATIENT_ID), status="active"),
        proposal=proposal,
        idempotency_key="d6-grouped-explicit-pm",
    )

    assert proposal.service_ids == [COMBO, FULL_ARMS]
    assert proposal.start_at == explicit_pm_start
    assert created == [
        ("appointment", explicit_pm_start),
        (f"additional:{FULL_ARMS}", "candela"),
    ]
    assert appointment.status == "pending"
    assert appointment.laser_device_key == "candela"
    assert result["main_service_id"] == COMBO
    assert result["additional_service_ids"] == [FULL_ARMS]

@pytest.mark.parametrize("additional_device", ["candela", "prime_lase"])
def test_ra6_confirmation_creates_one_bikini_appointment_plus_underarm(monkeypatch, additional_device) -> None:
    proposal = _proposal(services=[UNDERARM, BIKINI]).model_copy(
        update={
            "device_key": "candela",
            "additional_service_device_keys": {UNDERARM: additional_device},
        }
    )
    assert proposal.main_service_id == BIKINI
    assert proposal.additional_service_ids == [UNDERARM]
    appointment = SimpleNamespace(
        id=UUID("88888888-8888-8888-8888-888888888888"),
        service_id=UUID(BIKINI),
        status="pending",
        duration_minutes=25,
        laser_device_key="candela",
    )
    created: list[tuple[str, object]] = []

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.resolve_additional_services",
        lambda *_args, **_kwargs: [
            AdditionalServiceResolution(service_id=UUID(UNDERARM), device_key=additional_device)
        ],
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.resolve_booking_package",
        lambda *_args, **_kwargs: SimpleNamespace(
            package_id=None, package_used=False, package_name=None
        ),
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking._main_appointment_device_key",
        lambda *_args, **_kwargs: "candela",
    )

    def fake_create(*_args, **kwargs):
        created.append(("appointment", kwargs.get("laser_device_key")))
        return appointment

    def fake_add(*_args, **kwargs):
        created.append((f"additional:{kwargs['service_id']}", kwargs.get("laser_device_key")))
        return SimpleNamespace(
            id=UUID("99999999-9999-9999-9999-999999999999"),
            service_id=kwargs["service_id"],
        )

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.create_appointment_operation", fake_create
    )
    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking.add_additional_service", fake_add
    )

    monkeypatch.setattr(
        "app.services.agent_v2.multi_service_booking._validate_proposal_visit_category",
        lambda *_args, **_kwargs: None,
    )

    result = execute_booking_proposal(
        SimpleNamespace(),
        workspace=SimpleNamespace(id=UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")),
        patient=SimpleNamespace(id=UUID(PATIENT_ID), status="active"),
        proposal=proposal,
        idempotency_key="ra6-confirmation",
    )

    assert created == [
        ("appointment", "candela"),
        (f"additional:{UNDERARM}", additional_device),
    ]
    assert result["main_service_id"] == BIKINI
    assert result["additional_service_ids"] == [UNDERARM]


def test_compound_booking_proposal_executes_all_visits_inside_one_savepoint(monkeypatch) -> None:
    from app.services.agent_v2.state import BookingProposalVisit

    first = BookingProposalVisit(
        service_ids=[UNDERARM],
        main_service_id=UNDERARM,
        branch_id=BRANCH_ID,
        doctor_id=DOCTOR_ID,
        start_at=NOW + timedelta(days=1),
        end_at=NOW + timedelta(days=1, minutes=20),
    )
    second = BookingProposalVisit(
        service_ids=[BIKINI],
        main_service_id=BIKINI,
        branch_id=BRANCH_ID,
        doctor_id=DOCTOR_ID,
        start_at=NOW + timedelta(days=1, minutes=20),
        end_at=NOW + timedelta(days=1, minutes=45),
    )
    proposal = BookingProposal(
        proposal_id="aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb",
        patient_id=PATIENT_ID,
        service_ids=[UNDERARM, BIKINI],
        main_service_id=UNDERARM,
        additional_service_ids=[],
        branch_id=BRANCH_ID,
        doctor_id=DOCTOR_ID,
        start_at=first.start_at,
        end_at=first.end_at,
        visits=[first, second],
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=15),
    )

    class _Savepoint:
        def __init__(self):
            self.saw_exception = False
        def __enter__(self):
            return self
        def __exit__(self, exc_type, exc, tb):
            self.saw_exception = exc_type is not None
            return False

    class _Db:
        def __init__(self):
            self.savepoint = _Savepoint()
        def begin_nested(self):
            return self.savepoint

    db = _Db()
    calls = []
    def fake_execute(*_args, visit, **_kwargs):
        calls.append(visit.main_service_id)
        if len(calls) == 2:
            raise RuntimeError("second visit failed")
        return {
            "appointment_id": "appointment-1",
            "status": "pending",
            "main_service_id": visit.main_service_id,
            "additional_service_ids": [],
            "additional_service_row_ids": [],
            "reserved_duration_minutes": 20,
            "package_used": False,
        }
    monkeypatch.setattr(multi_service_booking, "_execute_booking_proposal_visit", fake_execute)

    with pytest.raises(RuntimeError, match="second visit failed"):
        multi_service_booking.execute_booking_proposal(
            db,
            workspace=SimpleNamespace(id="workspace"),
            patient=SimpleNamespace(id=PATIENT_ID, status="active"),
            proposal=proposal,
            idempotency_key="compound",
        )
    assert calls == [UNDERARM, BIKINI]
    assert db.savepoint.saw_exception is True


def _cross_device_catalog():
    catalog = _catalog()
    for row in catalog["services"]:
        if row["id"] in {UNDERARM, BIKINI}:
            row.update(
                operational_category="laser",
                requires_laser_device=True,
                laser_devices=[
                    {"device_key": "candela", "duration_minutes": 25, "price_minor": 10000},
                    {"device_key": "prime_lase", "duration_minutes": 40, "price_minor": 20000},
                ],
            )
    return catalog


def test_cross_device_main_selection_uses_effective_duration_and_stable_ties():
    catalog = _cross_device_catalog()
    services = [BIKINI, UNDERARM]
    mapping = {BIKINI: "candela", UNDERARM: "prime_lase"}
    assert select_main_service_id(catalog, services, service_device_keys=mapping) == UNDERARM
    assert multi_service_booking.category_group_duration_minutes(
        catalog, services, service_device_keys=mapping
    ) == 40
    assert select_main_service_id(
        catalog, services, service_device_keys={BIKINI: "candela", UNDERARM: "candela"}
    ) == BIKINI


@pytest.mark.parametrize("mapping", [
    {BIKINI: "candela"},
    {BIKINI: "candela", UNDERARM: "unknown"},
    {BIKINI: "candela", UNDERARM: "prime_lase", COMBO: "candela"},
])
def test_cross_device_selection_rejects_incomplete_or_unverified_pairs(mapping):
    with pytest.raises(multi_service_booking.MultiServiceBookingError):
        select_main_service_id(
            _cross_device_catalog(), [BIKINI, UNDERARM], service_device_keys=mapping
        )


@pytest.mark.parametrize("main_device", ["candela", None])
def test_proposal_roundtrip_and_resolution_preserves_independent_device(monkeypatch, main_device):
    data = _proposal(services=[UNDERARM, BIKINI]).model_dump()
    data.update(
        device_key=main_device,
        additional_service_device_keys={UNDERARM: "prime_lase"},
    )
    proposal = BookingProposal.model_validate(data)
    assert BookingProposal.model_validate_json(proposal.model_dump_json()) == proposal
    calls = []

    def validate(*args, **kwargs):
        calls.append(kwargs["device_key"])
        return AdditionalServiceResolution(kwargs["service_id"], kwargs["device_key"])

    monkeypatch.setattr(multi_service_booking, "validate_additional_service_compatibility", validate)
    items = multi_service_booking.resolve_additional_services(
        SimpleNamespace(), workspace=SimpleNamespace(), proposal=proposal
    )
    assert calls == ["prime_lase"]
    assert items == [AdditionalServiceResolution(UUID(UNDERARM), "prime_lase")]


def test_proposal_resolution_rejects_explicit_device_on_nonlaser(monkeypatch):
    data = _proposal(services=[UNDERARM, BIKINI]).model_dump()
    data.update(device_key="candela", additional_service_device_keys={UNDERARM: "prime_lase"})
    proposal = BookingProposal.model_validate(data)
    monkeypatch.setattr(
        multi_service_booking, "validate_additional_service_compatibility",
        lambda *args, **kwargs: AdditionalServiceResolution(kwargs["service_id"], None),
    )
    with pytest.raises(multi_service_booking.MultiServiceBookingError):
        multi_service_booking.resolve_additional_services(
            SimpleNamespace(), workspace=SimpleNamespace(), proposal=proposal
        )


@pytest.mark.parametrize("mapping", [{COMBO: "candela"}, {UNDERARM: ""}])
def test_proposal_rejects_unknown_service_or_empty_additional_device(mapping):
    from pydantic import ValidationError
    data = _proposal(services=[UNDERARM, BIKINI]).model_dump()
    data.update(device_key="candela", additional_service_device_keys=mapping)
    with pytest.raises(ValidationError):
        BookingProposal.model_validate(data)


def test_independent_device_selection_invalidates_old_proposal_even_when_main_unchanged():
    from app.services.agent_v2.state_executor import reconcile_booking_service_set_state

    catalog = _cross_device_catalog()
    data = _proposal(services=[UNDERARM, BIKINI]).model_dump()
    data.update(
        main_service_id=UNDERARM,
        additional_service_ids=[BIKINI],
        device_key="prime_lase",
        additional_service_device_keys={BIKINI: "prime_lase"},
    )
    proposal = BookingProposal.model_validate(data)
    task = _task(proposal=proposal).model_copy(update={
        "constraints": CustomerConstraints(service_id=UNDERARM, device_key="prime_lase"),
        "service_device_keys": {UNDERARM: "prime_lase", BIKINI: "prime_lase"},
    })
    task = task.model_copy(update={"derived": task.derived.model_copy(update={
        "availability_snapshot_id": "old-availability",
        "selected_slot_ref": "old-slot",
        "commercial_basis_presented_key": "old-price",
    })})
    mapping = {UNDERARM: "prime_lase", BIKINI: "candela"}
    changed = reconcile_booking_service_set_state(task, catalog=catalog, service_device_keys=mapping)
    assert changed.constraints.service_id == UNDERARM
    assert changed.constraints.device_key == "prime_lase"
    assert changed.service_device_keys == mapping
    assert changed.version == task.version + 1
    assert changed.proposal is None
    assert changed.option_snapshot is None
    assert changed.derived.availability_snapshot_id is None
    assert changed.derived.selected_slot_ref is None
    assert changed.derived.commercial_basis_presented_key is None
    assert reconcile_booking_service_set_state(changed, catalog=catalog, service_device_keys=mapping) is changed
