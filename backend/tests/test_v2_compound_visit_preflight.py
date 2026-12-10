from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.agents.v2.semantic_context import build_semantic_context
from app.agents.v2.turn_contract import (
    DateConstraint,
    TiaTurnUnderstanding,
    TimeConstraint,
    TurnEntities,
    TurnOperation,
)
from app.integrations.clinic.base import AvailabilityResult, AvailabilitySlot
from app.integrations.clinic.tia_database import TiaDatabaseClinicAdapter
from app.models.service import Service
from app.services.agent_v2.compound_turn_policy import normalize_compound_turn_plan
from app.services.agent_v2.compound_visit_preflight import (
    _availability_for_day,
    preflight_compound_visit_plan,
)
from app.services.agent_v2.grouped_booking_continuity import restore_grouped_booking_understanding
from app.services.agent_v2.orchestrator import _prepare_cross_category_compound_proposal
from app.services.agent_v2.planner import (
    PlannerContext,
    PlanStep,
    ReadRequest,
    TurnPlan,
    WriteIntent,
    plan_turn,
)
from app.services.agent_v2.read_executor import ReadExecutionContext
from app.services.agent_v2.state import (
    BookingProposal,
    BookingProposalVisit,
    BookingTaskState,
    CustomerConstraints,
    WriteAuthorization,
)
from app.services.agent_v2.turn_normalization import (
    recollapse_restored_booking_visit_groups,
    tag_booking_service_sets,
)
from app.services.booking import BookingCompatibilityError, BookingRuleError

SERVICE_A = "11111111-1111-1111-1111-111111111111"
SERVICE_B = "22222222-2222-2222-2222-222222222222"
SERVICE_C = "77777777-7777-7777-7777-777777777777"
DOCTOR_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
DOCTOR_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
BRANCH = "33333333-3333-3333-3333-333333333333"
BRANCH_UUID = UUID(BRANCH)
BRANCH_B = "66666666-6666-6666-6666-666666666666"
WORKSPACE = UUID("44444444-4444-4444-4444-444444444444")
PATIENT = UUID("55555555-5555-5555-5555-555555555555")
DAY = date(2026, 9, 20)


def _booking(
    index: int,
    service_id: str,
    doctor_id: str,
    *,
    branch_id: str | None = BRANCH,
) -> PlanStep:
    params: dict[str, object] = {
        "service_id": service_id,
        "doctor_id": doctor_id,
        "date": {"mode": "exact", "start_date": DAY.isoformat(), "end_date": None},
        "time": {
            "mode": "exact",
            "start_time": "12:00",
            "end_time": None,
            "start_time_ambiguity": "none",
            "end_time_ambiguity": "none",
        },
        "package_usage": "unspecified",
    }
    if branch_id is not None:
        params["branch_id"] = branch_id
    return PlanStep(
        operation_index=index,
        operation_type="book",
        disposition="read",
        reads=[ReadRequest(kind="availability", parameters=dict(params))],
        write_intent=WriteIntent(kind="booking", authorized=True, parameters=dict(params)),
        state_action="start_booking",
        response_goal="present_availability",
        facts={**params, "exact_time_requested": True},
    )


def _slot(
    service_id: str,
    doctor_id: str,
    start_utc: str,
    end_utc: str,
    *,
    device_key: str | None = None,
) -> AvailabilitySlot:
    return AvailabilitySlot(
        branch_id=BRANCH,
        branch_name="Clinic",
        doctor_id=doctor_id,
        doctor_name="Doctor",
        service_id=service_id,
        service_name="Service",
        start_at=datetime.fromisoformat(start_utc),
        end_at=datetime.fromisoformat(end_utc),
        duration_minutes=30,
        price_minor=10000,
        laser_device_key=device_key,
        laser_device_name=device_key,
        currency="EGP",
    )


def _result(service_id: str, slots: list[AvailabilitySlot]) -> AvailabilityResult:
    return AvailabilityResult(
        timezone="Africa/Cairo",
        branch_id=BRANCH,
        branch_name="Clinic",
        service_id=service_id,
        service_name="Service",
        service_duration_minutes=30,
        service_price_minor=10000,
        service_currency="EGP",
        slots=tuple(slots),
    )


class _Adapter:
    def __init__(self, results: dict[tuple[str, date], AvailabilityResult]) -> None:
        self.results = results
        self.requests = []

    def get_availability(self, request):
        self.requests.append(request)
        return self.results.get(
            (request.service_id, request.booking_date),
            _result(request.service_id, []),
        )



class _DoctorFilteringAdapter(_Adapter):
    def get_availability(self, request):
        result = super().get_availability(request)
        slots = tuple(
            slot
            for slot in result.slots
            if request.doctor_id is None or slot.doctor_id == request.doctor_id
        )
        return AvailabilityResult(
            timezone=result.timezone,
            branch_id=result.branch_id,
            branch_name=result.branch_name,
            service_id=result.service_id,
            service_name=result.service_name,
            service_duration_minutes=result.service_duration_minutes,
            service_price_minor=result.service_price_minor,
            service_currency=result.service_currency,
            slots=slots,
        )


class _IncompatibleAdapter(_Adapter):
    def get_availability(self, request):
        self.requests.append(request)
        raise BookingCompatibilityError(
            "Doctor is not available for this service at this branch.",
            dimension="doctor",
        )


class _Db:
    def __init__(self, buffers: dict[str, tuple[int, int]]) -> None:
        self.buffers = buffers

    def get(self, model, key):
        if model is not Service:
            return None
        before, after = self.buffers.get(str(key), (0, 0))
        return SimpleNamespace(
            workspace_id=WORKSPACE,
            buffer_before_minutes=before,
            buffer_after_minutes=after,
        )


def _context(
    adapter: _Adapter,
    *,
    buffers: dict[str, tuple[int, int]] | None = None,
    primary_branch_id: UUID | None = BRANCH_UUID,
    catalog: dict[str, object] | None = None,
) -> ReadExecutionContext:
    return ReadExecutionContext(
        db=_Db(buffers or {}),
        workspace=SimpleNamespace(id=WORKSPACE, primary_branch_id=primary_branch_id),
        patient=SimpleNamespace(id=PATIENT),
        now=datetime(2026, 9, 12, 12, 0, tzinfo=UTC),
        catalog=catalog,
        adapter=adapter,
    )


def _normalized(
    *,
    same_doctor: bool = False,
    branch_id: str | None = BRANCH,
) -> TurnPlan:
    second_doctor = DOCTOR_A if same_doctor else DOCTOR_B
    return normalize_compound_turn_plan(
        TurnPlan(
            steps=[
                _booking(0, SERVICE_A, DOCTOR_A, branch_id=branch_id),
                _booking(1, SERVICE_B, second_doctor, branch_id=branch_id),
            ]
        ),
        catalog={
            "services": [
                {"id": SERVICE_A, "duration_minutes": 30},
                {"id": SERVICE_B, "duration_minutes": 30},
            ]
        },
    )



def _with_doctor_candidates(plan: TurnPlan, doctor_ids: list[str]) -> TurnPlan:
    steps: list[PlanStep] = []
    for step in plan.steps:
        reads = []
        for request in step.reads:
            params = dict(request.parameters)
            params.pop("doctor_id", None)
            params["doctor_ids"] = list(doctor_ids)
            reads.append(request.model_copy(update={"parameters": params}))
        write_intent = step.write_intent
        if write_intent is not None:
            params = dict(write_intent.parameters)
            params.pop("doctor_id", None)
            params["doctor_ids"] = list(doctor_ids)
            write_intent = write_intent.model_copy(update={"parameters": params})
        facts = dict(step.facts)
        facts.pop("doctor_id", None)
        facts["doctor_ids"] = list(doctor_ids)
        steps.append(
            step.model_copy(
                update={"reads": reads, "write_intent": write_intent, "facts": facts}
            )
        )
    return plan.model_copy(update={"steps": steps})



def _read_only(plan: TurnPlan) -> TurnPlan:
    return plan.model_copy(
        update={
            "steps": [
                step.model_copy(
                    update={
                        "disposition": "read",
                        "write_intent": None,
                    }
                )
                for step in plan.steps
            ]
        }
    )


def _time(step: PlanStep) -> str:
    source = step.write_intent.parameters if step.write_intent is not None else step.reads[0].parameters
    raw = source["time"]
    assert isinstance(raw, dict)
    return str(raw["start_time"])


def _branch_catalog(*branch_ids: str) -> dict[str, object]:
    return {"branches": [{"id": value, "name": value} for value in branch_ids]}


def _joint_adapter() -> _Adapter:
    return _Adapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [_slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00")],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [_slot(SERVICE_B, DOCTOR_A, "2026-09-20T09:30:00+00:00", "2026-09-20T10:00:00+00:00")],
            ),
        }
    )


def test_independent_availability_preserves_absent_doctor_filter() -> None:
    adapter = _Adapter({(SERVICE_A, DAY): _result(SERVICE_A, [])})
    step = _booking(0, SERVICE_A, DOCTOR_A).model_copy(update={"write_intent": None})
    read = step.reads[0]
    parameters = dict(read.parameters)
    parameters.pop("doctor_id", None)
    step = step.model_copy(update={"reads": [read.model_copy(update={"parameters": parameters})]})

    result = _availability_for_day(
        [step],
        booking_date=DAY,
        context=_context(adapter),
        allow_independent_doctors=True,
    )

    assert result is not None
    assert adapter.requests[0].doctor_id is None


def test_availability_preserves_explicit_doctor_filter() -> None:
    adapter = _Adapter({(SERVICE_A, DAY): _result(SERVICE_A, [])})

    result = _availability_for_day(
        [_booking(0, SERVICE_A, DOCTOR_A)],
        booking_date=DAY,
        context=_context(adapter),
    )

    assert result is not None
    assert adapter.requests[0].doctor_id == DOCTOR_A


def test_tia_database_identifier_validation_stays_strict() -> None:
    with pytest.raises(BookingRuleError, match="doctor_id is not a valid identifier"):
        TiaDatabaseClinicAdapter._native_uuid("garbage", "doctor_id")


def test_compound_incompatible_doctor_fails_closed_without_exception() -> None:
    adapter = _IncompatibleAdapter({})

    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert all(step.write_intent is None for step in planned.steps)
    assert all(step.reads == [] for step in planned.steps)
    assert all(step.response_goal == "no_availability" for step in planned.steps)
    assert all(step.facts["compound_visit_no_joint_window"] is True for step in planned.steps)


def test_missing_primary_branch_uses_single_catalog_branch() -> None:
    adapter = _joint_adapter()
    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True, branch_id=None),
        context=_context(
            adapter,
            primary_branch_id=None,
            catalog=_branch_catalog(BRANCH),
        ),
        timezone_name="Africa/Cairo",
    )

    assert [step.write_intent is not None for step in planned.steps] == [True, True]
    assert [request.branch_id for request in adapter.requests] == [BRANCH, BRANCH]
    assert all(
        step.write_intent is not None
        and step.write_intent.parameters["branch_id"] == BRANCH
        for step in planned.steps
    )


def test_explicit_branch_wins_over_primary_branch() -> None:
    adapter = _joint_adapter()
    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True, branch_id=BRANCH),
        context=_context(
            adapter,
            primary_branch_id=UUID(BRANCH_B),
            catalog=_branch_catalog(BRANCH_B),
        ),
        timezone_name="Africa/Cairo",
    )

    assert [step.write_intent is not None for step in planned.steps] == [True, True]
    assert [request.branch_id for request in adapter.requests] == [BRANCH, BRANCH]


def test_missing_step_branch_uses_workspace_primary_branch() -> None:
    adapter = _joint_adapter()
    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True, branch_id=None),
        context=_context(adapter, primary_branch_id=UUID(BRANCH)),
        timezone_name="Africa/Cairo",
    )

    assert [step.write_intent is not None for step in planned.steps] == [True, True]
    assert [request.branch_id for request in adapter.requests] == [BRANCH, BRANCH]


def test_missing_primary_with_multiple_catalog_branches_fails_closed() -> None:
    adapter = _joint_adapter()
    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True, branch_id=None),
        context=_context(
            adapter,
            primary_branch_id=None,
            catalog=_branch_catalog(BRANCH, BRANCH_B),
        ),
        timezone_name="Africa/Cairo",
    )

    assert adapter.requests == []
    assert [step.write_intent for step in planned.steps] == [None, None]
    assert all(step.facts["compound_visit_no_joint_window"] is True for step in planned.steps)


def test_missing_primary_with_no_catalog_branches_fails_closed() -> None:
    adapter = _joint_adapter()
    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True, branch_id=None),
        context=_context(
            adapter,
            primary_branch_id=None,
            catalog=_branch_catalog(),
        ),
        timezone_name="Africa/Cairo",
    )

    assert adapter.requests == []
    assert [step.write_intent for step in planned.steps] == [None, None]


def test_resolved_branch_does_not_turn_real_no_availability_into_success() -> None:
    adapter = _Adapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [_slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00")],
            ),
            (SERVICE_B, DAY): _result(SERVICE_B, []),
        }
    )
    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True, branch_id=None),
        context=_context(
            adapter,
            primary_branch_id=None,
            catalog=_branch_catalog(BRANCH),
        ),
        timezone_name="Africa/Cairo",
    )

    assert [request.branch_id for request in adapter.requests[:2]] == [BRANCH, BRANCH]
    assert [step.write_intent for step in planned.steps] == [None, None]
    assert all(step.facts["compound_visit_no_joint_window"] is True for step in planned.steps)


def test_exact_anchor_executes_only_when_full_joint_window_fits() -> None:
    adapter = _Adapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [
                    _slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00"),
                    _slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:30:00+00:00", "2026-09-20T10:00:00+00:00"),
                ],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [
                    _slot(SERVICE_B, DOCTOR_A, "2026-09-20T09:30:00+00:00", "2026-09-20T10:00:00+00:00"),
                    _slot(SERVICE_B, DOCTOR_A, "2026-09-20T10:00:00+00:00", "2026-09-20T10:30:00+00:00"),
                ],
            ),
        }
    )

    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert [step.write_intent is not None for step in planned.steps] == [True, True]
    assert [_time(step) for step in planned.steps] == ["12:00", "12:30"]
    assert all(step.facts["compound_visit_preflight_resolved"] is True for step in planned.steps)
    assert all("compound_visit_sequence_index" not in step.facts for step in planned.steps)


def test_occupied_second_start_suppresses_all_writes_and_offers_next_joint_window() -> None:
    adapter = _Adapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [
                    _slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00"),
                    _slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:30:00+00:00", "2026-09-20T10:00:00+00:00"),
                ],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [
                    _slot(SERVICE_B, DOCTOR_A, "2026-09-20T10:00:00+00:00", "2026-09-20T10:30:00+00:00"),
                    _slot(SERVICE_B, DOCTOR_A, "2026-09-20T10:15:00+00:00", "2026-09-20T10:45:00+00:00"),
                ],
            ),
        }
    )

    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert [step.write_intent for step in planned.steps] == [None, None]
    assert [step.disposition for step in planned.steps] == ["read", "read"]
    assert [_time(step) for step in planned.steps] == ["12:30", "13:00"]
    assert all(step.facts["compound_visit_alternative"] is True for step in planned.steps)


def test_same_doctor_service_buffers_are_included_in_joint_window() -> None:
    adapter = _Adapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [_slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00")],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [_slot(SERVICE_B, DOCTOR_A, "2026-09-20T09:45:00+00:00", "2026-09-20T10:15:00+00:00")],
            ),
        }
    )

    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True),
        context=_context(adapter, buffers={SERVICE_A: (0, 15), SERVICE_B: (0, 0)}),
        timezone_name="Africa/Cairo",
    )

    assert [step.write_intent is not None for step in planned.steps] == [True, True]
    assert [_time(step) for step in planned.steps] == ["12:00", "12:45"]


def test_no_joint_window_blocks_every_booking_in_the_group() -> None:
    adapter = _Adapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [_slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00")],
            ),
            (SERVICE_B, DAY): _result(SERVICE_B, []),
        }
    )

    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert [step.write_intent for step in planned.steps] == [None, None]
    assert [step.disposition for step in planned.steps] == ["blocked", "blocked"]
    assert all(step.facts["compound_visit_no_joint_window"] is True for step in planned.steps)



def test_explicit_different_doctors_require_one_doctor_for_the_visit() -> None:
    adapter = _Adapter({})

    planned = preflight_compound_visit_plan(
        _normalized(),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert [step.write_intent for step in planned.steps] == [None, None]
    assert [step.disposition for step in planned.steps] == ["clarify", "clarify"]
    assert [step.clarification_field for step in planned.steps] == ["doctor", "doctor"]
    assert all(step.facts["compound_visit_conflicting_doctors"] is True for step in planned.steps)


def test_grouped_missing_laser_device_requests_device_clarification() -> None:
    adapter = _joint_adapter()
    base = _normalized(same_doctor=True)
    standard = base.steps[0].model_copy(
        update={
            "facts": {
                **base.steps[0].facts,
                "service_requires_laser_device": False,
            }
        }
    )
    laser = base.steps[1].model_copy(
        update={
            "facts": {
                **base.steps[1].facts,
                "service_requires_laser_device": True,
            }
        }
    )

    planned = preflight_compound_visit_plan(
        base.model_copy(update={"steps": [standard, laser]}),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert all(step.write_intent is None for step in planned.steps)
    assert planned.steps[0].disposition == "blocked"
    assert planned.steps[0].response_goal == "clarification"
    assert planned.steps[1].disposition == "clarify"
    assert planned.steps[1].clarification_field == "device"
    assert planned.steps[1].response_goal == "clarification"
    assert planned.steps[1].reads
    assert planned.steps[1].reads[0].kind == "availability"
    assert planned.steps[1].reads[0].parameters.get("device_key") is None
    assert planned.steps[1].facts["compound_visit_missing_device"] is True
    assert "compound_visit_no_joint_window" not in planned.steps[1].facts
    assert adapter.requests == []



def test_h3_r4_exact_visit_anchor_with_two_doctors_asks_doctor_not_service() -> None:
    adapter = _DoctorFilteringAdapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [
                    _slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00"),
                    _slot(SERVICE_A, DOCTOR_B, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00"),
                ],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [
                    _slot(SERVICE_B, DOCTOR_A, "2026-09-20T09:30:00+00:00", "2026-09-20T10:00:00+00:00"),
                    _slot(SERVICE_B, DOCTOR_B, "2026-09-20T09:30:00+00:00", "2026-09-20T10:00:00+00:00"),
                ],
            ),
        }
    )
    plan = _with_doctor_candidates(_normalized(same_doctor=True), [DOCTOR_A, DOCTOR_B])

    planned = preflight_compound_visit_plan(
        plan,
        context=_context(
            adapter,
            catalog={
                "doctors": [
                    {"id": DOCTOR_A, "service_ids": [SERVICE_A, SERVICE_B]},
                    {"id": DOCTOR_B, "service_ids": [SERVICE_A, SERVICE_B]},
                ]
            },
        ),
        timezone_name="Africa/Cairo",
    )

    assert all(step.write_intent is None for step in planned.steps)
    assert [step.clarification_field for step in planned.steps] == ["doctor", "doctor"]
    assert all(step.clarification_field != "service" for step in planned.steps)
    assert all(step.facts["compound_visit_ambiguous_doctors"] is True for step in planned.steps)


def test_h3_r5_exact_visit_anchor_with_two_devices_asks_device_not_service() -> None:
    adapter = _DoctorFilteringAdapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [
                    _slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00", device_key="candela"),
                    _slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00", device_key="prime"),
                ],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [
                    _slot(SERVICE_B, DOCTOR_A, "2026-09-20T09:30:00+00:00", "2026-09-20T10:00:00+00:00", device_key="candela"),
                    _slot(SERVICE_B, DOCTOR_A, "2026-09-20T09:30:00+00:00", "2026-09-20T10:00:00+00:00", device_key="prime"),
                ],
            ),
        }
    )

    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert all(step.write_intent is None for step in planned.steps)
    assert [step.clarification_field for step in planned.steps] == ["device", "device"]
    assert all(step.clarification_field != "service" for step in planned.steps)
    assert all(step.facts["compound_visit_ambiguous_devices"] is True for step in planned.steps)


def test_h3_r6_exact_visit_anchor_with_no_joint_chain_never_partially_writes() -> None:
    adapter = _DoctorFilteringAdapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [_slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00")],
            ),
            (SERVICE_B, DAY): _result(SERVICE_B, []),
        }
    )

    planned = preflight_compound_visit_plan(
        _normalized(same_doctor=True),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert all(step.write_intent is None for step in planned.steps)
    assert all(step.clarification_field != "service" for step in planned.steps)
    assert all(step.facts["compound_visit_no_joint_window"] is True for step in planned.steps)



def test_h3_r2_unique_joint_candidate_binds_visit_resources_without_write() -> None:
    adapter = _DoctorFilteringAdapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [
                    _slot(
                        SERVICE_A,
                        DOCTOR_A,
                        "2026-09-20T09:00:00+00:00",
                        "2026-09-20T09:30:00+00:00",
                        device_key="candela",
                    )
                ],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [
                    _slot(
                        SERVICE_B,
                        DOCTOR_A,
                        "2026-09-20T09:30:00+00:00",
                        "2026-09-20T10:00:00+00:00",
                        device_key="candela",
                    )
                ],
            ),
        }
    )

    planned = preflight_compound_visit_plan(
        _read_only(_normalized(same_doctor=True)),
        context=_context(adapter),
        timezone_name="Africa/Cairo",
    )

    assert all(step.write_intent is None for step in planned.steps)
    assert all(step.clarification_field != "service" for step in planned.steps)
    assert [_time(step) for step in planned.steps] == ["12:00", "12:30"]
    assert {step.facts.get("doctor_id") for step in planned.steps} == {DOCTOR_A}
    assert {step.facts.get("device_key") for step in planned.steps} == {"candela"}
    assert all(step.facts["compound_visit_preflight_resolved"] is True for step in planned.steps)


def test_mixed_category_anchor_uses_independent_resources_and_non_overlapping_slots() -> None:
    adapter = _Adapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [
                    _slot(
                        SERVICE_A,
                        DOCTOR_A,
                        "2026-09-20T09:00:00+00:00",
                        "2026-09-20T09:30:00+00:00",
                        device_key="candela",
                    )
                ],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [
                    _slot(
                        SERVICE_B,
                        DOCTOR_B,
                        "2026-09-20T09:30:00+00:00",
                        "2026-09-20T10:15:00+00:00",
                    )
                ],
            ),
        }
    )
    catalog = {
        "services": [
            {"id": SERVICE_A, "duration_minutes": 30, "operational_category": "laser"},
            {"id": SERVICE_B, "duration_minutes": 45, "operational_category": "dermatology"},
        ],
        "doctors": [
            {"id": DOCTOR_A, "service_ids": [SERVICE_A], "branch_ids": [BRANCH]},
            {"id": DOCTOR_B, "service_ids": [SERVICE_B], "branch_ids": [BRANCH]},
        ],
    }
    normalized = normalize_compound_turn_plan(
        TurnPlan(
            steps=[
                _booking(0, SERVICE_A, DOCTOR_A),
                _booking(1, SERVICE_B, DOCTOR_B),
            ]
        ),
        catalog=catalog,
    )

    planned = preflight_compound_visit_plan(
        normalized,
        context=_context(adapter, catalog=catalog),
        timezone_name="Africa/Cairo",
        visit_group_id="mixed-category-request",
    )

    assert [_time(step) for step in planned.steps] == ["12:00", "12:30"]
    assert [step.facts["doctor_id"] for step in planned.steps] == [DOCTOR_A, DOCTOR_B]
    assert planned.steps[0].facts["device_key"] == "candela"
    assert planned.steps[1].facts.get("device_key") is None
    assert all(
        step.facts["compound_visit_independent_category_resources"] is True
        for step in planned.steps
    )
    assert all(step.facts["visit_group_id"] == "mixed-category-request" for step in planned.steps)
    assert all(step.write_intent is not None for step in planned.steps)


def _mixed_category_catalog() -> dict[str, object]:
    return {
        "services": [
            {
                "id": SERVICE_A,
                "name": "Laser A",
                "duration_minutes": 60,
                "operational_category": "laser",
                "requires_laser_device": True,
                "laser_devices": [
                    {
                        "device_key": "candela",
                        "device_name": "Candela",
                        "configured": True,
                        "duration_minutes": 30,
                        "price_minor": 10000,
                    }
                ],
            },
            {
                "id": SERVICE_B,
                "name": "Dermatology",
                "duration_minutes": 45,
                "operational_category": "dermatology",
                "requires_laser_device": False,
            },
        ],
        "doctors": [
            {"id": DOCTOR_A, "service_ids": [SERVICE_A], "branch_ids": [BRANCH]},
            {"id": DOCTOR_B, "service_ids": [SERVICE_B], "branch_ids": [BRANCH]},
        ],
        "branches": [{"id": BRANCH, "name": "Main"}],
    }


def test_mixed_category_preflight_builds_one_customer_proposal_with_two_persistence_visits() -> None:
    adapter = _Adapter(
        {
            (SERVICE_A, DAY): _result(
                SERVICE_A,
                [_slot(SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00", device_key="candela")],
            ),
            (SERVICE_B, DAY): _result(
                SERVICE_B,
                [_slot(SERVICE_B, DOCTOR_B, "2026-09-20T09:30:00+00:00", "2026-09-20T10:15:00+00:00")],
            ),
        }
    )
    catalog = _mixed_category_catalog()
    normalized = normalize_compound_turn_plan(
        TurnPlan(steps=[_booking(0, SERVICE_A, DOCTOR_A), _booking(1, SERVICE_B, DOCTOR_B)]),
        catalog=catalog,
    )
    preflighted = preflight_compound_visit_plan(
        normalized,
        context=_context(adapter, catalog=catalog),
        timezone_name="Africa/Cairo",
        visit_group_id="mixed-proposal",
    )
    prepared, task = _prepare_cross_category_compound_proposal(
        preflighted,
        current_task=None,
        workspace=SimpleNamespace(id=WORKSPACE),
        patient=SimpleNamespace(id=PATIENT),
        catalog=catalog,
        now=datetime(2026, 9, 12, 12, 0, tzinfo=UTC),
        turn_id="mixed-proposal-turn",
    )

    assert task is not None
    assert task.status == "awaiting_confirmation"
    assert task.write_authorization.authorized is False
    assert task.requested_service_ids == [SERVICE_A, SERVICE_B]
    assert task.grouped is None
    assert task.proposal is not None
    assert len(task.proposal.visits) == 2
    assert task.proposal.visits[0].service_ids == [SERVICE_A]
    assert task.proposal.visits[1].service_ids == [SERVICE_B]
    assert task.proposal.visits[0].doctor_id == DOCTOR_A
    assert task.proposal.visits[1].doctor_id == DOCTOR_B
    assert task.proposal.visits[0].device_key == "candela"
    assert task.proposal.visits[1].device_key is None
    assert task.proposal.visits[1].start_at >= task.proposal.visits[0].end_at
    assert len(prepared.steps) == 1
    assert prepared.steps[0].response_goal == "booking_proposal"
    assert prepared.steps[0].write_intent is None


def test_ra_g7_compound_proposal_continuation_restores_resources_and_rebuilds_proposal() -> None:
    day = date(2026, 10, 17)
    catalog = {
        "services": [
            {
                "id": SERVICE_A,
                "name": "Underarm",
                "duration_minutes": 30,
                "operational_category": "laser",
                "requires_laser_device": True,
                "laser_devices": [
                    {
                        "device_key": "candela",
                        "device_name": "Candela",
                        "configured": True,
                        "duration_minutes": 30,
                        "price_minor": 10_000,
                    }
                ],
            },
            {
                "id": SERVICE_B,
                "name": "Bikini",
                "duration_minutes": 30,
                "operational_category": "laser",
                "requires_laser_device": True,
                "laser_devices": [
                    {
                        "device_key": "candela",
                        "device_name": "Candela",
                        "configured": True,
                        "duration_minutes": 30,
                        "price_minor": 10_000,
                    }
                ],
            },
            {
                "id": SERVICE_C,
                "name": "Dermatology",
                "duration_minutes": 30,
                "operational_category": "dermatology",
                "requires_laser_device": False,
            },
        ],
        "doctors": [
            {
                "id": DOCTOR_A,
                "name": "Laser Doctor",
                "service_ids": [SERVICE_A, SERVICE_B],
                "branch_ids": [BRANCH],
            },
            {
                "id": DOCTOR_B,
                "name": "Dermatology Doctor",
                "service_ids": [SERVICE_C],
                "branch_ids": [BRANCH],
            },
        ],
        "branches": [{"id": BRANCH, "name": "Clinic"}],
        "appointments": [],
    }
    semantic_context = build_semantic_context(catalog)
    laser_start = datetime.fromisoformat("2026-10-17T18:00:00+03:00")
    laser_end = datetime.fromisoformat("2026-10-17T18:30:00+03:00")
    derm_end = datetime.fromisoformat("2026-10-17T19:00:00+03:00")
    laser_visit = BookingProposalVisit(
        service_ids=[SERVICE_A, SERVICE_B],
        main_service_id=SERVICE_A,
        additional_service_ids=[SERVICE_B],
        branch_id=BRANCH,
        doctor_id=DOCTOR_A,
        start_at=laser_start,
        end_at=laser_end,
        device_key="candela",
        additional_service_device_keys={SERVICE_B: "candela"},
    )
    derm_visit = BookingProposalVisit(
        service_ids=[SERVICE_C],
        main_service_id=SERVICE_C,
        branch_id=BRANCH,
        doctor_id=DOCTOR_B,
        start_at=laser_end,
        end_at=derm_end,
    )
    proposal = BookingProposal(
        proposal_id="ra-g7-existing",
        patient_id=str(PATIENT),
        service_ids=[SERVICE_A, SERVICE_B, SERVICE_C],
        main_service_id=SERVICE_A,
        additional_service_ids=[SERVICE_B],
        branch_id=BRANCH,
        doctor_id=DOCTOR_A,
        start_at=laser_start,
        end_at=laser_end,
        device_key="candela",
        additional_service_device_keys={SERVICE_B: "candela"},
        visits=[laser_visit, derm_visit],
        created_at=datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
        expires_at=datetime(2026, 10, 17, 12, 15, tzinfo=UTC),
    )
    state = BookingTaskState(
        status="awaiting_confirmation",
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
        constraints=CustomerConstraints(
            service_id=SERVICE_B,
            doctor_id=DOCTOR_A,
            branch_id=BRANCH,
            device_key="candela",
            date=DateConstraint(mode="exact", start_date=day.isoformat()),
            time=TimeConstraint(mode="exact", start_time="18:00"),
        ),
        requested_service_ids=[SERVICE_A, SERVICE_B, SERVICE_C],
        service_device_keys={SERVICE_A: "candela", SERVICE_B: "candela"},
        proposal=proposal,
        grouped=None,
    )
    turn = TiaTurnUnderstanding(
        operations=[
            TurnOperation(
                type="book",
                entities=TurnEntities(
                    date=DateConstraint(mode="exact", start_date=day.isoformat()),
                    time=TimeConstraint(mode="exact", start_time="18:00"),
                ),
                execution_intent="execute",
                active_task_relationship="continue",
                continues_previous=True,
                grouped_booking_action="preserve_group",
            )
        ]
    )

    restored, restored_groups = restore_grouped_booking_understanding(
        turn,
        active_task=state,
        context=semantic_context,
    )
    recollapsed, service_sets, visit_groups = recollapse_restored_booking_visit_groups(
        restored,
        semantic_context=semantic_context,
        catalog=catalog,
        restored_visit_groups=restored_groups,
    )
    plan = plan_turn(
        recollapsed,
        PlannerContext(
            semantic_context=semantic_context,
            active_task=state,
            now=datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
        ),
    )
    plan = tag_booking_service_sets(plan, service_sets=service_sets)
    normalized = normalize_compound_turn_plan(
        plan,
        catalog=catalog,
        operation_visit_groups=visit_groups,
    )
    adapter = _Adapter(
        {
            (SERVICE_A, day): _result(
                SERVICE_A,
                [
                    _slot(
                        SERVICE_A,
                        DOCTOR_A,
                        "2026-10-17T15:00:00+00:00",
                        "2026-10-17T15:30:00+00:00",
                        device_key="candela",
                    )
                ],
            ),
            (SERVICE_C, day): _result(
                SERVICE_C,
                [
                    _slot(
                        SERVICE_C,
                        DOCTOR_B,
                        "2026-10-17T15:30:00+00:00",
                        "2026-10-17T16:00:00+00:00",
                    )
                ],
            ),
        }
    )
    preflighted = preflight_compound_visit_plan(
        normalized,
        context=_context(adapter, catalog=catalog),
        timezone_name="Africa/Cairo",
        visit_group_id="ra-g7-continuation",
    )

    assert len(preflighted.steps) == 2
    assert [step.facts["doctor_id"] for step in preflighted.steps] == [DOCTOR_A, DOCTOR_B]
    assert preflighted.steps[0].facts["device_key"] == "candela"
    assert preflighted.steps[1].facts.get("device_key") is None
    assert [step.facts["time"]["start_time"] for step in preflighted.steps] == ["18:00", "18:30"]
    assert all(step.facts.get("compound_visit_no_joint_window") is not True for step in preflighted.steps)

    prepared, rebuilt = _prepare_cross_category_compound_proposal(
        preflighted,
        current_task=state,
        workspace=SimpleNamespace(id=WORKSPACE),
        patient=SimpleNamespace(id=PATIENT),
        catalog=catalog,
        now=datetime(2026, 10, 17, 12, 0, tzinfo=UTC),
        turn_id="ra-g7-continuation",
    )

    assert rebuilt is not None
    assert rebuilt.status == "awaiting_confirmation"
    assert rebuilt.requested_service_ids == [SERVICE_A, SERVICE_B, SERVICE_C]
    assert rebuilt.grouped is None
    assert rebuilt.proposal is not None
    assert len(rebuilt.proposal.visits) == 2
    assert rebuilt.proposal.visits[0].service_ids == [SERVICE_A, SERVICE_B]
    assert rebuilt.proposal.visits[1].service_ids == [SERVICE_C]
    assert rebuilt.proposal.visits[0].doctor_id == DOCTOR_A
    assert rebuilt.proposal.visits[1].doctor_id == DOCTOR_B
    assert rebuilt.proposal.visits[0].device_key == "candela"
    assert rebuilt.proposal.visits[1].device_key is None
    assert len(prepared.steps) == 1
    assert prepared.steps[0].response_goal == "booking_proposal"
    assert prepared.steps[0].write_intent is None


@pytest.mark.parametrize("case", ["valid", "missing_pair", "missing_timing", "unavailable", "wrong_device", "wrong_duration"])
def test_independent_device_compound_review_from_semantic_request(case):
    from app.agents.v2.turn_contract import EntityReference, ServiceDeviceSelection
    from app.services.agent_v2.state_rules import booking_proposal_is_current
    from app.services.agent_v2.turn_normalization import (
        collapse_booking_service_sets,
        expand_multi_service_operations,
        guard_multiple_booking_writes,
    )

    catalog = _mixed_category_catalog()
    catalog["services"].append({
        "id": SERVICE_C, "name": "Laser C", "duration_minutes": 15,
        "operational_category": "laser", "requires_laser_device": True,
        "laser_devices": [{"device_key": "deka", "device_name": "Deka",
                           "configured": True, "duration_minutes": 15,
                           "price_minor": 12000, "currency": "EGP"}],
    })
    catalog["doctors"][0]["service_ids"].append(SERVICE_C)
    context = build_semantic_context(catalog)
    def ref(kind, value):
        return next(r for r, target in context.reference_map.items()
                    if target.kind == kind and target.canonical_id == value)
    pairs = [ServiceDeviceSelection(service_ref=ref("service", SERVICE_A),
                                    device_ref=ref("device", "candela")),
             ServiceDeviceSelection(service_ref=ref("service", SERVICE_C),
                                    device_ref=ref("device", "deka"))]
    if case == "missing_pair":
        pairs.pop()
    common = {"date": DateConstraint(mode="exact", start_date=DAY.isoformat()),
              "time": TimeConstraint(mode="exact", start_time="12:00", start_time_ambiguity="none"),
              "branch": EntityReference(ref=ref("branch", BRANCH))}
    turn = TiaTurnUnderstanding(operations=[
        TurnOperation(type="book", execution_intent="execute", entities=TurnEntities(
            **common, service=EntityReference(candidate_refs=[ref("service", SERVICE_A),
                           ref("service", SERVICE_C)], candidate_mode="set"),
            doctor=EntityReference(ref=ref("doctor", DOCTOR_A)), service_device_selections=pairs,
        )),
        TurnOperation(type="book", execution_intent="execute", entities=TurnEntities(
            **common, service=EntityReference(ref=ref("service", SERVICE_B)),
            doctor=EntityReference(ref=ref("doctor", DOCTOR_B)),
        )),
    ])
    if case == "missing_timing":
        turn = turn.model_copy(update={"operations": [op.model_copy(update={
            "entities": op.entities.model_copy(update={"date": None, "time": None})
        }) for op in turn.operations]})
    turn, sets = collapse_booking_service_sets(turn, semantic_context=context, catalog=catalog)
    turn, groups = expand_multi_service_operations(turn, semantic_context=context, booking_service_sets=sets)
    now = datetime(2026, 9, 12, 12, tzinfo=UTC)
    plan = plan_turn(turn, PlannerContext(semantic_context=context, active_task=None, now=now))
    plan = tag_booking_service_sets(plan, service_sets=sets, catalog=catalog)
    plan = guard_multiple_booking_writes(normalize_compound_turn_plan(
        plan, catalog=catalog, operation_visit_groups=groups,
    ))
    assert all(step.write_intent is None for step in plan.steps)
    if case == "missing_timing":
        from app.services.agent_v2.state_executor import apply_step_state
        assert plan.steps[0].clarification_field == "date"
        draft = apply_step_state(None, step=plan.steps[0], operation=turn.operations[0],
            reads=None, now=now, turn_id="draft-date", catalog=catalog).active_task
        assert draft.service_device_keys == {SERVICE_A: "candela", SERVICE_C: "deka"}
        date_op = TurnOperation(type="continue_active", execution_intent="execute",
            active_task_relationship="continue", entities=TurnEntities(
                date=DateConstraint(mode="exact", start_date=DAY.isoformat())))
        date_plan = plan_turn(TiaTurnUnderstanding(operations=[date_op]),
            PlannerContext(semantic_context=context, active_task=draft, now=now))
        assert date_plan.steps[0].clarification_field == "time"
        draft = apply_step_state(draft, step=date_plan.steps[0], operation=date_op,
            reads=None, now=now, turn_id="draft-time", catalog=catalog).active_task
        time_op = TurnOperation(type="continue_active", execution_intent="execute",
            active_task_relationship="continue", entities=TurnEntities(
                time=TimeConstraint(mode="exact", start_time="12:00")))
        plan = plan_turn(TiaTurnUnderstanding(operations=[time_op]),
            PlannerContext(semantic_context=context, active_task=draft, now=now))
        assert len(plan.steps) == 2 and all(step.write_intent is None for step in plan.steps)
        assert plan.steps[0].facts["service_device_keys"] == {SERVICE_A: "candela", SERVICE_C: "deka"}
        adapter = _Adapter({
            (SERVICE_A, DAY): _result(SERVICE_A, [_slot(
                SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00",
                device_key="candela",
            )]),
            (SERVICE_B, DAY): _result(SERVICE_B, [_slot(
                SERVICE_B, DOCTOR_B, "2026-09-20T09:30:00+00:00", "2026-09-20T10:15:00+00:00",
            )]),
        })
        verified = preflight_compound_visit_plan(plan, context=_context(adapter, catalog=catalog),
            timezone_name="Africa/Cairo", visit_group_id="draft-timing")
        reply_plan, ready = _prepare_cross_category_compound_proposal(verified,
            current_task=draft, workspace=SimpleNamespace(id=WORKSPACE),
            patient=SimpleNamespace(id=PATIENT), catalog=catalog, now=now, turn_id="resume-time")
        assert ready is not None and ready.proposal is not None
        assert ready.proposal.service_ids == [SERVICE_A, SERVICE_C, SERVICE_B]
        assert ready.proposal.visits[0].additional_service_device_keys == {SERVICE_C: "deka"}
        assert not ready.write_authorization.authorized
        assert len(reply_plan.steps) == 1 and reply_plan.steps[0].write_intent is None
        return
    if case == "missing_pair":
        from app.services.agent_v2.state_executor import apply_step_state

        assert len(plan.steps) == 1 and plan.steps[0].disposition == "clarify"
        assert plan.steps[0].clarification_field == "device"
        draft = apply_step_state(None, step=plan.steps[0], operation=turn.operations[0],
            reads=None, now=now, turn_id="draft", catalog=catalog).active_task
        assert draft.grouped is not None
        assert draft.requested_service_ids == [SERVICE_A, SERVICE_C, SERVICE_B]
        assert draft.service_device_keys == {SERVICE_A: "candela"}
        assert draft.proposal is None and not draft.write_authorization.authorized
        invalid_op = TurnOperation(type="continue_active", execution_intent="execute",
            active_task_relationship="continue", entities=TurnEntities(
                service=EntityReference(ref=ref("service", SERVICE_C)),
                device=EntityReference(ref=ref("device", "candela"))))
        rejected = plan_turn(TiaTurnUnderstanding(operations=[invalid_op]),
            PlannerContext(semantic_context=context, active_task=draft, now=now))
        assert rejected.steps[0].write_intent is None
        invalidated = apply_step_state(draft, step=rejected.steps[0], operation=invalid_op,
            reads=None, now=now, turn_id="invalid", catalog=catalog).active_task
        assert invalidated.grouped is None and invalidated.proposal is None
        assert not invalidated.write_authorization.authorized
        assert invalidated.requested_service_ids == draft.requested_service_ids

        # Persistence round-trip retains canonical choices, not ephemeral model refs.
        draft = type(draft).model_validate(draft.model_dump(mode="json"))
        continuation = TiaTurnUnderstanding(operations=[TurnOperation(
            type="continue_active", execution_intent="execute", active_task_relationship="continue",
            entities=TurnEntities(device=EntityReference(ref=ref("device", "deka"))),
        )])
        resumed = plan_turn(continuation, PlannerContext(semantic_context=context, active_task=draft, now=now))
        assert len(resumed.steps) == 2
        assert all(step.write_intent is None for step in resumed.steps)
        adapter = _Adapter({
            (SERVICE_A, DAY): _result(SERVICE_A, [_slot(
                SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", "2026-09-20T09:30:00+00:00",
                device_key="candela",
            )]),
            (SERVICE_B, DAY): _result(SERVICE_B, [_slot(
                SERVICE_B, DOCTOR_B, "2026-09-20T09:30:00+00:00", "2026-09-20T10:15:00+00:00",
            )]),
        })
        verified = preflight_compound_visit_plan(resumed, context=_context(adapter, catalog=catalog),
            timezone_name="Africa/Cairo", visit_group_id="draft-resume")
        reply_plan, ready = _prepare_cross_category_compound_proposal(verified,
            current_task=draft, workspace=SimpleNamespace(id=WORKSPACE),
            patient=SimpleNamespace(id=PATIENT), catalog=catalog, now=now, turn_id="resume")
        assert ready is not None and ready.proposal is not None
        assert ready.proposal.service_ids == [SERVICE_A, SERVICE_C, SERVICE_B]
        assert ready.proposal.visits[0].additional_service_device_keys == {SERVICE_C: "deka"}
        assert not ready.write_authorization.authorized
        assert len(reply_plan.steps) == 1 and reply_plan.steps[0].operation_index == 0
        assert reply_plan.steps[0].write_intent is None
        return
    assert len(plan.steps) == 2
    assert all(step.facts["independent_compound_review"] for step in plan.steps)
    assert plan.steps[0].facts["service_device_keys"] == {SERVICE_A: "candela", SERVICE_C: "deka"}
    assert "service_device_keys" not in plan.steps[0].reads[0].parameters
    end = "2026-09-20T09:45:00+00:00" if case == "wrong_duration" else "2026-09-20T09:30:00+00:00"
    adapter = _Adapter({
        (SERVICE_A, DAY): _result(SERVICE_A, [_slot(
            SERVICE_A, DOCTOR_A, "2026-09-20T09:00:00+00:00", end,
            device_key="deka" if case == "wrong_device" else "candela",
        )]),
        (SERVICE_B, DAY): _result(SERVICE_B, [] if case == "unavailable" else [_slot(
            SERVICE_B, DOCTOR_B, end, "2026-09-20T10:30:00+00:00",
        )]),
    })
    preflighted = preflight_compound_visit_plan(
        plan, context=_context(adapter, catalog=catalog), timezone_name="Africa/Cairo",
        visit_group_id="independent-review",
    )
    prepared, task = _prepare_cross_category_compound_proposal(
        preflighted, current_task=None, workspace=SimpleNamespace(id=WORKSPACE),
        patient=SimpleNamespace(id=PATIENT), catalog=catalog, now=now, turn_id="independent-review",
    )
    assert all(request.service_id != SERVICE_C for request in adapter.requests)
    assert all(step.write_intent is None for step in prepared.steps)
    if case != "valid":
        assert task is None
        assert len(prepared.steps) == 1
        assert prepared.steps[0].facts["independent_compound_unresolved"]
        return
    assert task is not None and task.proposal is not None
    summary = prepared.steps[0].facts["booking_proposal_summary"]
    assert summary["services"] == ["Laser A (Candela)", "Laser C (Deka)", "Dermatology"]
    assert summary["visits"][0]["services"] == ["Laser A (Candela)", "Laser C (Deka)"]
    assert summary["visits"][0]["device_key"] is None
    assert task.status == "awaiting_confirmation"
    assert task.independent_service_devices
    assert not task.write_authorization.authorized
    assert len(task.proposal.visits) == 2
    assert task.proposal.visits[0].additional_service_device_keys == {SERVICE_C: "deka"}
    assert task.proposal.visits[1].service_ids == [SERVICE_B]
    assert task.service_device_keys == {SERVICE_A: "candela", SERVICE_C: "deka"}
    assert booking_proposal_is_current(task, proposal_id=task.proposal.proposal_id, now=now)
    confirmed = plan_turn(TiaTurnUnderstanding(operations=[TurnOperation(
        type="confirm_booking_proposal", execution_intent="execute", entities=TurnEntities(),
    )]), PlannerContext(semantic_context=context, active_task=task, now=now))
    assert len(confirmed.steps) == 1
    assert confirmed.steps[0].write_intent.kind == "booking_proposal"
    assert confirmed.steps[0].write_intent.parameters["proposal"]["visits"][0]["additional_service_device_keys"] == {SERVICE_C: "deka"}

    from app.services.agent_v2.state_executor import apply_step_state

    correction = TurnOperation(
        type="continue_active", execution_intent="execute", active_task_relationship="continue",
        entities=TurnEntities(time=TimeConstraint(mode="exact", start_time="13:00")),
    )
    blocked = plan_turn(TiaTurnUnderstanding(operations=[correction]),
                        PlannerContext(semantic_context=context, active_task=task, now=now))
    assert blocked.steps[0].write_intent is None
    assert blocked.steps[0].facts["independent_device_selection_rejected"]
    pending = apply_step_state(task, step=blocked.steps[0], operation=correction,
        reads=None, now=now, turn_id="correction", catalog=catalog).active_task
    assert pending.proposal is None and pending.independent_device_selection_pending
    assert pending.requested_service_ids == task.requested_service_ids
    assert pending.service_device_keys == task.service_device_keys
    old_confirm = plan_turn(TiaTurnUnderstanding(operations=[TurnOperation(
        type="confirm_booking_proposal", execution_intent="execute", entities=TurnEntities(),
    )]), PlannerContext(semantic_context=context, active_task=pending, now=now))
    assert old_confirm.steps[0].write_intent is None

    # A full restatement rebuilds the whole group, not one component.
    restated = plan_turn(turn, PlannerContext(semantic_context=context, active_task=pending, now=now))
    assert len(restated.steps) == 2
    assert all(step.write_intent is None for step in restated.steps)
    restated = tag_booking_service_sets(restated, service_sets=sets, catalog=catalog)
    restated = guard_multiple_booking_writes(normalize_compound_turn_plan(
        restated, catalog=catalog, operation_visit_groups=groups,
    ))
    verified = preflight_compound_visit_plan(
        restated, context=_context(adapter, catalog=catalog), timezone_name="Africa/Cairo",
        visit_group_id="independent-rebuilt",
    )
    _, rebuilt = _prepare_cross_category_compound_proposal(
        verified, current_task=pending, workspace=SimpleNamespace(id=WORKSPACE),
        patient=SimpleNamespace(id=PATIENT), catalog=catalog, now=now, turn_id="rebuilt",
    )
    assert rebuilt is not None and rebuilt.proposal is not None
    assert not rebuilt.independent_device_selection_pending
    assert not rebuilt.write_authorization.authorized
    assert rebuilt.proposal.proposal_id != task.proposal.proposal_id
    assert rebuilt.service_device_keys == task.service_device_keys
    assert rebuilt.requested_service_ids == task.requested_service_ids
    assert booking_proposal_is_current(rebuilt, proposal_id=rebuilt.proposal.proposal_id, now=now)
    assert not booking_proposal_is_current(rebuilt, proposal_id=task.proposal.proposal_id, now=now)


@pytest.mark.parametrize("same_device", [False, True])
@pytest.mark.parametrize("doctor_filter", [False, True])
def test_independent_compound_stateful_harness_three_turns(monkeypatch, same_device, doctor_filter):
    from dataclasses import replace

    from langchain_core.messages import HumanMessage

    from app.agents.v2.turn_contract import EntityReference, ServiceDeviceSelection
    from app.services.agent_v2 import stateful_test_harness as harness
    from scripts.run_independent_device_live_review import (
        BRANCH,
        DERM_DOCTOR,
        DOCTOR,
        NOW,
        A,
        B,
        C,
        fixture,
    )

    env = fixture(compound=True, same_device=same_device)
    laser_doctor_id = DOCTOR
    laser_doctor_name = "Dr. Test"
    if doctor_filter:
        laser_doctor_id = "zzz-multi-service"
        laser_doctor_name = "Dr. Multi"
        bad_doctor_id = "aaa-bikini-only"
        env.catalog["doctors"] = [
            {"id": bad_doctor_id, "name": "Dr. Bikini Only", "service_ids": [B],
             "branch_ids": [BRANCH]},
            {"id": laser_doctor_id, "name": laser_doctor_name, "service_ids": [A, B],
             "branch_ids": [BRANCH]},
            {"id": DERM_DOCTOR, "name": "Dr. Skin", "service_ids": [C],
             "branch_ids": [BRANCH]},
        ]
        base_slot = dict(env.slots[0])
        good_slot = {**base_slot, "doctor_id": laser_doctor_id, "doctor_name": laser_doctor_name}
        bad_slot = {**base_slot, "doctor_id": bad_doctor_id, "doctor_name": "Dr. Bikini Only"}
        env = replace(env, slots=[bad_slot, good_slot, env.slots[-1]])
    context = build_semantic_context(env.catalog)

    def ref(kind, value):
        return next(r for r, target in context.reference_map.items()
                    if target.kind == kind and target.canonical_id == value)

    first = TiaTurnUnderstanding(operations=[
        TurnOperation(type="book", execution_intent="execute", entities=TurnEntities(
            service=EntityReference(candidate_refs=[ref("service", A), ref("service", B)], candidate_mode="set"),
            service_device_selections=[
                ServiceDeviceSelection(service_ref=ref("service", A), device_ref=ref("device", "candela")),
                ServiceDeviceSelection(service_ref=ref("service", B),
                                       device_ref=ref("device", "candela" if same_device else "deka")),
            ],
            doctor=(EntityReference(ref=ref("doctor", DOCTOR)) if not doctor_filter else None),
            branch=EntityReference(ref=ref("branch", BRANCH)),
        )),
        TurnOperation(type="book", execution_intent="execute", entities=TurnEntities(
            service=EntityReference(ref=ref("service", C)),
            doctor=EntityReference(ref=ref("doctor", DERM_DOCTOR)),
            branch=EntityReference(ref=ref("branch", BRANCH)),
        )),
    ])
    second = TiaTurnUnderstanding(operations=[TurnOperation(
        type="continue_active", execution_intent="execute", active_task_relationship="continue",
        entities=TurnEntities(date=DateConstraint(mode="exact", start_date="2026-12-11"),
                              time=TimeConstraint(mode="exact", start_time="08:00",
                                  start_time_ambiguity="twelve_hour")),
    )])
    third = TiaTurnUnderstanding(operations=[TurnOperation(
        type="confirm_booking_proposal", execution_intent="execute", entities=TurnEntities(),
    )])
    turns = iter([first, second, third])
    monkeypatch.setattr(harness, "interpret_customer_turn_v2", lambda **kw: next(turns))
    monkeypatch.setattr(harness, "compose_v2_customer_reply", lambda **kw: ("Test reply", "test"))

    def run(message, active=None):
        return harness.run_v2_stateful_fixture_turn(
            history=[HumanMessage(content=message)], local_now=NOW, env=env,
            active_task=active, simulate_writes=True,
        )

    collecting = run("Book laser on two devices, then dermatology")
    assert collecting.active_task.grouped is not None
    assert collecting.active_task.requested_service_ids == [A, B, C]
    assert all(t.simulated_write is None for t in collecting.traces)
    review = run("December 11 at 20:00", collecting.active_task)
    assert review.active_task.proposal is not None
    assert len(review.active_task.proposal.visits) == 2
    assert review.active_task.proposal.visits[0].additional_service_device_keys == {A: "candela"}
    assert review.active_task.proposal.visits[0].doctor_id == laser_doctor_id
    assert all(t.simulated_write is None for t in review.traces)
    completed = run("Confirm the entire booking", review.active_task)
    assert completed.active_task is None
    assert [t.simulated_write for t in completed.traces if t.simulated_write] == ["booking_proposal"]
    expected_bikini = "Bikini" if same_device else "Bikini (Deka)"
    expected_underarm = "Underarm" if same_device else "Underarm (Candela)"
    assert completed.outcomes[-1].facts["service_name"] == (
        f"{expected_underarm} + {expected_bikini} + Dermatology"
    )
    from app.agents.v2.terminal_composer import deterministic_terminal_fallback
    from app.services.agent_v2.response_contract import build_customer_response_contract

    contract = build_customer_response_contract(list(completed.outcomes))
    facts = {f.key: f.value for f in contract.units[0].facts}
    assert set(facts) == {"confirmed_visits"}
    assert [v["doctor_name"] for v in facts["confirmed_visits"]] == [laser_doctor_name, "Dr. Skin"]
    assert facts["confirmed_visits"][0]["service_name"] == (
        "Underarm (Candela) + Bikini (Candela)" if same_device
        else "Underarm (Candela) + Bikini (Deka)"
    )
    reply = deterministic_terminal_fallback(contract, arabic=False)
    assert f"8 PM, with {laser_doctor_name}" in reply
    assert "Dermatology:" in reply and "8:30 PM, with Dr. Skin" in reply


def test_independent_compound_scoped_time_change_requires_scope_clarification():
    from datetime import timedelta

    from app.agents.v2.turn_contract import EntityReference
    from app.services.agent_v2.state import GroupedBookingState
    from app.services.agent_v2.state_executor import apply_step_state

    catalog = _mixed_category_catalog()
    context = build_semantic_context(catalog)
    service_ref = next(
        ref for ref, target in context.reference_map.items()
        if target.kind == "service" and target.canonical_id == SERVICE_B
    )
    now = datetime(2026, 9, 12, 12, tzinfo=UTC)
    day = DateConstraint(mode="exact", start_date=DAY.isoformat())
    clock = TimeConstraint(mode="exact", start_time="12:00", start_time_ambiguity="none")
    components = [
        CustomerConstraints(service_id=SERVICE_A, doctor_id=DOCTOR_A, branch_id=BRANCH,
                            device_key="candela", date=day, time=clock),
        CustomerConstraints(service_id=SERVICE_B, doctor_id=DOCTOR_B, branch_id=BRANCH,
                            date=day, time=clock),
    ]
    proposal = BookingProposal(
        proposal_id="old-compound-quote", patient_id=str(PATIENT),
        service_ids=[SERVICE_A, SERVICE_B], main_service_id=SERVICE_A,
        additional_service_ids=[SERVICE_B], branch_id=BRANCH, doctor_id=DOCTOR_A,
        start_at=datetime(2026, 9, 20, 9, tzinfo=UTC),
        end_at=datetime(2026, 9, 20, 9, 30, tzinfo=UTC), device_key="candela",
        created_at=now, expires_at=now + timedelta(minutes=15),
    )
    task = BookingTaskState(
        status="awaiting_confirmation",
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
        constraints=components[0], requested_service_ids=[SERVICE_A, SERVICE_B],
        service_device_keys={SERVICE_A: "candela"}, independent_service_devices=True,
        proposal=proposal, grouped=GroupedBookingState(components=components),
    )
    operation = TurnOperation(
        type="continue_active", execution_intent="execute",
        active_task_relationship="continue", grouped_booking_action="preserve_group",
        entities=TurnEntities(
            service=EntityReference(ref=service_ref),
            time=TimeConstraint(mode="exact", start_time="14:00", start_time_ambiguity="none"),
        ),
    )
    plan = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=now))
    step = plan.steps[0]
    assert step.disposition == "clarify"
    assert step.write_intent is None
    assert step.facts.get("independent_compound_scope_ambiguous") is True

    transition = apply_step_state(task, step=step, operation=operation, reads=None,
        now=now, turn_id="scoped-time-correction", catalog=catalog)
    updated = transition.active_task
    assert isinstance(updated, BookingTaskState)
    assert updated.grouped == task.grouped
    assert updated.service_device_keys == task.service_device_keys
    assert updated.proposal is None
    assert updated.status == "collecting"
    assert not updated.write_authorization.authorized


def test_independent_compound_scoped_branch_change_preserves_other_visit():
    from app.agents.v2.turn_contract import EntityReference
    from app.services.agent_v2.state import GroupedBookingState

    catalog = _mixed_category_catalog()
    new_branch = "branch-secondary"
    catalog["branches"].append({"id": new_branch, "name": "Secondary Branch"})
    context = build_semantic_context(catalog)

    def ref(kind, value):
        return next(r for r, target in context.reference_map.items()
                    if target.kind == kind and target.canonical_id == value)

    now = datetime(2026, 9, 12, 12, tzinfo=UTC)
    day = DateConstraint(mode="exact", start_date=DAY.isoformat())
    clock = TimeConstraint(mode="exact", start_time="12:00", start_time_ambiguity="none")
    components = [
        CustomerConstraints(service_id=SERVICE_A, doctor_id=DOCTOR_A, branch_id=BRANCH,
                            device_key="candela", date=day, time=clock),
        CustomerConstraints(service_id=SERVICE_B, doctor_id=DOCTOR_B, branch_id=BRANCH,
                            date=day, time=clock),
    ]
    task = BookingTaskState(
        status="collecting",
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
        constraints=components[0], requested_service_ids=[SERVICE_A, SERVICE_B],
        service_device_keys={SERVICE_A: "candela"}, independent_service_devices=True,
        grouped=GroupedBookingState(components=components),
    )
    operation = TurnOperation(
        type="continue_active", execution_intent="execute",
        active_task_relationship="continue", grouped_booking_action="preserve_group",
        entities=TurnEntities(
            service=EntityReference(ref=ref("service", SERVICE_B)),
            branch=EntityReference(ref=ref("branch", new_branch)),
        ),
    )
    plan = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=task, now=now))
    assert len(plan.steps) == 2
    by_service = {step.facts["service_id"]: step for step in plan.steps}
    laser = by_service[SERVICE_A].reads[0].parameters
    secondary = by_service[SERVICE_B].reads[0].parameters
    assert laser["branch_id"] == BRANCH
    assert laser["doctor_id"] == DOCTOR_A
    assert secondary["branch_id"] == new_branch
    assert secondary.get("doctor_id") is None
    assert all(step.write_intent is None for step in plan.steps)


def test_independent_compound_stale_catalog_clears_only_on_booking_continuation():
    from app.services.agent_v2.state_executor import apply_step_state

    catalog = _mixed_category_catalog()
    task = BookingTaskState(
        constraints=CustomerConstraints(
            service_id=SERVICE_A, device_key="candela", branch_id=BRANCH,
        ),
        requested_service_ids=[SERVICE_A, SERVICE_B],
        service_device_keys={SERVICE_A: "candela"},
        independent_service_devices=True,
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
    )
    stale_catalog = {
        **catalog,
        "services": [row for row in catalog["services"] if row["id"] != SERVICE_B],
    }
    context = build_semantic_context(stale_catalog)

    unrelated = TurnOperation(
        type="appointment_list", execution_intent="informational", entities=TurnEntities(),
    )
    unrelated_plan = plan_turn(TiaTurnUnderstanding(operations=[unrelated]),
        PlannerContext(semantic_context=context, active_task=task,
                       now=datetime(2026, 9, 12, 12, tzinfo=UTC)))
    assert unrelated_plan.steps[0].state_action != "cancel_active"

    continuation = TurnOperation(
        type="continue_active", execution_intent="execute",
        active_task_relationship="continue", entities=TurnEntities(),
    )
    stale_plan = plan_turn(TiaTurnUnderstanding(operations=[continuation]),
        PlannerContext(semantic_context=context, active_task=task,
                       now=datetime(2026, 9, 12, 12, tzinfo=UTC)))
    assert len(stale_plan.steps) == 1
    assert stale_plan.steps[0].disposition == "clarify"
    assert stale_plan.steps[0].state_action == "cancel_active"
    assert stale_plan.steps[0].facts["independent_booking_catalog_stale"] is True
    transition = apply_step_state(
        task, step=stale_plan.steps[0], operation=continuation, reads=None,
        now=datetime(2026, 9, 12, 12, tzinfo=UTC), turn_id="stale-catalog",
        catalog=stale_catalog,
    )
    assert transition.active_task is None


def test_independent_compound_explicit_fresh_booking_replaces_existing_group():
    from app.agents.v2.turn_contract import EntityReference, ServiceDeviceSelection

    catalog = _mixed_category_catalog()
    catalog["services"].append({
        "id": SERVICE_C, "name": "Laser C", "duration_minutes": 45,
        "operational_category": "laser", "requires_laser_device": True,
        "laser_devices": [{
            "device_key": "deka", "device_name": "Deka", "configured": True,
            "duration_minutes": 45, "price_minor": 20000, "currency": "EGP",
        }],
    })
    context = build_semantic_context(catalog)

    def ref(kind, value):
        return next(r for r, target in context.reference_map.items()
                    if target.kind == kind and target.canonical_id == value)

    active = BookingTaskState(
        constraints=CustomerConstraints(service_id=SERVICE_A, device_key="candela"),
        requested_service_ids=[SERVICE_A, SERVICE_B],
        service_device_keys={SERVICE_A: "candela"},
        independent_service_devices=True,
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
    )
    operation = TurnOperation(
        type="book", execution_intent="execute", fresh_task=True,
        active_task_relationship="replace",
        entities=TurnEntities(
            service=EntityReference(
                candidate_refs=[ref("service", SERVICE_A), ref("service", SERVICE_C)],
                candidate_mode="set",
            ),
            service_device_selections=[
                ServiceDeviceSelection(service_ref=ref("service", SERVICE_A),
                                       device_ref=ref("device", "candela")),
                ServiceDeviceSelection(service_ref=ref("service", SERVICE_C),
                                       device_ref=ref("device", "deka")),
            ],
        ),
    )
    plan = plan_turn(TiaTurnUnderstanding(operations=[operation]),
        PlannerContext(semantic_context=context, active_task=active,
                       now=datetime(2026, 9, 12, 12, tzinfo=UTC)))
    assert len(plan.steps) == 1
    assert plan.steps[0].disposition == "read"
    assert plan.steps[0].state_action == "replace_active"
    assert plan.steps[0].facts["requested_service_ids"] == [SERVICE_A, SERVICE_C]
    assert plan.steps[0].write_intent is None
