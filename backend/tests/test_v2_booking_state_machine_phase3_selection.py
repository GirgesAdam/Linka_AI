from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage

import app.services.agent_v2.stateful_test_harness as stateful_harness
from app.agents.v2.availability_reference_interpreter import (
    ReferenceDecision,
    ReferenceInterpretation,
)
from app.agents.v2.turn_contract import (
    DateConstraint,
    Selection,
    TiaTurnUnderstanding,
    TimeConstraint,
    TurnEntities,
    TurnOperation,
)
from app.services.agent_v2.orchestrator import (
    _attach_verified_booking_proposal_to_task,
    _prepare_booking_proposal,
    _verified_booking_selection_plan,
)
from app.services.agent_v2.planner import (
    PlanStep,
    ReadRequest,
    VerificationFacts,
    WriteIntent,
    advance_step_after_verification,
)
from app.services.agent_v2.read_executor import ReadExecutionBundle, ReadResult
from app.services.agent_v2.state import (
    BookingTaskState,
    CustomerConstraints,
    DerivedBookingState,
    OptionChoice,
    OptionSnapshot,
    WriteAuthorization,
)
from app.services.agent_v2.state_executor import apply_step_state
from app.services.agent_v2.state_persistence import _decode_flow_task, _task_namespace
from app.services.agent_v2.test_harness import V2FixtureEnvironment

NOW = datetime(2026, 9, 12, 15, 0, tzinfo=UTC)
A = "service-a"
B = "service-b"
DOCTOR = "doctor-1"
DEVICE = "device-1"
BRANCH = "branch-1"


def _catalog(*, grouped: bool = True, doctor_common: bool = True, device_common: bool = True):
    services = [
        {
            "id": A,
            "name": "Service A",
            "operational_category": "laser",
            "requires_laser_device": True,
            "duration_minutes": 15,
            "laser_devices": [
                {
                    "device_key": DEVICE,
                    "device_name": "Device 1",
                    "price_minor": 50_000,
                    "duration_minutes": 15,
                    "configured": True,
                }
            ],
        }
    ]
    if grouped:
        services.append(
            {
                "id": B,
                "name": "Service B",
                "operational_category": "laser",
                "requires_laser_device": True,
                "duration_minutes": 20,
                "laser_devices": [
                    {
                        "device_key": DEVICE if device_common else "device-2",
                        "device_name": "Device 1" if device_common else "Device 2",
                        "price_minor": 70_000,
                        "duration_minutes": 20,
                        "configured": True,
                    }
                ],
            }
        )
    return {
        "services": services,
        "doctors": [
            {
                "id": DOCTOR,
                "name": "Doctor 1",
                "service_ids": [A, B] if grouped and doctor_common else [A],
                "branch_ids": [BRANCH],
            }
        ],
        "branches": [{"id": BRANCH, "name": "Clinic"}],
        "appointments": [],
    }


def _slot(*, service_id: str = A, time: str = "20:00") -> dict[str, object]:
    return {
        "service_id": service_id,
        "branch_id": BRANCH,
        "doctor_id": DOCTOR,
        "device_key": DEVICE,
        "laser_device_key": DEVICE,
        "start_local": f"2026-09-12T{time}:00+03:00",
        "start_time_24h": time,
        "start_at": f"2026-09-12T{time}:00+03:00",
        "end_at": "2026-09-12T20:20:00+03:00",
        "doctor_name": "Doctor 1",
        "laser_device_name": "Device 1",
    }


def _task(*, grouped: bool = True, expired: bool = False, stale_version: bool = False):
    version = 4
    selected_service = A
    return BookingTaskState(
        status="awaiting_slot",
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
        constraints=CustomerConstraints(service_id=B if grouped else A, branch_id=BRANCH),
        requested_service_ids=[A, B] if grouped else [],
        option_snapshot=OptionSnapshot(
            snapshot_id="snapshot-1",
            purpose="booking_slot",
            task_version=version - 1 if stale_version else version,
            created_at=NOW - timedelta(minutes=5),
            expires_at=NOW - timedelta(seconds=1) if expired else NOW + timedelta(minutes=10),
            options=[OptionChoice(ref="slot-1", label="20:00", payload=_slot(service_id=selected_service))],
        ),
        version=version,
    )


def _context(*, grouped: bool = True, concrete: bool = True, services=None):
    option = {
        "option_ref": "opt_1",
        "index": 1,
        "concrete": concrete,
        "service_id": A,
        "start_time_24h": "20:00",
        "start_local": "2026-09-12T20:00:00+03:00",
        "end_local": "2026-09-12T20:00:00+03:00",
    }
    if concrete:
        option["slot"] = _slot(service_id=A)
    context = {
        "operation_type": "availability",
        "availability_reference_options": [option],
    }
    if grouped:
        context["requested_service_ids"] = services if services is not None else [A, B]
        context["multi_service_single_appointment"] = True
    return context


def _decision() -> ReferenceDecision:
    return ReferenceDecision(
        action="select_presented_option",
        option_ref="opt_1",
        exact_time=None,
        selection_scope="none",
    )


def _selection_plan(*, grouped: bool = True, catalog=None, context=None, task=None, selection_time="20:00"):
    return _verified_booking_selection_plan(
        task or _task(grouped=grouped),
        decision=_decision(),
        availability_context=context or _context(grouped=grouped),
        catalog=catalog or _catalog(grouped=grouped),
        selection_time=selection_time,
        now=NOW,
    )


def _operation() -> TurnOperation:
    return TurnOperation(
        type="book",
        entities=TurnEntities(),
        selection=Selection(kind="ref", ref="opt_1"),
        execution_intent="informational",
        active_task_relationship="continue",
        continues_previous=True,
    )


def test_single_and_grouped_concrete_options_use_same_fresh_verification_boundary() -> None:
    single = _selection_plan(grouped=False)
    grouped = _selection_plan(grouped=True)

    assert single is not None and grouped is not None
    for plan, _context_value in (single, grouped):
        step = plan.steps[0]
        assert step.facts["verified_booking_slot_selection"] is True
        assert step.facts["selected_option_ref"] == "opt_1"
        assert step.facts["booking_proposal_required"] is True
        assert step.facts["exact_time_requested"] is True
        assert step.write_intent is not None and step.write_intent.authorized is True
        assert step.write_intent.requires_verification is True
        assert [read.kind for read in step.reads] == ["availability"]
        assert step.state_action == "select_active"
    assert single[0].steps[0].facts["requested_service_ids"] == [A]
    assert grouped[0].steps[0].facts["requested_service_ids"] == [A, B]


def test_selection_fails_closed_for_stale_expired_compressed_or_wrong_clock() -> None:
    assert _selection_plan(task=_task(stale_version=True)) is None
    assert _selection_plan(task=_task(expired=True)) is None
    assert _selection_plan(context=_context(concrete=False), selection_time=None) is None

    assert _selection_plan(selection_time="08:00") is None


def test_group_scope_and_resource_incompatibility_do_not_progress_to_fresh_booking_write() -> None:
    assert _selection_plan(context=_context(services=[A])) is None

    doctor_rejected = _selection_plan(catalog=_catalog(doctor_common=False))
    assert doctor_rejected is not None
    doctor_step = doctor_rejected[0].steps[0]
    assert doctor_step.disposition == "clarify"
    assert doctor_step.clarification_field == "doctor"
    assert doctor_step.write_intent is None

    device_rejected = _selection_plan(catalog=_catalog(device_common=False))
    assert device_rejected is not None
    device_step = device_rejected[0].steps[0]
    assert device_step.disposition == "clarify"
    assert device_step.clarification_field == "device"
    assert device_step.write_intent is None


def test_marked_review_first_candidate_with_non_booking_operation_fails_closed() -> None:
    candidate = PlanStep(
        operation_index=0,
        operation_type="book",
        disposition="respond",
        write_intent=WriteIntent(
            kind="booking",
            authorized=False,
            parameters={"service_id": A},
            requires_verification=True,
        ),
        response_goal="booking_proposal",
        facts={
            "requested_service_ids": [A],
            "booking_proposal_required": True,
            "_verified_booking_proposal_candidate": True,
        },
    )
    prepared, proposal = _prepare_booking_proposal(
        candidate,
        operation=TurnOperation(
            type="availability",
            entities=TurnEntities(),
            execution_intent="informational",
        ),
        reads=ReadExecutionBundle(),
        current_task=_task(grouped=False),
        db=object(),
        workspace=SimpleNamespace(id="workspace", timezone="Africa/Cairo"),
        patient=SimpleNamespace(id="patient"),
        catalog=_catalog(grouped=False),
        now=NOW,
        turn_id="invalid-candidate-operation",
        additional_service_resolver=lambda _proposal: [],
    )

    assert proposal is None
    assert prepared.disposition == "blocked"
    assert prepared.write_intent is None
    assert prepared.response_goal == "clarification"
    assert prepared.facts["booking_proposal_candidate_invalid"] is True


def test_verified_review_first_proposal_builder_rejection_fails_closed() -> None:
    slot = _slot(service_id=A)
    reads = ReadExecutionBundle(
        results=[ReadResult(kind="availability", ok=True, payload={"slots": [slot]})],
        verification=VerificationFacts(
            exact_slot_match_count=1,
            verified_parameters={
                "service_id": A,
                "branch_id": BRANCH,
                "doctor_id": DOCTOR,
                "device_key": DEVICE,
                "start_at": slot["start_at"],
            },
        ),
    )
    candidate = PlanStep(
        operation_index=0,
        operation_type="book",
        disposition="respond",
        write_intent=WriteIntent(
            kind="booking",
            authorized=False,
            parameters={
                "service_id": A,
                "branch_id": BRANCH,
                "doctor_id": DOCTOR,
                "device_key": DEVICE,
                "start_at": slot["start_at"],
            },
            requires_verification=True,
        ),
        state_action="update_active",
        response_goal="booking_proposal",
        facts={
            "requested_service_ids": [A, B],
            "booking_proposal_required": True,
            "_verified_booking_proposal_candidate": True,
        },
    )

    prepared, proposal = _prepare_booking_proposal(
        candidate,
        operation=TurnOperation(
            type="book",
            entities=TurnEntities(),
            execution_intent="informational",
        ),
        reads=reads,
        current_task=_task(),
        db=object(),
        workspace=SimpleNamespace(id="workspace", timezone="Africa/Cairo"),
        patient=SimpleNamespace(id="patient"),
        catalog=_catalog(doctor_common=False),
        now=NOW,
        turn_id="proposal-rejected",
        additional_service_resolver=lambda _proposal: pytest.fail(
            "invalid proposal must reject before additional service resolution"
        ),
    )

    assert proposal is None
    assert prepared.disposition == "blocked"
    assert prepared.facts["booking_proposal_main_service_mismatch"] is True
    assert prepared.write_intent is None
    assert prepared.response_goal == "clarification"


def test_disappeared_slot_clears_old_authority_and_presents_only_fresh_alternatives() -> None:
    task = _task()
    planned = _selection_plan(task=task)
    assert planned is not None
    step = planned[0].steps[0]
    verification = VerificationFacts(exact_slot_match_count=0)
    advanced = advance_step_after_verification(step, verification)
    alternative = _slot(service_id=B, time="20:30")
    reads = ReadExecutionBundle(
        results=[
            ReadResult(
                kind="availability",
                ok=True,
                payload={"slots": [], "nearest_alternative_slots": [alternative]},
            )
        ],
        verification=verification,
    )
    transition = apply_step_state(
        task,
        step=advanced,
        operation=_operation(),
        reads=reads,
        now=NOW,
        turn_id="slot-disappeared",
        catalog=_catalog(),
    )
    state = transition.active_task
    assert isinstance(state, BookingTaskState)
    assert advanced.response_goal == "requested_time_unavailable"
    assert state.proposal is None
    assert state.derived.selected_slot_ref is None
    assert state.status == "awaiting_slot"
    assert state.option_snapshot is not None
    assert len(state.option_snapshot.options) == 1
    assert state.option_snapshot.options[0].payload["start_time_24h"] == "20:30"
    assert state.write_authorization.authorized is False


def test_disappeared_slot_without_alternatives_leaves_valid_collecting_state() -> None:
    task = _task()
    planned = _selection_plan(task=task)
    assert planned is not None
    step = planned[0].steps[0]
    verification = VerificationFacts(exact_slot_match_count=0)
    advanced = advance_step_after_verification(step, verification)
    reads = ReadExecutionBundle(
        results=[ReadResult(kind="availability", ok=True, payload={"slots": []})],
        verification=verification,
    )
    state = apply_step_state(
        task,
        step=advanced,
        operation=_operation(),
        reads=reads,
        now=NOW,
        turn_id="slot-gone",
        catalog=_catalog(),
    ).active_task
    assert isinstance(state, BookingTaskState)
    assert state.status == "collecting"
    assert state.option_snapshot is None
    assert state.derived.selected_slot_ref is None
    assert state.proposal is None
    assert state.write_authorization.authorized is False


def test_multiple_fresh_exact_matches_fail_closed_without_selected_authority() -> None:
    task = _task()
    planned = _selection_plan(task=task)
    assert planned is not None
    step = planned[0].steps[0]
    verification = VerificationFacts(exact_slot_match_count=2)
    advanced = advance_step_after_verification(step, verification)
    reads = ReadExecutionBundle(
        results=[
            ReadResult(
                kind="availability",
                ok=True,
                payload={"slots": [_slot(service_id=B), _slot(service_id=B)]},
            )
        ],
        verification=verification,
    )
    state = apply_step_state(
        task,
        step=advanced,
        operation=_operation(),
        reads=reads,
        now=NOW,
        turn_id="slot-ambiguous",
        catalog=_catalog(),
    ).active_task
    assert isinstance(state, BookingTaskState)
    assert advanced.disposition == "clarify"
    assert state.proposal is None
    assert state.derived.selected_slot_ref is None
    assert state.write_authorization.authorized is False


@pytest.mark.parametrize(
    ("execution_intent", "expected_goal"),
    [("informational", "booking_proposal"), ("execute", "booking_completed")],
)
def test_single_service_fresh_verification_respects_booking_authority(
    execution_intent: str,
    expected_goal: str,
) -> None:
    task = _task(grouped=False)
    planned = _selection_plan(grouped=False, task=task)
    assert planned is not None
    step = planned[0].steps[0]
    fresh_slot = _slot(service_id=A)
    verification = VerificationFacts(
        exact_slot_match_count=1,
        verified_parameters={
            "service_id": A,
            "branch_id": BRANCH,
            "doctor_id": DOCTOR,
            "device_key": DEVICE,
            "start_at": fresh_slot["start_at"],
        },
    )
    reads = ReadExecutionBundle(
        results=[ReadResult(kind="availability", ok=True, payload={"slots": [fresh_slot]})],
        verification=verification,
    )
    advanced = advance_step_after_verification(step, verification)
    operation = _operation().model_copy(update={"execution_intent": execution_intent})
    prepared, proposal = _prepare_booking_proposal(
        advanced,
        operation=operation,
        reads=reads,
        current_task=task,
        db=object(),
        workspace=SimpleNamespace(id="workspace", timezone="Africa/Cairo"),
        patient=SimpleNamespace(id="patient"),
        catalog=_catalog(grouped=False),
        now=NOW,
        turn_id="single-selected",
        additional_service_resolver=lambda _proposal: [],
    )
    assert proposal is not None
    if execution_intent == "execute":
        assert prepared.disposition == "write_ready"
        assert prepared.response_goal == expected_goal
        assert prepared.write_intent is not None
        assert prepared.write_intent.kind == "booking_proposal"
        assert prepared.write_intent.authorized is True
        return

    assert prepared.response_goal == expected_goal
    assert prepared.write_intent is None
    transitioned = apply_step_state(
        task,
        step=prepared,
        operation=operation,
        reads=reads,
        now=NOW,
        turn_id="single-selected",
        catalog=_catalog(grouped=False),
    ).active_task
    assert isinstance(transitioned, BookingTaskState)
    final = _attach_verified_booking_proposal_to_task(
        transitioned,
        proposal=proposal,
        selected_option_ref="opt_1",
        catalog=_catalog(grouped=False),
        timezone_name="Africa/Cairo",
    )
    assert final.status == "awaiting_confirmation"
    assert final.requested_service_ids == [A]
    assert final.proposal is not None
    assert final.proposal.service_ids == [A]
    assert final.derived.selected_slot_ref == "opt_1"
    assert final.constraints.time is not None and final.constraints.time.start_time == "20:00"
    assert final.write_authorization.authorized is False

    reloaded = _decode_flow_task(
        SimpleNamespace(
            entity_state={"agent_core_v2": _task_namespace(final)},
            flow_type="booking",
        )
    )
    assert isinstance(reloaded, BookingTaskState)
    assert reloaded.requested_service_ids == [A]
    assert reloaded.proposal is not None
    assert reloaded.proposal.service_ids == [A]

    # Semantic cancel_active represents a customer declining the pending proposal.
    decline_step = PlanStep(
        operation_index=0,
        operation_type="cancel_active",
        disposition="state_update",
        state_action="cancel_active",
        response_goal="active_task_cancelled",
    )
    declined = apply_step_state(
        reloaded,
        step=decline_step,
        operation=TurnOperation(
            type="cancel_active",
            execution_intent="informational",
            entities=TurnEntities(),
        ),
        reads=None,
        now=NOW,
        turn_id="single-declined",
        catalog=_catalog(grouped=False),
    )
    assert decline_step.write_intent is None
    assert declined.changed is True
    assert declined.active_task is None


@pytest.mark.parametrize("authorized", [False, True])
def test_stateful_h3_selection_reuses_production_boundary_and_respects_booking_authority(
    monkeypatch: pytest.MonkeyPatch,
    authorized: bool,
) -> None:
    base = V2FixtureEnvironment()
    catalog = deepcopy(base.catalog)
    catalog["primary_branch_id"] = "single-location"
    catalog["branches"] = [
        {
            "id": "single-location",
            "name": "Main Branch",
            "timezone": "Africa/Cairo",
            "working_hours": [
                {"weekday": weekday, "start": "10:00", "end": "22:00"}
                for weekday in range(7)
            ],
        }
    ]
    for doctor in catalog.get("doctors", []):
        if isinstance(doctor, dict):
            doctor["branch_ids"] = ["single-location"]
    env = V2FixtureEnvironment(
        catalog=catalog,
        clinic_info=deepcopy(base.clinic_info),
        profile=deepcopy(base.profile),
        history=deepcopy(base.history),
        slots=deepcopy(base.slots),
        package_offers=deepcopy(base.package_offers),
        refund_quotes=deepcopy(base.refund_quotes),
    )
    selected_slot = next(
        dict(row)
        for row in env.slots
        if row.get("service_id") == "svc-bikini"
        and row.get("doctor_id") == "doc-maryam"
        and row.get("laser_device_key") == "candela_gentle"
        and str(row.get("start_local") or "")[11:16] == "20:00"
    )
    task = BookingTaskState(
        status="awaiting_slot",
        write_authorization=WriteAuthorization(
            operation="booking",
            authorized=authorized,
            source_turn_id="booking-request" if authorized else None,
            granted_at=NOW if authorized else None,
        ),
        constraints=CustomerConstraints(
            service_id="svc-bikini",
            branch_id="single-location",
            doctor_id="doc-maryam",
            device_key="candela_gentle",
            date=DateConstraint(mode="exact", start_date="2026-09-12"),
        ),
        requested_service_ids=["svc-underarm", "svc-bikini"],
        service_device_keys={
            "svc-underarm": "candela_gentle",
            "svc-bikini": "candela_gentle",
        },
        option_snapshot=OptionSnapshot(
            snapshot_id="ra-h3-slot",
            purpose="booking_slot",
            task_version=4,
            created_at=NOW - timedelta(minutes=5),
            expires_at=NOW + timedelta(minutes=10),
            options=[OptionChoice(ref="slot-1", label="20:00", payload=selected_slot)],
        ),
        version=4,
    )
    reference_context = {
        "operation_type": "availability",
        "requested_service_ids": ["svc-underarm", "svc-bikini"],
        "multi_service_single_appointment": True,
        "date": {"mode": "exact", "start_date": "2026-09-12", "end_date": None},
        "availability_reference_options": [
            {
                "option_ref": "opt_1",
                "index": 1,
                "concrete": True,
                "service_id": "svc-bikini",
                "start_time_24h": "20:00",
                "start_local": selected_slot["start_local"],
                "slot": selected_slot,
            }
        ],
    }
    monkeypatch.setattr(
        stateful_harness,
        "interpret_availability_reference_turn",
        lambda **kwargs: ReferenceInterpretation(
            decision=ReferenceDecision(
                action="select_presented_option",
                option_ref="opt_1",
                exact_time=None,
                selection_scope="none",
            ),
            model_name="deterministic-test",
        ),
    )
    monkeypatch.setattr(
        stateful_harness,
        "interpret_customer_turn_v2",
        lambda **kwargs: pytest.fail("verified booking selection must bypass the full interpreter"),
    )

    result = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="?????? 8 ???? ??????")],
        local_now=NOW,
        timezone_name="Africa/Cairo",
        env=env,
        active_task=task,
        availability_reference_context=reference_context,
        simulate_writes=True,
        turn_id="ra-h3-phase3",
    )

    assert result.reference_action == "select_presented_option"
    assert result.selected_option_ref == "opt_1"
    assert result.full_interpreter_called is False
    assert "???? ??? ???? ??" not in result.reply
    if authorized:
        assert result.active_task is None
        assert result.outcomes[-1].response_goal == "booking_completed"
        assert result.traces[-1].simulated_write == "booking_proposal"
    else:
        assert isinstance(result.active_task, BookingTaskState)
        assert result.active_task.status == "awaiting_confirmation"
        assert result.active_task.requested_service_ids == ["svc-underarm", "svc-bikini"]
        assert result.active_task.constraints.doctor_id == "doc-maryam"
        assert result.active_task.constraints.device_key == "candela_gentle"
        assert result.active_task.constraints.date is not None
        assert result.active_task.constraints.date.start_date == "2026-09-12"
        assert result.active_task.constraints.time is not None
        assert result.active_task.constraints.time.start_time == "20:00"
        assert result.active_task.proposal is not None
        assert result.active_task.proposal.service_ids == ["svc-underarm", "svc-bikini"]
        assert result.active_task.proposal.doctor_id == "doc-maryam"
        assert result.active_task.proposal.device_key == "candela_gentle"
        assert result.active_task.proposal.start_at.isoformat() == "2026-09-12T20:00:00+03:00"
        assert result.outcomes[-1].response_goal == "booking_proposal"
        assert result.traces[-1].simulated_write is None
        assert result.active_task.write_authorization.authorized is False


def test_review_first_booking_revokes_prior_authority_then_explicit_proceed_revalidates_and_writes_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = _task(grouped=False).model_copy(
        update={
            "write_authorization": WriteAuthorization(
                operation="booking",
                authorized=True,
                source_turn_id="original-booking-request",
                granted_at=NOW - timedelta(minutes=5),
            ),
            "constraints": CustomerConstraints(
                service_id=A,
                doctor_id=DOCTOR,
                branch_id=BRANCH,
                device_key=DEVICE,
                date=DateConstraint(mode="exact", start_date="2026-09-12"),
                time=TimeConstraint(mode="exact", start_time="20:00"),
            ),
            "derived": DerivedBookingState(
                availability_snapshot_id="snapshot-1",
                commercial_basis_presented_key=f"{A}|{DEVICE}|standalone",
            ),
        }
    )
    def understanding(execution_intent: str) -> TiaTurnUnderstanding:
        return TiaTurnUnderstanding(
            operations=[
                TurnOperation(
                    type="book",
                    entities=TurnEntities(),
                    execution_intent=execution_intent,
                    active_task_relationship="continue",
                    continues_previous=True,
                )
            ]
        )

    understandings = iter([understanding("informational"), understanding("execute")])
    monkeypatch.setattr(
        stateful_harness,
        "interpret_customer_turn_v2",
        lambda **_kwargs: next(understandings),
    )
    monkeypatch.setattr(
        stateful_harness,
        "compose_v2_customer_reply",
        lambda **_kwargs: ("Deterministic test reply.", "deterministic-test"),
    )
    env = V2FixtureEnvironment(
        catalog=_catalog(grouped=False),
        slots=[_slot(service_id=A)],
    )

    review = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="عايزة أراجع تفاصيل الحجز قبل ما أأكد")],
        local_now=NOW,
        timezone_name="Africa/Cairo",
        env=env,
        active_task=task,
        simulate_writes=True,
        turn_id="review-before-confirmation",
    )

    assert isinstance(review.active_task, BookingTaskState)
    assert review.active_task.write_authorization.authorized is False
    assert review.active_task.write_authorization.source_turn_id is None
    assert review.active_task.proposal is None
    assert review.active_task.constraints.service_id == A
    assert review.active_task.constraints.date == DateConstraint(
        mode="exact", start_date="2026-09-12"
    )
    assert review.active_task.constraints.time == TimeConstraint(
        mode="exact", start_time="20:00"
    )
    assert any("availability" in trace.read_kinds for trace in review.traces)
    assert all(trace.simulated_write is None for trace in review.traces)

    proceed = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="تمام احجز")],
        local_now=NOW,
        timezone_name="Africa/Cairo",
        env=env,
        active_task=review.active_task,
        simulate_writes=True,
        turn_id="explicit-proceed-after-review",
    )

    assert proceed.active_task is None
    assert any("availability" in trace.read_kinds for trace in proceed.traces)
    assert sum(trace.simulated_write is not None for trace in proceed.traces) == 1
    assert proceed.traces[-1].simulated_write == "booking"
    assert proceed.outcomes[-1].response_goal == "booking_completed"


def test_explicit_booking_authority_survives_missing_date_and_writes_once_after_verified_continuation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = V2FixtureEnvironment()
    task = BookingTaskState(
        status="collecting",
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
        constraints=CustomerConstraints(
            service_id="svc-underarm",
            branch_id="single-location",
            doctor_id="doc-maryam",
            device_key="candela_gentle",
            time=TimeConstraint(mode="exact", start_time="20:00"),
        ),
        derived=DerivedBookingState(
            commercial_basis_presented_key="svc-underarm|candela_gentle|standalone",
            commercial_basis_presented_device_key="candela_gentle",
        ),
        version=3,
    )
    understandings = iter(
        [
            TiaTurnUnderstanding(
                operations=[
                    TurnOperation(
                        type="book",
                        execution_intent="execute",
                        active_task_relationship="continue",
                        continues_previous=True,
                        entities=TurnEntities(),
                    )
                ]
            ),
            TiaTurnUnderstanding(
                operations=[
                    TurnOperation(
                        type="continue_active",
                        execution_intent="execute",
                        active_task_relationship="continue",
                        continues_previous=True,
                        entities=TurnEntities(
                            date=DateConstraint(
                                mode="exact",
                                start_date="2026-09-12",
                            )
                        ),
                    )
                ]
            ),
        ]
    )
    monkeypatch.setattr(
        stateful_harness,
        "interpret_customer_turn_v2",
        lambda **kwargs: next(understandings),
    )

    def deterministic_reply(**kwargs: object) -> tuple[str, str]:
        outcomes = kwargs.get("outcomes", [])
        if any(
            getattr(outcome, "response_goal", None) == "booking_completed"
            for outcome in outcomes
        ):
            return "Your underarm appointment is booked.", "deterministic-test"
        return "What date would you like?", "deterministic-test"

    monkeypatch.setattr(stateful_harness, "compose_v2_customer_reply", deterministic_reply)

    first = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="Book the appointment")],
        local_now=NOW,
        timezone_name="Africa/Cairo",
        env=env,
        active_task=task,
        simulate_writes=True,
        turn_id="explicit-booking-missing-date",
    )

    assert isinstance(first.active_task, BookingTaskState)
    assert first.active_task.write_authorization.authorized is True
    assert first.active_task.write_authorization.source_turn_id == "explicit-booking-missing-date"
    assert first.active_task.constraints.service_id == "svc-underarm"
    assert first.active_task.constraints.date is None
    assert first.active_task.constraints.time == TimeConstraint(
        mode="exact",
        start_time="20:00",
    )
    assert first.outcomes[-1].status == "needs_input"
    assert first.outcomes[-1].response_goal == "clarification"
    assert first.outcomes[-1].facts["needed"] == "date"
    assert all(trace.simulated_write is None for trace in first.traces)

    second = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="September 12")],
        local_now=NOW,
        timezone_name="Africa/Cairo",
        env=env,
        active_task=first.active_task,
        simulate_writes=True,
        turn_id="explicit-booking-date-supplied",
    )

    assert second.active_task is None
    assert sum(trace.simulated_write is not None for trace in second.traces) == 1
    assert second.traces[-1].simulated_write == "booking"
    assert second.traces[-1].disposition_after == "write_ready"
    assert "availability" in second.traces[-1].read_kinds
    assert second.outcomes[-1].status == "completed"
    assert second.outcomes[-1].response_goal == "booking_completed"
    assert second.outcomes[-1].action_result is not None
    assert second.outcomes[-1].action_result["ok"] is True
    assert all(outcome.response_goal != "booking_proposal" for outcome in second.outcomes)
    assert second.reply == "Your underarm appointment is booked."
    assert "confirm" not in second.reply.lower()


def test_stateful_natural_exact_time_candidate_persists_verified_proposal() -> None:
    task = BookingTaskState(
        status="collecting",
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
        constraints=CustomerConstraints(
            service_id=B,
            branch_id=BRANCH,
            device_key=DEVICE,
            date=DateConstraint(mode="exact", start_date="2026-09-12"),
            time=TimeConstraint(mode="exact", start_time="20:00"),
        ),
        requested_service_ids=[A, B],
        service_device_keys={A: DEVICE, B: DEVICE},
        derived=DerivedBookingState(
            commercial_basis_presented_key=f"{B}|{DEVICE}|standalone",
            commercial_basis_presented_device_key=DEVICE,
        ),
        version=6,
    )
    step = PlanStep(
        operation_index=0,
        operation_type="book",
        disposition="read",
        reads=[
            ReadRequest(
                kind="availability",
                parameters={
                    "service_id": B,
                    "branch_id": BRANCH,
                    "device_key": DEVICE,
                    "date": {"mode": "exact", "start_date": "2026-09-12"},
                    "time": {"mode": "exact", "start_time": "20:00"},
                },
            )
        ],
        write_intent=WriteIntent(
            kind="booking",
            authorized=False,
            parameters={
                "service_id": B,
                "branch_id": BRANCH,
                "device_key": DEVICE,
                "date": {"mode": "exact", "start_date": "2026-09-12"},
                "time": {"mode": "exact", "start_time": "20:00"},
                "requested_service_ids": [A, B],
            },
            requires_verification=True,
        ),
        state_action="update_active",
        response_goal="present_availability",
        facts={
            "service_id": B,
            "branch_id": BRANCH,
            "device_key": DEVICE,
            "date": {"mode": "exact", "start_date": "2026-09-12"},
            "time": {"mode": "exact", "start_time": "20:00"},
            "requested_service_ids": [A, B],
            "multi_service_single_appointment": True,
            "booking_proposal_required": True,
            "exact_time_requested": True,
            "service_requires_laser_device": True,
        },
    )
    operation = TurnOperation(
        type="book",
        entities=TurnEntities(time=TimeConstraint(mode="exact", start_time="20:00")),
        execution_intent="informational",
        active_task_relationship="continue",
        active_task_explicit_fields=["time"],
        grouped_booking_action="preserve_group",
    )
    understanding = TiaTurnUnderstanding(operations=[operation])
    env = V2FixtureEnvironment(
        catalog=_catalog(grouped=True),
        slots=[_slot(service_id=B)],
    )
    semantic_context = stateful_harness.build_semantic_context(env.catalog)

    trace, outcome, final_task = stateful_harness._execute_step(
        step=step,
        operation=operation,
        understanding=understanding,
        semantic_context=semantic_context,
        fixture=env,
        current_task=task,
        local_now=NOW,
        timezone_name="Africa/Cairo",
        turn_id="ra-h3-natural-exact-time",
        simulate_writes=True,
    )

    assert outcome.response_goal == "booking_proposal"
    assert trace.simulated_write is None
    assert isinstance(final_task, BookingTaskState)
    assert final_task.status == "awaiting_confirmation"
    assert final_task.proposal is not None
    assert final_task.proposal.service_ids == [A, B]
    assert final_task.proposal.doctor_id == DOCTOR
    assert final_task.proposal.branch_id == BRANCH
    assert final_task.proposal.device_key == DEVICE
    assert final_task.proposal.start_at.isoformat() == "2026-09-12T20:00:00+03:00"
    assert final_task.constraints.doctor_id == DOCTOR
    assert final_task.constraints.branch_id == BRANCH
    assert final_task.constraints.device_key == DEVICE
    assert final_task.constraints.time == TimeConstraint(mode="exact", start_time="20:00")
    assert final_task.derived.commercial_basis_presented_key == f"{B}|{DEVICE}|standalone"
    assert final_task.derived.selected_slot_ref is None
    assert final_task.write_authorization.authorized is False


def _independent_task():
    from app.services.agent_v2.state_executor import reconcile_booking_service_set_state
    task = _task().model_copy(update={
        "constraints": CustomerConstraints(
            service_id=B, branch_id=BRANCH, doctor_id=DOCTOR, device_key="device-2",
            date=DateConstraint(mode="exact", start_date="2026-09-12"),
            time=TimeConstraint(mode="exact", start_time="20:00"),
        ),
        "option_snapshot": None,
        "status": "collecting",
    })
    return reconcile_booking_service_set_state(
        task, catalog=_catalog(device_common=False),
        service_device_keys={A: DEVICE, B: "device-2"},
    )


def test_independent_progress_prices_complete_set_but_reads_primary_availability_only():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.active_task_progress import plan_active_task_progress

    task = _independent_task()
    context = build_semantic_context(_catalog(device_common=False))
    step = plan_active_task_progress(task, operation_index=0, context=context)
    assert step.response_goal == "answer_price"
    price, availability = step.reads
    assert price.kind == "service_catalog_set"
    assert price.parameters == {"service_ids": [A, B], "service_device_keys": {A: DEVICE, B: "device-2"}}
    assert availability.kind == "availability"
    assert availability.parameters["service_id"] == B
    assert availability.parameters["device_key"] == "device-2"
    assert "service_device_keys" not in availability.parameters
    assert step.facts["service_device_keys"] == task.service_device_keys


def test_independent_state_reconcile_does_not_overwrite_unchanged_map():
    from app.services.agent_v2.state_executor import reconcile_booking_service_set_state

    task = _independent_task()
    unchanged = reconcile_booking_service_set_state(task, catalog=_catalog(device_common=False))
    assert unchanged is task
    assert unchanged.independent_service_devices
    assert unchanged.service_device_keys == {A: DEVICE, B: "device-2"}


@pytest.mark.parametrize("bad", [None, "service", "device", "duration", "mapping", "missing_map", "resolver"])
def test_independent_proposal_requires_exact_main_slot_and_preserves_device_mapping(bad):

    task = _independent_task()
    task = task.model_copy(update={"write_authorization": WriteAuthorization(
        operation="booking", authorized=True, source_turn_id="turn", granted_at=NOW,
    )})
    fresh_slot = _slot(service_id=B)
    fresh_slot["device_key"] = fresh_slot["laser_device_key"] = "device-2"
    params = {
        "service_id": B, "branch_id": BRANCH, "doctor_id": DOCTOR,
        "start_at": fresh_slot["start_at"], "device_key": "device-2",
        "service_device_keys": {A: DEVICE, B: "device-2"},
    }
    facts = {**params, "requested_service_ids": [A, B], "booking_proposal_required": True}
    if bad == "service":
        fresh_slot["service_id"] = A
    elif bad == "device":
        fresh_slot["device_key"] = fresh_slot["laser_device_key"] = DEVICE
    elif bad == "duration":
        fresh_slot["end_at"] = "2026-09-12T20:40:00+03:00"
    elif bad == "mapping":
        params["service_device_keys"] = {A: "device-2", B: "device-2"}
    elif bad == "missing_map":
        params.pop("service_device_keys")
        facts.pop("service_device_keys")
    step = PlanStep(
        operation_index=0, operation_type="book", disposition="write_ready",
        facts=facts, state_action="update_active",
        write_intent=WriteIntent(kind="booking", authorized=True, parameters=params,
                                 requires_verification=False),
    )
    seen = []

    def resolve(proposal):
        seen.append(proposal)
        return [SimpleNamespace(service_id=A, device_key=("device-2" if bad == "resolver" else DEVICE))]

    prepared, proposal = _prepare_booking_proposal(
        step, operation=TurnOperation(type="book", entities=TurnEntities()),
        reads=ReadExecutionBundle(results=[ReadResult(
            kind="availability", ok=True, payload={"slots": [fresh_slot]},
        )]),
        current_task=task, db=object(),
        workspace=SimpleNamespace(id="workspace", timezone="Africa/Cairo"),
        patient=SimpleNamespace(id="patient"), catalog=_catalog(device_common=False),
        now=NOW, turn_id="independent", additional_service_resolver=resolve,
    )
    if bad is not None:
        assert proposal is None
        assert prepared.write_intent is None
        if bad != "resolver":
            assert not seen
        return
    assert proposal is not None
    assert proposal.main_service_id == B
    assert proposal.device_key == "device-2"
    assert proposal.additional_service_device_keys == {A: DEVICE}
    assert proposal.end_at - proposal.start_at == timedelta(minutes=20)
    final = _attach_verified_booking_proposal_to_task(
        task, proposal=proposal, selected_option_ref=None,
        catalog=_catalog(device_common=False), timezone_name="Africa/Cairo",
    )
    assert final.service_device_keys == {A: DEVICE, B: "device-2"}
    assert final.proposal is not None
    assert final.proposal.additional_service_device_keys == {A: DEVICE}


@pytest.mark.parametrize("wrong_service", [False, True])
def test_verified_independent_slot_selection_requires_primary_service(wrong_service):
    task = _independent_task()
    slot = _slot(service_id=A if wrong_service else B)
    slot["device_key"] = slot["laser_device_key"] = DEVICE if wrong_service else "device-2"
    snapshot = OptionSnapshot(
        snapshot_id="independent", purpose="booking_slot", task_version=task.version,
        created_at=NOW - timedelta(minutes=1), expires_at=NOW + timedelta(minutes=10),
        options=[OptionChoice(ref="slot-1", label="20:00", payload=slot)],
    )
    task = task.model_copy(update={"status": "awaiting_slot", "option_snapshot": snapshot})
    context = _context()
    context["availability_reference_options"][0]["service_id"] = slot["service_id"]
    context["availability_reference_options"][0]["slot"] = slot
    planned = _selection_plan(task=task, catalog=_catalog(device_common=False), context=context)
    if wrong_service:
        assert planned is None
        return
    assert planned is not None
    step = planned[0].steps[0]
    assert step.write_intent.parameters["service_device_keys"] == task.service_device_keys
    assert step.reads[0].parameters["service_id"] == B
    assert "service_device_keys" not in step.reads[0].parameters


def test_raw_independent_snapshot_selection_never_uses_legacy_direct_write():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    task = _independent_task()
    slot = _slot(service_id=B)
    slot["device_key"] = slot["laser_device_key"] = "device-2"
    task = task.model_copy(update={
        "status": "awaiting_slot",
        "option_snapshot": OptionSnapshot(
            snapshot_id="independent", purpose="booking_slot", task_version=task.version,
            created_at=NOW - timedelta(minutes=1), expires_at=NOW + timedelta(minutes=10),
            options=[OptionChoice(ref="slot-1", label="20:00", payload=slot)],
        ),
    })
    turn = TiaTurnUnderstanding(operations=[TurnOperation(
        type="select_active", selection=Selection(kind="ref", ref="slot-1"),
        entities=TurnEntities(),
    )])
    step = plan_turn(turn, PlannerContext(
        semantic_context=build_semantic_context(_catalog(device_common=False)),
        active_task=task, now=NOW,
    )).steps[0]
    assert step.write_intent is None
    assert step.state_action == "update_active"
    assert step.facts["service_device_keys"] == task.service_device_keys


def test_rejected_independent_correction_blocks_previous_proposal():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.planner import PlannerContext, plan_turn
    from app.services.agent_v2.state import BookingProposal
    from app.services.agent_v2.state_rules import booking_proposal_is_current

    task = _independent_task()
    proposal = BookingProposal(
        proposal_id="old", patient_id="patient", service_ids=[A, B], main_service_id=B, additional_service_ids=[A],
        branch_id=BRANCH, doctor_id=DOCTOR, device_key="device-2",
        additional_service_device_keys={A: DEVICE},
        start_at=NOW + timedelta(hours=2), end_at=NOW + timedelta(hours=2, minutes=20),
        task_version=task.version, proposal_version=1, created_at=NOW,
        expires_at=NOW + timedelta(minutes=15),
    )
    task = task.model_copy(update={"status": "awaiting_confirmation", "proposal": proposal})
    assert booking_proposal_is_current(task, proposal_id="old", now=NOW)
    turn = TiaTurnUnderstanding(operations=[TurnOperation(
        type="continue_active", entities=TurnEntities(
            service_device_selections=[{"service_ref": "invalid", "device_ref": "invalid"}]
        ),
    )])
    data = _catalog(device_common=False)
    step = plan_turn(turn, PlannerContext(semantic_context=build_semantic_context(data),
                                        active_task=task, now=NOW)).steps[0]
    changed = apply_step_state(task, step=step, operation=turn.operations[0],
        reads=None, now=NOW, turn_id="correction", catalog=data).active_task
    assert changed.independent_device_selection_pending
    assert changed.proposal is None
    assert not booking_proposal_is_current(changed, proposal_id="old", now=NOW)


def test_independent_devices_stateful_conversation_prices_then_books(monkeypatch):
    from app.agents.v2.semantic_context import build_semantic_context
    from app.agents.v2.turn_contract import EntityReference, ServiceDeviceSelection
    from app.services.agent_v2.state_rules import booking_commercial_basis_key

    catalog = _catalog(device_common=False)
    for service in catalog["services"]:
        service["currency"] = "EGP"
    context = build_semantic_context(catalog)
    def ref(kind, value):
        return next(ref for ref, target in context.reference_map.items()
                    if target.kind == kind and target.canonical_id == value)
    first = TiaTurnUnderstanding(operations=[TurnOperation(
        type="book", execution_intent="execute",
        entities=TurnEntities(
            service=EntityReference(candidate_refs=[ref("service", A), ref("service", B)],
                                    candidate_mode="set"),
            service_device_selections=[
                ServiceDeviceSelection(service_ref=ref("service", A), device_ref=ref("device", DEVICE)),
                ServiceDeviceSelection(service_ref=ref("service", B), device_ref=ref("device", "device-2")),
            ],
            doctor=EntityReference(ref=ref("doctor", DOCTOR)),
            branch=EntityReference(ref=ref("branch", BRANCH)),
        ),
    )])
    second = TiaTurnUnderstanding(operations=[TurnOperation(
        type="continue_active", execution_intent="execute", active_task_relationship="continue",
        continues_previous=True, entities=TurnEntities(
            date=DateConstraint(mode="exact", start_date="2026-09-12"),
            time=TimeConstraint(mode="exact", start_time="20:00"),
        ),
    )])
    understandings = iter([first, second])
    monkeypatch.setattr(stateful_harness, "interpret_customer_turn_v2", lambda **kw: next(understandings))
    monkeypatch.setattr(stateful_harness, "compose_v2_customer_reply",
                        lambda **kw: ("Deterministic reply", "test"))
    slot = _slot(service_id=B)
    slot.update(device_key="device-2", laser_device_key="device-2", laser_device_name="Device 2")
    env = V2FixtureEnvironment(catalog=catalog, slots=[slot])
    quoted = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="Book service A on device 1 and B on device 2")],
        local_now=NOW, env=env, simulate_writes=True, turn_id="independent-first",
    )
    assert isinstance(quoted.active_task, BookingTaskState)
    assert quoted.active_task.service_device_keys == {A: DEVICE, B: "device-2"}
    assert quoted.active_task.derived.commercial_basis_presented_key == booking_commercial_basis_key(quoted.active_task)
    assert all(trace.simulated_write is None for trace in quoted.traces)
    assert any("service_catalog_set" in trace.read_kinds for trace in quoted.traces)
    booked = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="September 12 at 20:00")],
        local_now=NOW, env=env, active_task=quoted.active_task,
        simulate_writes=True, turn_id="independent-second",
    )
    assert sum(trace.simulated_write is not None for trace in booked.traces) == 1
    assert booked.traces[-1].simulated_write == "booking_proposal"
    assert booked.active_task is None
    assert booked.outcomes[-1].response_goal == "booking_completed"
    assert booked.outcomes[-1].facts["service_name"] == "Service A (Device 1) + Service B (Device 2)"


@pytest.mark.parametrize("hint,expected", [("am", "08:00"), ("pm", "20:00")])
def test_independent_spoken_period_survives_missing_date_and_persistence(hint, expected):
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.active_task_progress import prepare_active_task_clock_progress
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    catalog = _catalog(device_common=False)
    catalog["branches"][0]["working_hours"] = [
        {"weekday": day, "start": "07:00", "end": "22:00"} for day in range(7)
    ]
    context = build_semantic_context(catalog)
    task = _independent_task()
    task = task.model_copy(update={"constraints": task.constraints.model_copy(
        update={"date": None, "time": None}
    )})
    first = TiaTurnUnderstanding(operations=[TurnOperation(
        type="continue_active", active_task_relationship="continue",
        entities=TurnEntities(time=TimeConstraint(
            mode="exact", start_time="08:00", start_time_ambiguity="twelve_hour",
            spoken_period_hint=hint,
        )),
    )])
    step = plan_turn(first, PlannerContext(semantic_context=context, active_task=task, now=NOW)).steps[0]
    pending = apply_step_state(task, step=step, operation=first.operations[0],
        reads=None, now=NOW, turn_id="period", catalog=catalog).active_task
    assert pending.constraints.time.spoken_period_hint == hint
    namespace = _task_namespace(pending)
    assert namespace["active_task"]["constraints"]["time"]["spoken_period_hint"] == hint
    pending = pending.model_copy(update={"constraints": pending.constraints.model_copy(
        update={"date": DateConstraint(mode="exact", start_date="2026-09-12")}
    )})
    ready, gate = prepare_active_task_clock_progress(
        pending, operation_index=0, context=context,
    )
    assert gate is None
    assert ready.constraints.time.start_time == expected
    assert ready.constraints.time.start_time_ambiguity == "none"
    assert ready.service_device_keys == task.service_device_keys


def test_independent_device_reply_ignores_services_without_device_requirement():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.agents.v2.turn_contract import EntityReference
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    catalog = _catalog(device_common=False)
    catalog["services"].append({
        "id": "service-c-no-device", "name": "Laser Consultation",
        "operational_category": "laser", "requires_laser_device": False,
        "duration_minutes": 10, "price_minor": 10000, "currency": "EGP",
    })
    context = build_semantic_context(catalog)
    device_ref = next(
        ref for ref, target in context.reference_map.items()
        if target.kind == "device" and target.canonical_id == "device-2"
    )
    base = _independent_task()
    task = base.model_copy(update={
        "status": "collecting",
        "requested_service_ids": [A, B, "service-c-no-device"],
        "service_device_keys": {A: DEVICE},
        "independent_device_selection_pending": True,
        "proposal": None,
        "option_snapshot": None,
        "constraints": base.constraints.model_copy(update={"service_id": B, "device_key": None}),
    })
    operation = TurnOperation(
        type="continue_active", execution_intent="execute",
        active_task_relationship="continue",
        entities=TurnEntities(device=EntityReference(ref=device_ref)),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=NOW)).steps[0]
    assert step.disposition == "state_update"
    assert step.write_intent is None
    assert step.facts["service_device_keys"] == {A: DEVICE, B: "device-2"}

    transition = apply_step_state(task, step=step, operation=operation, reads=None,
        now=NOW, turn_id="one-device-choice", catalog=catalog)
    updated = transition.active_task
    assert isinstance(updated, BookingTaskState)
    assert updated.service_device_keys == {A: DEVICE, B: "device-2"}
    assert not updated.independent_device_selection_pending


def test_independent_booking_explicitly_clears_doctor_preference():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    catalog = _catalog(device_common=False)
    context = build_semantic_context(catalog)
    task = _independent_task()
    operation = TurnOperation(
        type="continue_active", execution_intent="execute",
        active_task_relationship="continue",
        cleared_active_task_fields=["doctor"],
        entities=TurnEntities(),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=NOW)).steps[0]
    assert step.disposition == "state_update"
    assert "doctor_id" in step.facts and step.facts["doctor_id"] is None
    updated = apply_step_state(task, step=step, operation=operation, reads=None,
        now=NOW, turn_id="clear-doctor", catalog=catalog).active_task
    assert isinstance(updated, BookingTaskState)
    assert updated.constraints.doctor_id is None
    assert updated.service_device_keys == task.service_device_keys


def test_independent_informational_booking_with_date_checks_availability():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.agents.v2.turn_contract import EntityReference, ServiceDeviceSelection
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    catalog = _catalog(device_common=False)
    context = build_semantic_context(catalog)

    def ref(kind, value):
        return next(r for r, target in context.reference_map.items()
                    if target.kind == kind and target.canonical_id == value)

    operation = TurnOperation(
        type="book", execution_intent="informational",
        entities=TurnEntities(
            service=EntityReference(candidate_refs=[ref("service", A), ref("service", B)],
                                    candidate_mode="set"),
            service_device_selections=[
                ServiceDeviceSelection(service_ref=ref("service", A), device_ref=ref("device", DEVICE)),
                ServiceDeviceSelection(service_ref=ref("service", B), device_ref=ref("device", "device-2")),
            ],
            doctor=EntityReference(ref=ref("doctor", DOCTOR)),
            branch=EntityReference(ref=ref("branch", BRANCH)),
            date=DateConstraint(mode="exact", start_date="2026-09-20"),
            time=TimeConstraint(mode="exact", start_time="20:00", start_time_ambiguity="none"),
        ),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=None, now=NOW)).steps[0]
    assert step.disposition == "read"
    assert step.response_goal == "present_availability"
    assert step.write_intent is None
    assert len(step.reads) == 1 and step.reads[0].kind == "availability"
    assert step.reads[0].parameters["service_id"] == B
    assert step.reads[0].parameters["device_key"] == "device-2"
    assert step.facts["service_device_keys"] == {A: DEVICE, B: "device-2"}


@pytest.mark.parametrize("selection_pending", [False, True])
def test_independent_active_total_refuses_incomplete_device_selection(selection_pending):
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    catalog = _catalog(device_common=False)
    context = build_semantic_context(catalog)
    task = _independent_task().model_copy(update={
        "service_device_keys": {A: DEVICE},
        "independent_device_selection_pending": selection_pending,
    })
    operation = TurnOperation(
        type="pricing", execution_intent="informational", entities=TurnEntities(),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=NOW)).steps[0]
    assert step.disposition == "clarify"
    assert step.clarification_field == "device"
    assert not step.reads
    assert step.write_intent is None


def test_independent_booking_preserves_explicit_owned_package_reference():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.agents.v2.turn_contract import EntityReference, ServiceDeviceSelection
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    package_id = "owned-package-device-2"
    catalog = _catalog(device_common=False)
    catalog["packages"] = [{
        "id": package_id, "name": "Bikini Deka Package", "service_id": B,
        "laser_device_key": "device-2", "remaining_sessions": 2,
        "total_sessions": 3, "status": "active",
    }]
    context = build_semantic_context(catalog)

    def ref(kind, value):
        return next(r for r, target in context.reference_map.items()
                    if target.kind == kind and target.canonical_id == value)

    operation = TurnOperation(
        type="book", execution_intent="execute",
        entities=TurnEntities(
            service=EntityReference(candidate_refs=[ref("service", A), ref("service", B)],
                                    candidate_mode="set"),
            service_device_selections=[
                ServiceDeviceSelection(service_ref=ref("service", A), device_ref=ref("device", DEVICE)),
                ServiceDeviceSelection(service_ref=ref("service", B), device_ref=ref("device", "device-2")),
            ],
            package=EntityReference(ref=ref("package", package_id)),
        ),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=None, now=NOW)).steps[0]
    assert step.disposition == "read"
    assert step.write_intent is None
    assert len(step.reads) == 1 and step.reads[0].kind == "customer_packages"
    assert step.reads[0].parameters["package_id"] == package_id
    assert step.reads[0].parameters["service_id"] == B
    assert step.reads[0].parameters["device_key"] == "device-2"
    assert step.facts["package_id"] == package_id
    assert step.facts["package_usage"] == "use_existing"
    result = ReadResult(kind="customer_packages", ok=True, payload={"packages": [{
        "id": package_id, "service_id": B, "laser_device_key": "device-2",
        "effective_status": "active", "sessions_remaining": 2,
    }]})
    transition = apply_step_state(
        None, step=step, operation=operation, reads=ReadExecutionBundle(results=[result]),
        now=NOW, turn_id="fresh-explicit-package", catalog=catalog,
    )
    created = transition.active_task
    assert isinstance(created, BookingTaskState)
    assert created.constraints.package_usage == "use_existing"
    assert created.derived.selected_package_id == package_id
    assert created.derived.package_validated
    assert created.service_device_keys == {A: DEVICE, B: "device-2"}


def test_independent_active_booking_verifies_the_exact_named_package_before_binding():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.agents.v2.turn_contract import EntityReference
    from app.services.agent_v2.planner import PlannerContext, plan_turn
    from app.services.agent_v2.read_executor import ReadExecutionBundle, ReadResult

    package_id = "customer-owned-device-2-package"
    catalog = _catalog(device_common=False)
    catalog["packages"] = [{
        "id": package_id, "name": "Bikini Deka Package", "service_id": B,
        "laser_device_key": "device-2", "remaining_sessions": 2,
        "total_sessions": 3, "status": "active",
    }]
    context = build_semantic_context(catalog)
    package_ref = next(
        ref for ref, target in context.reference_map.items()
        if target.kind == "package" and target.canonical_id == package_id
    )
    task = _independent_task()
    operation = TurnOperation(
        type="continue_active", execution_intent="execute",
        active_task_relationship="continue", package_usage="use_existing",
        entities=TurnEntities(package=EntityReference(ref=package_ref)),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=NOW)).steps[0]
    assert step.disposition == "read"
    assert step.state_action == "update_active"
    assert step.reads[0].kind == "customer_packages"
    assert step.reads[0].parameters == {
        "service_id": B, "device_key": "device-2", "usable_only": True,
        "package_id": package_id,
    }
    result = ReadResult(kind="customer_packages", ok=True, payload={"packages": [{
        "id": package_id, "service_id": B, "laser_device_key": "device-2",
        "effective_status": "active", "sessions_remaining": 2,
    }]})
    transition = apply_step_state(
        task, step=step, operation=operation, reads=ReadExecutionBundle(results=[result]),
        now=NOW, turn_id="exact-owned-package", catalog=catalog,
    )
    updated = transition.active_task
    assert isinstance(updated, BookingTaskState)
    assert updated.constraints.package_usage == "use_existing"
    assert updated.derived.selected_package_id == package_id
    assert updated.derived.package_validated


def test_independent_active_compound_total_prices_each_visit_mapping_without_global_main():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    catalog = _catalog(device_common=False)
    catalog["services"].append({
        "id": "dermatology-later-visit", "name": "Dermatology",
        "operational_category": "dermatology", "requires_laser_device": False,
        "duration_minutes": 60, "price_minor": 90000, "currency": "EGP",
    })
    context = build_semantic_context(catalog)
    base = _independent_task()
    task = base.model_copy(update={
        "requested_service_ids": [A, B, "dermatology-later-visit"],
        "constraints": base.constraints.model_copy(update={
            "service_id": B, "device_key": "device-2",
        }),
    })
    operation = TurnOperation(
        type="pricing", execution_intent="informational", entities=TurnEntities(),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=NOW)).steps[0]
    assert step.disposition == "read"
    assert step.response_goal == "answer_price"
    assert step.reads[0].kind == "service_catalog_set"
    assert step.reads[0].parameters == {
        "service_ids": [A, B, "dermatology-later-visit"],
        "service_device_keys": {A: DEVICE, B: "device-2"},
    }
    assert step.write_intent is None


def test_independent_booking_asks_before_resolving_ambiguous_owned_package():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.agents.v2.turn_contract import EntityReference
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    catalog = _catalog(device_common=False)
    catalog["packages"] = [
        {"id": "package-one", "name": "Package One", "service_id": B,
         "laser_device_key": "device-2", "remaining_sessions": 2, "status": "active"},
        {"id": "package-two", "name": "Package Two", "service_id": B,
         "laser_device_key": "device-2", "remaining_sessions": 3, "status": "active"},
    ]
    context = build_semantic_context(catalog)
    refs = [
        ref for ref, target in context.reference_map.items()
        if target.kind == "package" and target.canonical_id in {"package-one", "package-two"}
    ]
    assert len(refs) == 2
    operation = TurnOperation(
        type="continue_active", execution_intent="execute",
        active_task_relationship="continue", package_usage="use_existing",
        entities=TurnEntities(package=EntityReference(
            candidate_refs=refs, candidate_mode="ambiguous",
        )),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=_independent_task(), now=NOW)).steps[0]
    assert step.disposition == "clarify"
    assert step.clarification_field == "package"
    assert step.response_goal == "ask_package_choice"
    assert not step.reads
    assert step.write_intent is None


def test_independent_booking_time_correction_conflict_clears_previous_slot():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.planner import PlannerContext, plan_turn
    from app.services.agent_v2.state import BookingProposal
    from app.services.agent_v2.state_rules import booking_proposal_is_current

    task = _independent_task()
    proposal = BookingProposal(
        proposal_id="old-time", patient_id="patient", service_ids=[A, B],
        main_service_id=B, additional_service_ids=[A], branch_id=BRANCH,
        doctor_id=DOCTOR, device_key="device-2",
        additional_service_device_keys={A: DEVICE},
        start_at=NOW + timedelta(hours=5), end_at=NOW + timedelta(hours=5, minutes=20),
        task_version=task.version, proposal_version=1, created_at=NOW,
        expires_at=NOW + timedelta(minutes=15),
    )
    task = task.model_copy(update={"status": "awaiting_confirmation", "proposal": proposal})
    assert booking_proposal_is_current(task, proposal_id="old-time", now=NOW)
    operation = TurnOperation(
        type="book", execution_intent="execute",
        active_task_relationship="continue",
        active_task_explicit_fields=["time"], active_task_corrected_fields=["time"],
        entities=TurnEntities(time=TimeConstraint(mode="exact", start_time="20:00")),
    )
    catalog = _catalog(device_common=False)
    context = build_semantic_context(catalog)
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=NOW)).steps[0]
    assert step.disposition == "clarify"
    assert step.state_action == "update_active"
    assert step.clarification_field == "time"
    assert step.facts["_time_correction_authority"] == "conflict"
    updated = apply_step_state(
        task, step=step, operation=operation, reads=None, now=NOW,
        turn_id="corrected-time-conflict", catalog=catalog,
    ).active_task
    assert isinstance(updated, BookingTaskState)
    assert updated.constraints.time is None
    assert updated.proposal is None
    assert updated.option_snapshot is None
    assert updated.service_device_keys == {A: DEVICE, B: "device-2"}
    assert not booking_proposal_is_current(updated, proposal_id="old-time", now=NOW)


def test_independent_am_pm_only_correction_updates_spoken_period():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    base = _independent_task()
    task = base.model_copy(update={
        "constraints": base.constraints.model_copy(update={
            "time": TimeConstraint(
                mode="exact", start_time="08:00",
                start_time_ambiguity="twelve_hour", spoken_period_hint="am",
            ),
        }),
    })
    operation = TurnOperation(
        type="book", execution_intent="execute", active_task_relationship="continue",
        active_task_explicit_fields=["time"], active_task_corrected_fields=["time"],
        entities=TurnEntities(time=TimeConstraint(
            mode="exact", start_time="08:00",
            start_time_ambiguity="twelve_hour", spoken_period_hint="pm",
        )),
    )
    catalog = _catalog(device_common=False)
    context = build_semantic_context(catalog)
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=NOW)).steps[0]
    assert step.disposition == "state_update"
    assert step.clarification_field is None
    assert "_time_correction_authority" not in step.facts
    updated = apply_step_state(
        task, step=step, operation=operation, reads=None, now=NOW,
        turn_id="am-pm-only-correction", catalog=catalog,
    ).active_task
    assert isinstance(updated, BookingTaskState)
    assert updated.constraints.time.start_time == "08:00"
    assert updated.constraints.time.spoken_period_hint == "pm"


def test_independent_informational_continue_is_read_only_even_with_prior_write_authority(monkeypatch):
    from langchain_core.messages import HumanMessage

    from app.services.agent_v2.state import WriteAuthorization
    from app.services.agent_v2.test_harness import V2FixtureEnvironment

    catalog = _catalog(device_common=False)
    base = _independent_task()
    task = base.model_copy(update={
        "write_authorization": WriteAuthorization(
            operation="booking", authorized=True, source_turn_id="previous-booking-turn",
            granted_at=NOW,
        ),
        "constraints": base.constraints.model_copy(update={
            "date": DateConstraint(mode="exact", start_date=NOW.date().isoformat()),
            "time": TimeConstraint(mode="exact", start_time="20:00"),
            "branch_id": BRANCH, "doctor_id": DOCTOR,
        }),
    })
    operation = TurnOperation(
        type="continue_active", execution_intent="informational",
        active_task_relationship="continue", entities=TurnEntities(),
    )
    monkeypatch.setattr(
        stateful_harness, "interpret_customer_turn_v2",
        lambda **kw: TiaTurnUnderstanding(operations=[operation]),
    )
    monkeypatch.setattr(
        stateful_harness, "compose_v2_customer_reply",
        lambda **kw: ("Read-only availability", "test"),
    )
    slot = _slot(service_id=B)
    slot.update(device_key="device-2", laser_device_key="device-2", laser_device_name="Device 2")
    result = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="Do you have availability at 8 PM?")],
        local_now=NOW, env=V2FixtureEnvironment(catalog=catalog, slots=[slot]),
        active_task=task, simulate_writes=True, turn_id="informational-independent",
    )
    assert result.plan.steps[0].disposition == "read"
    assert result.plan.steps[0].state_action == "none"
    assert result.traces[-1].read_kinds == ("availability",)
    assert result.traces[-1].simulated_write is None
    assert isinstance(result.active_task, BookingTaskState)
    assert result.active_task.write_authorization.authorized
    assert result.active_task.constraints.time == task.constraints.time


def test_independent_booking_allows_longest_service_without_a_device_to_be_main():
    from app.agents.v2.semantic_context import build_semantic_context
    from app.agents.v2.turn_contract import EntityReference, ServiceDeviceSelection
    from app.services.agent_v2.planner import PlannerContext, plan_turn

    catalog = _catalog(device_common=False)
    catalog["services"].append({
        "id": "service-c-no-device-main", "name": "Long Laser Consultation",
        "operational_category": "laser", "requires_laser_device": False,
        "duration_minutes": 60, "price_minor": 10000, "currency": "EGP",
    })
    context = build_semantic_context(catalog)

    def ref(kind, value):
        return next(r for r, target in context.reference_map.items()
                    if target.kind == kind and target.canonical_id == value)

    operation = TurnOperation(
        type="book", execution_intent="execute",
        entities=TurnEntities(
            service=EntityReference(
                candidate_refs=[ref("service", A), ref("service", B),
                                ref("service", "service-c-no-device-main")],
                candidate_mode="set",
            ),
            service_device_selections=[
                ServiceDeviceSelection(service_ref=ref("service", A), device_ref=ref("device", DEVICE)),
                ServiceDeviceSelection(service_ref=ref("service", B), device_ref=ref("device", "device-2")),
            ],
        ),
    )
    step = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=None, now=NOW)).steps[0]
    assert step.disposition == "read"
    assert step.state_action == "start_booking"
    assert step.facts["service_id"] == "service-c-no-device-main"
    assert step.facts["device_key"] is None
    assert step.facts["service_requires_laser_device"] is False
    assert step.reads[0].kind == "service_catalog_set"
    assert step.reads[0].parameters["service_device_keys"] == {A: DEVICE, B: "device-2"}


def test_independent_named_package_read_is_not_replaced_by_generic_progression(monkeypatch):
    from langchain_core.messages import HumanMessage

    from app.agents.v2.semantic_context import build_semantic_context
    from app.agents.v2.turn_contract import EntityReference
    from app.services.agent_v2.test_harness import V2FixtureEnvironment

    catalog = _catalog(device_common=False)
    catalog["packages"] = [
        {"id": "named-wrong-device", "name": "Named package", "service_id": B,
         "laser_device_key": DEVICE, "remaining_sessions": 2, "status": "active"},
        {"id": "other-compatible", "name": "Other package", "service_id": B,
         "laser_device_key": "device-2", "remaining_sessions": 3, "status": "active"},
    ]
    context = build_semantic_context(catalog)
    package_ref = next(
        ref for ref, target in context.reference_map.items()
        if target.kind == "package" and target.canonical_id == "named-wrong-device"
    )
    base = _independent_task()
    task = base.model_copy(update={
        "constraints": base.constraints.model_copy(update={"package_usage": "use_existing"}),
        "derived": base.derived.model_copy(update={
            "selected_package_id": "other-compatible", "package_validated": True,
        }),
    })
    operation = TurnOperation(
        type="continue_active", execution_intent="execute",
        active_task_relationship="continue", package_usage="use_existing",
        entities=TurnEntities(package=EntityReference(ref=package_ref)),
    )
    monkeypatch.setattr(
        stateful_harness, "interpret_customer_turn_v2",
        lambda **kw: TiaTurnUnderstanding(operations=[operation]),
    )
    monkeypatch.setattr(
        stateful_harness, "compose_v2_customer_reply",
        lambda **kw: ("Package needs confirmation", "test"),
    )
    result = stateful_harness.run_v2_stateful_fixture_turn(
        history=[HumanMessage(content="Use the named package")],
        local_now=NOW, env=V2FixtureEnvironment(catalog=catalog, slots=[]),
        active_task=task, simulate_writes=True, turn_id="named-package-exact-read",
    )
    assert result.traces[-1].read_kinds == ("customer_packages",)
    assert result.traces[-1].simulated_write is None
    assert isinstance(result.active_task, BookingTaskState)
    assert result.active_task.derived.selected_package_id is None
    assert not result.active_task.derived.package_validated
