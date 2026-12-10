from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agents.v2.semantic_context import SemanticContext, resolve_service_device_selections
from app.agents.v2.time_resolution import (
    classify_operation_bare_clock,
    resolve_bare_clock_constraint,
)
from app.agents.v2.turn_contract import (
    DateConstraint,
    TiaTurnUnderstanding,
    TimeConstraint,
    TurnOperation,
)
from app.services.agent_v2.branch_task_resolution import resolve_scheduling_branch_parameters
from app.services.agent_v2.multi_service_booking import (
    MultiServiceBookingError,
    configured_laser_device_keys,
    laser_service_ids,
    select_main_service_id,
    service_operational_category,
    validate_service_device_keys,
)
from app.services.agent_v2.outcome import ResponseGoal
from app.services.agent_v2.reference_resolution import (
    customer_safe_reference_option,
    resolve_verified_availability_reference,
)
from app.services.agent_v2.state import (
    ActiveTaskState,
    BookingTaskState,
    CustomerConstraints,
    GroupedBookingState,
    OptionChoice,
    OptionSnapshot,
    RescheduleTaskState,
)
from app.services.agent_v2.state_rules import (
    TIME_CORRECTION_AUTHORITY_FACT,
    booking_proposal_is_current,
    option_snapshot_is_current,
)

PlanDisposition = Literal[
    "read",
    "clarify",
    "state_update",
    "write_ready",
    "handoff",
    "respond",
    "blocked",
]
ReadKind = Literal[
    "service_catalog",
    "service_catalog_set",
    "clinic_info",
    "doctors",
    "availability",
    "appointments",
    "customer_profile",
    "customer_history",
    "customer_packages",
    "package_offers",
    "package_refund_quote",
    "pulse_balance",
    "pulse_packs",
    "pulse_pack_offers",
    "pulse_billing_settings",
]
WriteKind = Literal[
    "booking",
    "booking_proposal",
    "confirm_appointment",
    "cancel_appointment",
    "reschedule",
    "buy_package",
    "cancel_package",
    "buy_pulse_pack",
    "follow_up",
    "marketing_update",
]
StateAction = Literal[
    "none",
    "start_booking",
    "start_reschedule",
    "replace_active",
    "update_active",
    "select_active",
    "cancel_active",
]
ClarificationField = Literal[
    "service",
    "doctor",
    "branch",
    "device",
    "date",
    "time",
    "appointment",
    "package",
    "selection",
    "follow_up_time",
    "marketing_consent",
    "intent",
    "availability_reference",
]


class StrictPlannerModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadRequest(StrictPlannerModel):
    kind: ReadKind
    parameters: dict[str, object] = Field(default_factory=dict)


class WriteIntent(StrictPlannerModel):
    kind: WriteKind
    authorized: bool
    parameters: dict[str, object] = Field(default_factory=dict)
    requires_verification: bool = True


class PlanStep(StrictPlannerModel):
    operation_index: int
    operation_type: str
    disposition: PlanDisposition
    reads: list[ReadRequest] = Field(default_factory=list)
    write_intent: WriteIntent | None = None
    state_action: StateAction = "none"
    response_goal: ResponseGoal | None = None
    clarification_field: ClarificationField | None = None
    facts: dict[str, object] = Field(default_factory=dict)


class TurnPlan(StrictPlannerModel):
    steps: list[PlanStep] = Field(default_factory=list)
    handoff_category: str | None = None
    handoff_priority: str | None = None


class VerificationFacts(StrictPlannerModel):
    appointment_match_count: int | None = None
    exact_slot_match_count: int | None = None
    package_offer_match_count: int | None = None
    pulse_offer_match_count: int | None = None
    requires_human: bool = False
    verified_parameters: dict[str, object] = Field(default_factory=dict)


@dataclass(frozen=True)
class PlannerContext:
    semantic_context: SemanticContext
    active_task: ActiveTaskState | None
    now: datetime
    pending_choice: OptionSnapshot | None = None
    explicit_user_time: str | None = None
    availability_reference_exact_time: str | None = None
    recent_read_context: dict[str, object] | None = None
    availability_reference_context: dict[str, object] | None = None


def _canonical_entity(
    operation: TurnOperation,
    field: str,
    *,
    kind: str,
    semantic_context: SemanticContext,
) -> tuple[str | None, bool, list[str]]:
    entity = getattr(operation.entities, field)
    if entity is None:
        return None, False, []
    if entity.ref:
        resolved = semantic_context.resolve(entity.ref, expected_kind=kind)
        if resolved is not None:
            return resolved, False, []
    grounded = [
        item
        for ref in entity.candidate_refs
        if (item := semantic_context.resolve(ref, expected_kind=kind)) is not None
    ]
    if entity.candidate_mode == "set" and grounded:
        return None, False, list(dict.fromkeys(grounded))
    return None, bool(grounded), []


def _base_parameters(
    operation: TurnOperation,
    context: PlannerContext,
) -> tuple[dict[str, object], dict[str, bool]]:
    values: dict[str, object] = {}
    ambiguous: dict[str, bool] = {}
    for field, kind, output_key, set_key in (
        ("service", "service", "service_id", "service_ids"),
        ("doctor", "doctor", "doctor_id", "doctor_ids"),
        ("branch", "branch", "branch_id", "branch_ids"),
        ("device", "device", "device_key", "device_keys"),
        ("appointment", "appointment", "appointment_id", "appointment_ids"),
        ("package", "package", "package_id", "package_ids"),
    ):
        value, is_ambiguous, requested_set = _canonical_entity(
            operation,
            field,
            kind=kind,
            semantic_context=context.semantic_context,
        )
        if value is not None:
            values[output_key] = value
        if requested_set:
            values[set_key] = requested_set
        ambiguous[field] = is_ambiguous

    if operation.entities.date is not None:
        values["date"] = operation.entities.date.model_dump(mode="json")
    if operation.entities.time is not None:
        values["time"] = operation.entities.time.model_dump(mode="json")
    if operation.entities.package_sessions is not None:
        values["package_sessions"] = operation.entities.package_sessions
    if operation.entities.pulse_count is not None:
        values["pulse_count"] = operation.entities.pulse_count
    if operation.entities.marketing_consent is not None:
        values["marketing_consent"] = operation.entities.marketing_consent
    if operation.entities.follow_up_at_local is not None:
        values["follow_up_at_local"] = operation.entities.follow_up_at_local
    values["package_usage"] = operation.package_usage
    return values, ambiguous


def _apply_bare_clock_policy(
    *,
    index: int,
    operation: TurnOperation,
    params: dict[str, object],
    context: PlannerContext,
) -> tuple[dict[str, object], PlanStep | None]:
    """Apply clinic-hours-aware bare-clock authority after branch/date resolution."""
    if operation.clock_source != "bare_spoken_12h" or operation.entities.time is None:
        return params, None

    raw_date = params.get("date")
    date_constraint: DateConstraint | None = None
    if isinstance(raw_date, dict):
        try:
            date_constraint = DateConstraint.model_validate(raw_date)
        except ValueError:
            date_constraint = None
    raw_branch = params.get("branch_id")
    branch_id = str(raw_branch) if raw_branch not in (None, "") else None
    resolution = classify_operation_bare_clock(
        operation,
        context.semantic_context,
        date_constraint=date_constraint,
        branch_id=branch_id,
    )
    facts = {
        "clock_source": operation.clock_source,
        "bare_clock_resolution_status": resolution.status,
        "candidate_clocks": list(resolution.candidate_clocks),
        "valid_operating_hour_candidates": list(
            resolution.valid_operating_hour_candidates
        ),
        "effective_operating_hours": [
            {"weekday": weekday, "start": start, "end": end}
            for weekday, start, end in resolution.operating_hours
        ],
        "resolved_branch_id": resolution.branch_id,
        "requested_date": resolution.requested_date,
    }
    if resolution.status == "resolved" and resolution.constraint is not None:
        return {
            **params,
            "time": resolution.constraint.model_dump(mode="json"),
        }, None
    if resolution.status == "clarify_period":
        return params, _clarify(
            index=index,
            operation=operation,
            field="time",
            facts={**params, **facts, "clock_period_clarification": True},
        )
    if resolution.status == "outside_operating_hours":
        return params, PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="blocked",
            response_goal="requested_time_unavailable",
            facts={**params, **facts, "clock_outside_operating_hours": True},
        )
    # Missing date/branch context is not an AM/PM question. Preserve the semantic
    # clock and let the normal planner gather the missing canonical constraint.
    return params, None


def _verified_reference_parameters(resolution: dict[str, object]) -> dict[str, object]:
    """Bind one Python-verified displayed option back to canonical booking facts."""
    option = resolution.get("option")
    slot = option.get("slot") if isinstance(option, dict) else None
    if not isinstance(option, dict) or not isinstance(slot, dict):
        return {}

    params: dict[str, object] = {}
    for source, target in (
        ("service_id", "service_id"),
        ("doctor_id", "doctor_id"),
        ("branch_id", "branch_id"),
        ("laser_device_key", "device_key"),
    ):
        value = slot.get(source)
        if value not in (None, ""):
            params[target] = str(value)

    start_local = slot.get("start_local") or slot.get("start_at")
    if isinstance(start_local, str) and start_local:
        try:
            selected_at = datetime.fromisoformat(start_local)
        except ValueError:
            selected_at = None
        if selected_at is not None:
            params["date"] = {
                "mode": "exact",
                "start_date": selected_at.date().isoformat(),
                "end_date": None,
            }
            params["time"] = {
                "mode": "exact",
                "start_time": selected_at.strftime("%H:%M"),
                "end_time": None,
                "start_time_ambiguity": "none",
            }
    return params


_EXPLICIT_TIME_AUTHORITY_PARAM = "_explicit_user_time_24h"


def _active_task_exact_time(context: PlannerContext) -> str | None:
    task = context.active_task
    if isinstance(task, BookingTaskState):
        constraint = task.constraints.time
    elif isinstance(task, RescheduleTaskState):
        constraint = task.replacement.time
    else:
        constraint = None
    if constraint is None or constraint.mode != "exact" or not constraint.start_time:
        return None
    return str(constraint.start_time).strip()[:5] or None


def _explicit_time_authority_parameters(
    operation: TurnOperation,
    context: PlannerContext,
) -> dict[str, object]:
    explicit = str(context.explicit_user_time or "").strip()[:5]
    constraint = operation.entities.time
    operation_exact = (
        str(constraint.start_time or "").strip()[:5]
        if constraint is not None and constraint.mode == "exact"
        else ""
    )
    selection = operation.selection
    selection_time = (
        str(selection.time or "").strip()[:5]
        if selection is not None and selection.kind == "time"
        else ""
    )

    if explicit:
        if operation_exact == explicit or selection_time == explicit:
            return {_EXPLICIT_TIME_AUTHORITY_PARAM: explicit}
        return {}

    persisted_exact = _active_task_exact_time(context)
    if not persisted_exact:
        return {}
    # A confirmation/continuation turn may omit the time entirely. Preserve the
    # prior exact task constraint as the write authority. If this turn explicitly
    # carries a different semantic time, let state progression own that change.
    if operation_exact and operation_exact != persisted_exact:
        return {}
    if selection_time and selection_time != persisted_exact:
        return {}
    return {_EXPLICIT_TIME_AUTHORITY_PARAM: persisted_exact}


def _source_appointment_parameters(
    operation: TurnOperation,
    context: PlannerContext,
    *,
    fallback: dict[str, object],
) -> dict[str, object] | None:
    """Resolve current lifecycle identity before falling back to an older selected target."""
    selector = operation.source_appointment
    selector_params: dict[str, object] = {}
    selector_has_identity = False
    selector_has_unresolved_identity = False

    if selector is not None:
        for field, kind, key in (
            ("appointment", "appointment", "appointment_id"),
            ("service", "service", "service_id"),
            ("doctor", "doctor", "doctor_id"),
            ("device", "device", "device_key"),
        ):
            entity = getattr(selector, field)
            if entity is None:
                continue
            entity_has_identity = (
                entity.ref is not None
                or entity.text not in (None, "")
                or bool(entity.candidate_refs)
            )
            if not entity_has_identity:
                continue
            selector_has_identity = True
            if entity.ref is None:
                selector_has_unresolved_identity = True
                continue
            value = context.semantic_context.resolve(entity.ref, expected_kind=kind)
            if value is None:
                selector_has_unresolved_identity = True
                continue
            selector_params[key] = value
        if selector.date is not None:
            selector_has_identity = True
            selector_params["date"] = selector.date.model_dump(mode="json")
        if selector.time is not None:
            selector_has_identity = True
            selector_params["time"] = selector.time.model_dump(mode="json")

    pending = context.pending_choice
    pending_target_id: str | None = None
    if (
        pending is not None
        and pending.purpose == "appointment_target"
        and pending.lifecycle_action == operation.type
        and context.now < pending.expires_at
        and len(pending.options) == 1
    ):
        selected_id = pending.options[0].payload.get("appointment_id")
        if selected_id not in (None, ""):
            pending_target_id = str(selected_id)

    # A source_appointment belongs to the current turn. If it identifies a different
    # lifecycle target, it must win over an older singleton selected on a previous turn.
    # If that current identity is only partially/unresolvably grounded, fail closed rather
    # than reusing the stale singleton for a destructive write.
    if pending_target_id is not None and selector_has_identity:
        if selector_has_unresolved_identity:
            return None
        return selector_params

    if pending_target_id is not None:
        return {"appointment_id": pending_target_id}

    if selector is None:
        if operation.type == "reschedule":
            appointment_id = fallback.get("appointment_id")
            return {"appointment_id": appointment_id} if appointment_id is not None else {}
        return {
            key: value
            for key, value in fallback.items()
            if key in {"appointment_id", "service_id", "doctor_id", "device_key", "date", "time"}
        }

    return selector_params


def _service_requires_laser_device(
    operation: TurnOperation,
    context: PlannerContext,
) -> bool:
    service = operation.entities.service
    if service is None or service.ref is None:
        return False
    target = context.semantic_context.reference_map.get(service.ref)
    if target is None or target.kind != "service":
        return False
    return target.metadata.get("requires_laser_device") is True


def _slot_ambiguity_field(step: PlanStep) -> ClarificationField:
    params = step.write_intent.parameters if step.write_intent is not None else {}
    if "doctor_id" not in params:
        return "doctor"
    if bool(step.facts.get("service_requires_laser_device")) and "device_key" not in params:
        return "device"
    return "selection"


def _clarify(
    *,
    index: int,
    operation: TurnOperation,
    field: ClarificationField,
    goal: ResponseGoal = "clarification",
    facts: dict[str, object] | None = None,
) -> PlanStep:
    return PlanStep(
        operation_index=index,
        operation_type=operation.type,
        disposition="clarify",
        response_goal=goal,
        clarification_field=field,
        facts=dict(facts or {}),
    )


def _availability_reference_clarification(
    *,
    index: int,
    operation: TurnOperation,
    resolution: dict[str, object],
) -> PlanStep:
    raw_dimensions = resolution.get("ambiguous_dimensions")
    dimensions = (
        [str(item) for item in raw_dimensions if str(item) in {"doctor", "device"}]
        if isinstance(raw_dimensions, list)
        else []
    )
    field: ClarificationField = (
        dimensions[0] if len(dimensions) == 1 else "availability_reference"
    )
    status = str(resolution.get("status") or "unavailable")
    exact_time = str(resolution.get("exact_time") or "").strip()[:5]
    return _clarify(
        index=index,
        operation=operation,
        field=field,
        facts={
            "verified_availability_reference": True,
            "availability_reference_reason": status,
            **(
                {"availability_reference_pending_time": exact_time}
                if exact_time and status == "window_ambiguous"
                else {}
            ),
        },
    )


def resolve_same_turn_verified_service_dependency(
    step: PlanStep,
    *,
    operation: TurnOperation,
    verified_appointment_parameters: dict[str, object] | None,
) -> PlanStep:
    """Resolve relational pricing only from a prior same-turn verified appointment read."""
    if (
        operation.type != "pricing"
        or operation.same_turn_service_source != "verified_appointment"
        or step.disposition != "clarify"
        or step.clarification_field != "service"
    ):
        return step

    verified = dict(verified_appointment_parameters or {})
    service_id = verified.get("service_id")
    if service_id in (None, ""):
        return step

    facts = {**step.facts, "service_id": service_id}
    device_key = verified.get("device_key")
    if device_key not in (None, ""):
        facts["device_key"] = device_key

    return step.model_copy(
        update={
            "disposition": "read",
            "reads": [
                ReadRequest(
                    kind="service_catalog",
                    parameters={"service_id": service_id},
                )
            ],
            "write_intent": None,
            "state_action": "none",
            "response_goal": "answer_price",
            "clarification_field": None,
            "facts": facts,
        }
    )


def _safety_handoff(turn: TiaTurnUnderstanding) -> TurnPlan | None:
    signals = set(turn.safety_signals)
    if "urgent_medical" in signals:
        return TurnPlan(steps=[], handoff_category="medical", handoff_priority="urgent")
    if "medical" in signals:
        return TurnPlan(steps=[], handoff_category="medical", handoff_priority="high")
    if "payment_dispute" in signals:
        return TurnPlan(steps=[], handoff_category="payment", handoff_priority="normal")
    if "complaint" in signals:
        return TurnPlan(steps=[], handoff_category="complaint", handoff_priority="high")
    if "privacy_issue" in signals:
        return TurnPlan(steps=[], handoff_category="customer_request", handoff_priority="high")
    return None


def _selection_snapshot(context: PlannerContext) -> OptionSnapshot | None:
    state = context.active_task
    if state is not None and option_snapshot_is_current(state, now=context.now):
        return state.option_snapshot
    pending = context.pending_choice
    if pending is not None and context.now < pending.expires_at:
        return pending
    return None


def _selected_snapshot_option(
    operation: TurnOperation,
    context: PlannerContext,
) -> OptionChoice | None:
    snapshot = _selection_snapshot(context)
    if snapshot is None or operation.selection is None:
        return None

    selection = operation.selection
    if selection.kind == "index" and selection.index is not None:
        index = selection.index - 1
        if 0 <= index < len(snapshot.options):
            return snapshot.options[index]
        return None
    if selection.kind == "ref" and selection.ref is not None:
        matches = [item for item in snapshot.options if item.ref == selection.ref]
        return matches[0] if len(matches) == 1 else None
    if selection.kind == "time" and selection.time is not None:
        matches = [
            item
            for item in snapshot.options
            if str(item.payload.get("start_time_24h") or "")[:5] == selection.time[:5]
        ]
        return matches[0] if len(matches) == 1 else None
    return None


def _plan_select_active(index: int, operation: TurnOperation, context: PlannerContext) -> PlanStep:
    state = context.active_task
    snapshot = _selection_snapshot(context)
    selected = _selected_snapshot_option(operation, context)
    if snapshot is None or selected is None:
        return _clarify(index=index, operation=operation, field="selection")

    purpose = snapshot.purpose
    if purpose == "appointment" and snapshot.lifecycle_action is not None:
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="clarify",
            response_goal="clarification",
            clarification_field="date" if snapshot.lifecycle_action == "reschedule" else "intent",
            facts={
                "choice_purpose": purpose,
                "lifecycle_action": snapshot.lifecycle_action,
                "selected_option": selected.model_dump(mode="json"),
            },
        )

    if state is None or state.option_snapshot is None:
        return _clarify(index=index, operation=operation, field="selection")

    if purpose == "booking_slot":
        if isinstance(state, BookingTaskState) and state.independent_service_devices:
            # Never let the legacy direct-write selection path discard the service map.
            # A verified displayed reference is handled by the orchestrator; a raw
            # snapshot selection here must restart normal price/availability progression.
            if (
                state.independent_device_selection_pending
                or snapshot != state.option_snapshot
                or not snapshot.is_current(task_version=state.version, now=context.now)
            ):
                return _clarify(index=index, operation=operation, field="selection")
            payload = selected.payload
            device = payload.get("laser_device_key") or payload.get("device_key")
            if (
                payload.get("service_id") != state.constraints.service_id
                or device != state.constraints.device_key
                or not payload.get("doctor_id") or not payload.get("branch_id")
            ):
                return _clarify(index=index, operation=operation, field="selection")
            try:
                local_start = datetime.fromisoformat(str(payload.get("start_local") or ""))
                date = DateConstraint(mode="exact", start_date=local_start.date().isoformat())
                time = TimeConstraint(mode="exact", start_time=local_start.strftime("%H:%M"),
                                      start_time_ambiguity="none")
            except (ValueError, TypeError):
                return _clarify(index=index, operation=operation, field="selection")
            return PlanStep(
                operation_index=index, operation_type=operation.type, disposition="state_update",
                state_action="update_active", response_goal="clarification",
                facts={
                    "service_id": state.constraints.service_id, "device_key": device,
                    "doctor_id": payload["doctor_id"], "branch_id": payload["branch_id"],
                    "date": date.model_dump(mode="json"), "time": time.model_dump(mode="json"),
                    "verified_booking_slot_selection": True,
                    "verified_availability_reference": True,
                    "verified_selection_time": time.model_dump(mode="json"),
                    "requested_service_ids": list(state.requested_service_ids),
                    "service_device_keys": dict(state.service_device_keys),
                    "independent_device_operation": True, "booking_proposal_required": True,
                },
            )
        commercial_key = (
            f"{state.constraints.service_id}|{state.constraints.device_key or 'none'}|"
            f"{'package' if state.constraints.package_usage == 'use_existing' else 'standalone'}"
            if isinstance(state, BookingTaskState) and state.constraints.service_id is not None
            else None
        )
        commercial_presented = (
            isinstance(state, BookingTaskState)
            and commercial_key is not None
            and (
                state.derived.commercial_basis_presented_key == commercial_key
                or (
                    state.constraints.device_key is not None
                    and state.constraints.package_usage != "use_existing"
                    and state.derived.commercial_basis_presented_device_key
                    == state.constraints.device_key
                )
            )
        )
        authorized = (
            operation.execution_intent == "execute"
            and state.task_type == "booking"
            and state.write_authorization.authorized
            and state.write_authorization.operation == "booking"
            and commercial_presented
        )
        if not authorized:
            if (
                operation.execution_intent == "execute"
                and isinstance(state, BookingTaskState)
                and not commercial_presented
                and state.constraints.service_id is not None
            ):
                return PlanStep(
                    operation_index=index,
                    operation_type=operation.type,
                    disposition="read",
                    reads=[
                        ReadRequest(
                            kind=(
                                "customer_packages"
                                if state.constraints.package_usage == "use_existing"
                                else "service_catalog"
                            ),
                            parameters={
                                **{
                                    key: value
                                    for key, value in {
                                        "service_id": state.constraints.service_id,
                                        "device_key": state.constraints.device_key,
                                    }.items()
                                    if value not in (None, "")
                                },
                                **(
                                    {"usable_only": True}
                                    if state.constraints.package_usage == "use_existing"
                                    else {}
                                ),
                            },
                        )
                    ],
                    state_action="update_active",
                    response_goal=(
                        "package_information"
                        if state.constraints.package_usage == "use_existing"
                        else "answer_price"
                    ),
                    facts={
                        **dict(selected.payload),
                        "service_id": state.constraints.service_id,
                        "device_key": state.constraints.device_key,
                        "commercial_basis_key": commercial_key,
                        "booking_commercial_basis_step": True,
                        "booking_next_field": "booking",
                    },
                )
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="respond",
                state_action="select_active",
                response_goal="present_availability",
                facts={"selected_option": selected.model_dump(mode="json")},
            )
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="write_ready",
            state_action="select_active",
            write_intent=WriteIntent(
                kind="booking",
                authorized=True,
                parameters={
                    **dict(selected.payload),
                    **_explicit_time_authority_parameters(operation, context),
                },
                requires_verification=True,
            ),
            response_goal="booking_completed",
            facts={"selected_option_ref": selected.ref},
        )

    if purpose == "reschedule_slot":
        authorized = (
            operation.execution_intent == "execute"
            and isinstance(state, RescheduleTaskState)
            and state.write_authorization.authorized
            and state.write_authorization.operation == "reschedule"
        )
        if not authorized:
            return _clarify(index=index, operation=operation, field="selection")

        target = getattr(state, "target", None)
        target_appointment_id = str(getattr(target, "appointment_id", "") or "").strip()
        selected_appointment_id = str(selected.payload.get("appointment_id") or "").strip()
        if not target_appointment_id:
            return _clarify(index=index, operation=operation, field="appointment")
        if selected_appointment_id and selected_appointment_id != target_appointment_id:
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="blocked",
                response_goal="clarification",
                clarification_field="appointment",
                facts={
                    "reason": "reschedule_target_conflict",
                    "selected_option_ref": selected.ref,
                },
            )

        parameters = {
            **dict(selected.payload),
            **_explicit_time_authority_parameters(operation, context),
        }
        parameters["appointment_id"] = target_appointment_id
        parameters["_reschedule_required_fields_resolved"] = True
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="write_ready",
            state_action="select_active",
            write_intent=WriteIntent(
                kind="reschedule",
                authorized=True,
                parameters=parameters,
                requires_verification=True,
            ),
            response_goal="reschedule_completed",
            facts={"selected_option_ref": selected.ref},
        )

    return PlanStep(
        operation_index=index,
        operation_type=operation.type,
        disposition="state_update",
        state_action="select_active",
        facts={
            "choice_purpose": purpose,
            "selected_option": selected.model_dump(mode="json"),
        },
    )


def _informational_write_read(
    index: int,
    operation: TurnOperation,
    params: dict[str, object],
    *,
    active_task: object | None = None,
) -> PlanStep | None:
    """Keep informational lifecycle requests read-only and preserve review-first booking tasks."""
    if operation.execution_intent == "execute":
        return None
    if operation.type == "book":
        state_action = (
            "update_active"
            if isinstance(active_task, BookingTaskState)
            else "start_booking"
            if active_task is None
            else "none"
        )
        if "service_id" not in params:
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="clarify",
                state_action=state_action,
                response_goal="clarification",
                clarification_field="service",
                facts=params,
            )
        if "date" in params:
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="read",
                reads=[ReadRequest(kind="availability", parameters=params)],
                state_action=state_action,
                response_goal="present_availability",
                facts=params,
            )
        if operation.fresh_task:
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="clarify",
                state_action=state_action,
                response_goal="clarification",
                clarification_field="date",
                facts=params,
            )
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[
                ReadRequest(
                    kind="service_catalog",
                    parameters={"service_id": params["service_id"]},
                )
            ],
            state_action=state_action,
            response_goal="answer_service",
            facts=params,
        )
    if operation.type in {"confirm_appointment", "cancel_appointment"}:
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="appointments", parameters=params)],
            response_goal="answer_customer_history",
            facts=params,
        )
    if operation.type == "reschedule":
        reads = [ReadRequest(kind="appointments", parameters=params)]
        if "date" in params and "service_id" in params:
            reads.append(ReadRequest(kind="availability", parameters={**params, "reschedule": True}))
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=reads,
            response_goal="present_availability" if len(reads) > 1 else "answer_customer_history",
            facts=params,
        )
    if operation.type == "buy_package":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="package_offers", parameters=params)],
            response_goal="package_information",
            facts=params,
        )
    if operation.type == "cancel_package":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="customer_packages", parameters=params)],
            response_goal="package_information",
            facts=params,
        )
    if operation.type == "buy_pulse_pack":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="pulse_pack_offers", parameters=params)],
            response_goal="pulse_information",
            facts=params,
        )
    if operation.type in {"follow_up", "marketing_update"}:
        return _clarify(index=index, operation=operation, field="intent")
    return None


def _plan_verified_availability_reference(
    *,
    index: int,
    operation: TurnOperation,
    context: PlannerContext,
) -> PlanStep | None:
    selection = operation.selection
    if (
        operation.type != "availability"
        or not operation.continues_previous
        or selection is None
        or selection.kind not in {"index", "relative", "ref"}
    ):
        return None
    reference_context = context.availability_reference_context or context.recent_read_context
    reference_exact_time = (
        context.availability_reference_exact_time or context.explicit_user_time
    )
    resolution = resolve_verified_availability_reference(
        selection,
        reference_context,
        explicit_user_time=reference_exact_time,
    )
    status = str(resolution.get("status") or "unavailable")
    if status == "resolved":
        option = resolution.get("option")
        if isinstance(option, dict):
            safe_option = customer_safe_reference_option(option)
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="respond",
                response_goal="availability_reference",
                facts={
                    "verified_availability_reference": True,
                    "availability_reference_index": resolution.get("index"),
                    "availability_reference_option_ref": option.get("option_ref"),
                    "availability_reference_option": safe_option,
                },
            )
    return _availability_reference_clarification(
        index=index,
        operation=operation,
        resolution=resolution,
    )


def _plan_independent_booking(
    index: int,
    operation: TurnOperation,
    context: PlannerContext,
    params: dict[str, object],
    *,
    compound_book: bool,
) -> PlanStep:
    """Plan a single laser visit from explicit, server-grounded pairs."""
    task = context.active_task
    continuing = (
        isinstance(task, BookingTaskState)
        and not operation.fresh_task
        and operation.active_task_relationship != "replace"
    )
    if (
        continuing
        and operation.execution_intent == "execute"
        and operation.type in {"book", "continue_active"}
        and "time" in set(operation.active_task_corrected_fields)
        and operation.entities.time is not None
        and task.constraints.time is not None
        and (
            operation.entities.time.mode,
            operation.entities.time.start_time,
            operation.entities.time.end_time,
            operation.entities.time.start_time_ambiguity,
            operation.entities.time.end_time_ambiguity,
            operation.entities.time.spoken_period_hint,
        ) == (
            task.constraints.time.mode,
            task.constraints.time.start_time,
            task.constraints.time.end_time,
            task.constraints.time.start_time_ambiguity,
            task.constraints.time.end_time_ambiguity,
            task.constraints.time.spoken_period_hint,
        )
    ):
        return PlanStep(
            operation_index=index, operation_type=operation.type,
            disposition="clarify", state_action="update_active",
            response_goal="clarification", clarification_field="time",
            facts={
                "independent_device_operation": True,
                TIME_CORRECTION_AUTHORITY_FACT: "conflict",
            },
        )
    def reject(field="device"):
        return PlanStep(
            operation_index=index, operation_type=operation.type, disposition="clarify",
            response_goal="clarification", clarification_field=field,
            state_action="none",
            facts={"independent_device_operation": True, "independent_device_selection_rejected": True},
        )

    if compound_book:
        return reject()
    if operation.entities.service_device_selections:
        pairs = resolve_service_device_selections(
            operation.entities.service_device_selections, context.semantic_context
        )
        if pairs is None:
            return reject()
    else:
        pairs = {}
    raw_ids = params.get("service_ids")
    explicit_ids = (
        list(dict.fromkeys(str(item) for item in raw_ids))
        if isinstance(raw_ids, list) and raw_ids
        else [str(params["service_id"])] if params.get("service_id") else []
    )
    if operation.entities.service is not None:
        entity = operation.entities.service
        refs = [entity.ref] if entity.ref else list(entity.candidate_refs)
        if not refs or any(
            not ref or context.semantic_context.resolve(ref, expected_kind="service") is None
            for ref in refs
        ):
            return reject("service")
        if entity.candidate_refs and entity.candidate_mode != "set":
            return reject("service")
    if operation.entities.device is not None:
        # A single outstanding service can use the familiar device-choice reply.
        if not continuing or pairs or not isinstance(task, BookingTaskState):
            return reject()
        catalog = context.semantic_context.server_metadata.get("booking_service_catalog")
        if not isinstance(catalog, dict):
            return reject()
        required = set(laser_service_ids(catalog, task.requested_service_ids))
        selected_ids = set(task.service_device_keys)
        if task.constraints.service_id and task.constraints.device_key:
            selected_ids.add(task.constraints.service_id)
        missing = [
            sid for sid in task.requested_service_ids
            if sid in required and sid not in selected_ids
        ]
        target = explicit_ids[0] if len(explicit_ids) == 1 else missing[0] if len(missing) == 1 else None
        if target is None or not params.get("device_key"):
            return reject()
        pairs = {target: str(params["device_key"])}
    if operation.selection is not None:
        return reject()
    old_ids: list[str] = []
    old_keys: dict[str, str] = {}
    if continuing:
        assert isinstance(task, BookingTaskState)
        old_ids = list(task.requested_service_ids) or (
            [task.constraints.service_id] if task.constraints.service_id else []
        )
        old_keys = dict(task.service_device_keys)
        if task.constraints.service_id and task.constraints.device_key:
            old_keys.setdefault(task.constraints.service_id, task.constraints.device_key)
    if operation.grouped_booking_action == "remove_other_components":
        if not explicit_ids:
            return reject("service")
        service_ids = explicit_ids
    elif continuing:
        if set(explicit_ids) - set(old_ids) and operation.grouped_booking_action != "preserve_group":
            return reject("service")
        service_ids = list(dict.fromkeys([*old_ids, *explicit_ids]))
    else:
        service_ids = explicit_ids or list(pairs)
    if not service_ids or set(pairs) - set(service_ids):
        return reject("service")
    selected = {sid: old_keys[sid] for sid in service_ids if sid in old_keys}
    selected.update(pairs)
    catalog = context.semantic_context.server_metadata.get("booking_service_catalog")
    if not isinstance(catalog, dict):
        return reject()
    try:
        # Preserve the established operational-category boundary.
        if {service_operational_category(catalog, sid) for sid in service_ids} != {"laser"}:
            return reject("service")
        required = set(laser_service_ids(catalog, service_ids))
        if any(sid not in required or key not in configured_laser_device_keys(catalog, sid)
               for sid, key in selected.items()):
            return reject()
        if continuing and task.independent_device_selection_pending and not pairs:
            return reject()
        missing = required - set(selected)
        main = (
            (
                task.constraints.service_id
                if continuing
                and task.constraints.service_id in service_ids
                and selected.get(task.constraints.service_id)
                else next((sid for sid in service_ids if selected.get(sid)), service_ids[0])
            )
            if missing else select_main_service_id(catalog, service_ids, service_device_keys=selected)
        )
    except MultiServiceBookingError:
        return reject()
    main_requires_device = main in required
    main_device_key = selected.get(main)
    if not missing and main_requires_device and not main_device_key:
        return reject()
    if len(service_ids) == 1 and not continuing:
        # Preserve the existing single-service contract for fresh requests.
        return reject()
    if operation.entities.doctor is not None and not params.get("doctor_id"):
        return reject("doctor")
    if operation.entities.branch is not None and not params.get("branch_id"):
        return reject("branch")
    safe_params = {
        key: value for key, value in params.items()
        if key in {"doctor_id", "branch_id", "date", "time", "package_usage", "package_id"}
    }
    safe_params.update(
        service_id=main, device_key=selected.get(main),
        service_device_keys=selected, requested_service_ids=service_ids,
        booking_proposal_required=True, multi_service_single_appointment=len(service_ids) > 1,
        independent_device_operation=True,
    )
    if "doctor" in set(operation.cleared_active_task_fields):
        safe_params["doctor_id"] = None
    if safe_params.get("package_id") is not None:
        if safe_params.get("package_usage") == "avoid_existing":
            return _clarify(index=index, operation=operation, field="package", goal="ask_package_choice")
        safe_params["package_usage"] = "use_existing"
    if missing:
        return PlanStep(
            operation_index=index, operation_type=operation.type, disposition="clarify",
            state_action=(
                "none" if operation.execution_intent != "execute"
                else "update_active" if continuing
                else "replace_active" if task is not None
                else "start_booking"
            ),
            response_goal="clarification", clarification_field="device",
            facts={**safe_params, "independent_device_selection_pending": True,
                   "missing_device_service_ids": [sid for sid in service_ids if sid in missing]},
        )
    if operation.execution_intent != "execute":
        inherited_date = (
            task.constraints.date.model_dump(mode="json")
            if continuing and task.constraints.date is not None else None
        )
        inherited_time = (
            task.constraints.time.model_dump(mode="json")
            if continuing and task.constraints.time is not None else None
        )
        if safe_params.get("package_usage") == "use_existing":
            package_parameters: dict[str, object] = {
                "service_id": main, "usable_only": True,
            }
            if main_device_key is not None:
                package_parameters["device_key"] = main_device_key
            if safe_params.get("package_id") is not None:
                package_parameters["package_id"] = safe_params["package_id"]
            return PlanStep(
                operation_index=index, operation_type=operation.type, disposition="read",
                reads=[ReadRequest(kind="customer_packages", parameters=package_parameters)],
                state_action="none", response_goal="package_information",
                facts={
                    **safe_params, "requested_service_ids": service_ids,
                    "service_device_keys": selected, "independent_device_operation": True,
                },
            )
        date_value = safe_params.get("date") or inherited_date
        if date_value is None:
            return PlanStep(
                operation_index=index, operation_type=operation.type, disposition="clarify",
                state_action="none", response_goal="clarification", clarification_field="date",
                facts={
                    "requested_service_ids": service_ids, "service_device_keys": selected,
                    "independent_device_operation": True,
                },
            )
        doctor_value = safe_params.get("doctor_id")
        if doctor_value is None and continuing and "doctor" not in set(operation.cleared_active_task_fields):
            doctor_value = task.constraints.doctor_id
        branch_value = safe_params.get("branch_id")
        if branch_value is None and continuing:
            branch_value = task.constraints.branch_id
        time_value = safe_params.get("time") or inherited_time
        availability_params = {
            "service_id": main, "requested_service_ids": service_ids,
            "date": date_value,
            **({"device_key": main_device_key} if main_device_key is not None else {}),
            **({"doctor_id": doctor_value} if doctor_value is not None else {}),
            **({"branch_id": branch_value} if branch_value is not None else {}),
            **({"time": time_value} if time_value is not None else {}),
        }
        return PlanStep(
            operation_index=index, operation_type=operation.type, disposition="read",
            reads=[ReadRequest(kind="availability", parameters=availability_params)],
            state_action="none", response_goal="present_availability",
            facts={
                "requested_service_ids": service_ids, "service_device_keys": selected,
                "independent_device_operation": True,
                "service_requires_laser_device": main_requires_device,
                "exact_time_requested": bool(time_value and time_value.get("mode") == "exact"),
            },
        )
    commercial_path = "package" if safe_params.get("package_usage") == "use_existing" else "standalone"
    commercial_key = f"{main}|{main_device_key or 'none'}|{commercial_path}|" + json.dumps(
        selected, sort_keys=True, separators=(",", ":")
    )
    if continuing:
        if safe_params.get("package_usage") == "use_existing":
            package_parameters: dict[str, object] = {
                "service_id": main, "usable_only": True,
            }
            if main_device_key is not None:
                package_parameters["device_key"] = main_device_key
            if safe_params.get("package_id") is not None:
                package_parameters["package_id"] = safe_params["package_id"]
            return PlanStep(
                operation_index=index, operation_type=operation.type, disposition="read",
                reads=[ReadRequest(kind="customer_packages", parameters=package_parameters)],
                state_action="update_active", response_goal="package_information",
                facts={
                    **safe_params, "service_requires_laser_device": main_requires_device,
                    "booking_commercial_basis_step": True, "booking_device_price_step": True,
                    "commercial_basis_key": commercial_key,
                    "booking_next_field": "booking" if operation.entities.date is not None else "date",
                },
            )
        return PlanStep(
            operation_index=index, operation_type=operation.type, disposition="state_update",
            state_action="update_active", response_goal="clarification", facts=safe_params,
        )
    if operation.type != "book":
        return reject("intent")
    # Price/package and availability verification are owned by ordinary task progression.
    if safe_params.get("package_usage") == "use_existing":
        package_parameters: dict[str, object] = {
            "service_id": main, "usable_only": True,
        }
        if main_device_key is not None:
            package_parameters["device_key"] = main_device_key
        if safe_params.get("package_id") is not None:
            package_parameters["package_id"] = safe_params["package_id"]
        read = ReadRequest(kind="customer_packages", parameters=package_parameters)
    else:
        read = ReadRequest(kind="service_catalog_set", parameters={
            "service_ids": service_ids, "service_device_keys": selected,
        })
    return PlanStep(
        operation_index=index, operation_type=operation.type, disposition="read",
        state_action="replace_active" if task is not None else "start_booking",
        reads=[read],
        response_goal="package_information" if safe_params.get("package_usage") == "use_existing" else "answer_price",
        facts={
            **safe_params, "service_requires_laser_device": main_requires_device,
            "booking_commercial_basis_step": True, "booking_device_price_step": True,
            "commercial_basis_key": commercial_key,
            "booking_next_field": "booking" if operation.entities.date is not None else "date",
            "exact_time_requested": operation.entities.time is not None and operation.entities.time.mode == "exact",
        },
    )


def _plan_operation(
    index: int,
    operation: TurnOperation,
    context: PlannerContext,
    *,
    compound_book: bool = False,
) -> PlanStep:
    params, ambiguous = _base_parameters(operation, context)

    independent_booking_path = (
        operation.type in {"book", "continue_active"}
        and (
            operation.entities.service_device_selections
            or (isinstance(context.active_task, BookingTaskState)
                and context.active_task.independent_service_devices
                and not operation.fresh_task
                and operation.active_task_relationship != "replace")
        )
    )
    if independent_booking_path and ambiguous.get("package"):
        return _clarify(index=index, operation=operation, field="package", goal="ask_package_choice")
    if independent_booking_path:
        return _plan_independent_booking(
            index, operation, context, params, compound_book=compound_book
        )

    if operation.entities.service_device_selections:
        selected = resolve_service_device_selections(
            operation.entities.service_device_selections, context.semantic_context
        )
        if selected is None or operation.type != "pricing":
            return _clarify(index=index, operation=operation, field="device")
        if "package_sessions" in params or "package_id" in params:
            return _clarify(index=index, operation=operation, field="device")
        raw_ids = params.get("service_ids")
        if isinstance(raw_ids, list) and raw_ids:
            service_ids = [str(item) for item in raw_ids]
        elif params.get("service_id"):
            service_ids = [str(params["service_id"])]
        elif isinstance(context.active_task, BookingTaskState):
            service_ids = list(context.active_task.requested_service_ids)
        else:
            service_ids = list(selected)
        required = {
            target.canonical_id
            for target in context.semantic_context.reference_map.values()
            if target.kind == "service"
            and target.canonical_id in service_ids
            and target.metadata.get("requires_laser_device") is True
        }
        if set(selected) != required or len(service_ids) < 2:
            return _clarify(index=index, operation=operation, field="device")
        if params.get("device_key") and any(
            key != params["device_key"] for key in selected.values()
        ):
            return _clarify(index=index, operation=operation, field="device")
        read_parameters = {"service_ids": service_ids, "service_device_keys": selected}
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="service_catalog_set", parameters=read_parameters)],
            state_action="none",
            response_goal="answer_price",
            facts={
                "requested_service_ids": service_ids,
                "visit_total_price": True,
            },
        )

    if operation.type == "confirm_booking_proposal":
        task = context.active_task
        if not isinstance(task, BookingTaskState) or task.proposal is None:
            return _clarify(index=index, operation=operation, field="intent")
        if not booking_proposal_is_current(
            task, proposal_id=task.proposal.proposal_id, now=context.now
        ):
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="blocked",
                response_goal="clarification",
                facts={"booking_proposal_expired": True},
            )
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="write_ready",
            write_intent=WriteIntent(
                kind="booking_proposal",
                authorized=True,
                parameters={
                    "proposal_id": task.proposal.proposal_id,
                    "proposal": task.proposal.model_dump(mode="json"),
                    **_explicit_time_authority_parameters(operation, context),
                },
                requires_verification=False,
            ),
            state_action="none",
            response_goal="booking_completed",
            facts={
                "booking_proposal_confirmation": True,
                "requested_service_ids": list(task.proposal.service_ids),
            },
        )

    if (
        operation.type in {"book", "reschedule"}
        and operation.selection is not None
        and operation.selection.kind == "ref"
        and operation.selection.ref
    ):
        resolution = resolve_verified_availability_reference(
            operation.selection,
            context.availability_reference_context,
            explicit_user_time=(
                context.availability_reference_exact_time or context.explicit_user_time
            ),
        )
        if resolution.get("status") != "resolved":
            return _availability_reference_clarification(
                index=index,
                operation=operation,
                resolution=resolution,
            )
        params.update(_verified_reference_parameters(resolution))
        params["verified_availability_reference"] = True
        params["selected_option_ref"] = operation.selection.ref

    if operation.type == "human_support":
        financial = operation.financial_ownership == "reception"
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="handoff",
            response_goal="handoff",
            facts={
                "category": "payment" if financial else "customer_request",
                "priority": "normal",
                "preserve_active_task": financial,
            },
        )
    if operation.type == "social":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="respond",
            response_goal="social_ack",
        )
    if operation.type == "unclear":
        return _clarify(index=index, operation=operation, field="intent")
    if operation.type == "cancel_active":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="state_update",
            state_action="cancel_active",
            response_goal="clarification",
        )
    if operation.type == "select_active":
        return _plan_select_active(index, operation, context)
    if operation.type == "continue_active":
        if context.active_task is None:
            return _clarify(index=index, operation=operation, field="intent")
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="state_update",
            state_action="update_active",
            facts=params,
        )

    informational = _informational_write_read(
        index,
        operation,
        params,
        active_task=context.active_task,
    )
    if informational is not None:
        return informational

    if ambiguous.get("service") and operation.type not in {
        "confirm_appointment",
        "cancel_appointment",
        "reschedule",
    }:
        return _clarify(index=index, operation=operation, field="service", goal="ask_service_choice")
    if ambiguous.get("doctor") and not (
        operation.type == "availability" or (compound_book and operation.type == "book")
    ):
        return _clarify(index=index, operation=operation, field="doctor", goal="ask_doctor_choice")
    if ambiguous.get("device") and operation.type in {
        "doctor_info",
        "availability",
        "book",
        "package_info",
        "buy_package",
        "pulse_info",
        "buy_pulse_pack",
        "refund_quote",
        "reschedule",
    }:
        return _clarify(index=index, operation=operation, field="device")
    if ambiguous.get("appointment") and operation.type not in {
        "confirm_appointment",
        "cancel_appointment",
        "reschedule",
    }:
        return _clarify(
            index=index,
            operation=operation,
            field="appointment",
            goal="ask_appointment_choice",
        )
    if ambiguous.get("package"):
        return _clarify(index=index, operation=operation, field="package", goal="ask_package_choice")

    if operation.type == "pricing":
        package_pricing = "package_sessions" in params or "package_id" in params
        if package_pricing:
            if "service_id" not in params and "package_id" not in params:
                return _clarify(index=index, operation=operation, field="service")
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="read",
                reads=[ReadRequest(kind="package_offers", parameters=params)],
                response_goal="answer_price",
                facts=params,
            )
        if "service_id" not in params and isinstance(context.active_task, BookingTaskState):
            task = context.active_task
            active_service_ids = list(task.requested_service_ids)
            if not active_service_ids and task.grouped is not None:
                active_service_ids = [
                    component.service_id
                    for component in task.grouped.components
                    if component.service_id is not None
                ]
            if not active_service_ids and task.constraints.service_id is not None:
                active_service_ids = [task.constraints.service_id]
            active_service_ids = list(dict.fromkeys(active_service_ids))
            if task.independent_service_devices and len(active_service_ids) > 1:
                catalog = context.semantic_context.server_metadata.get("booking_service_catalog")
                if task.independent_device_selection_pending or not isinstance(catalog, dict):
                    return _clarify(index=index, operation=operation, field="device")
                try:
                    validate_service_device_keys(catalog, active_service_ids, task.service_device_keys)
                except MultiServiceBookingError:
                    return _clarify(index=index, operation=operation, field="device")
                # Cross-category compounds have one representative per visit. The
                # global longest service may belong to a later visit; validate the
                # durable representative only against its own stored device pair.
                representative = task.constraints.service_id
                if (
                    representative not in active_service_ids
                    or task.constraints.device_key != task.service_device_keys.get(representative)
                ):
                    return _clarify(index=index, operation=operation, field="device")
            grouped_device_keys = (
                [component.device_key for component in task.grouped.components]
                if task.grouped is not None
                else []
            )
            device_candidates = {
                key
                for key in [*task.service_device_keys.values(), *grouped_device_keys]
                if key is not None
            }
            visit_device_key = (
                task.proposal.device_key
                if task.proposal is not None and task.proposal.device_key is not None
                else task.constraints.device_key
                if task.constraints.device_key is not None
                else next(iter(device_candidates))
                if len(device_candidates) == 1
                else None
            )
            if len(active_service_ids) == 1:
                params = {**params, "service_id": active_service_ids[0]}
                if visit_device_key is not None:
                    params["device_key"] = visit_device_key
            elif len(active_service_ids) > 1:
                read_parameters: dict[str, object] = {
                    "service_ids": active_service_ids,
                }
                independent_keys = {
                    service_id: key
                    for service_id, key in task.service_device_keys.items()
                    if service_id in active_service_ids
                }
                if len(set(independent_keys.values())) > 1:
                    read_parameters["service_device_keys"] = independent_keys
                    visit_device_key = None
                elif visit_device_key is not None:
                    read_parameters["device_key"] = visit_device_key
                return PlanStep(
                    operation_index=index,
                    operation_type=operation.type,
                    disposition="read",
                    reads=[
                        ReadRequest(
                            kind="service_catalog_set",
                            parameters=read_parameters,
                        )
                    ],
                    state_action="none",
                    response_goal="answer_price",
                    facts={
                        **params,
                        "requested_service_ids": active_service_ids,
                        **(
                            {"device_key": visit_device_key}
                            if visit_device_key is not None
                            else {}
                        ),
                        "visit_total_price": True,
                        "listed_total_not_settlement": (
                            task.constraints.package_usage == "use_existing"
                        ),
                    },
                )
        if "service_id" not in params:
            return _clarify(index=index, operation=operation, field="service")
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="service_catalog", parameters={"service_id": params["service_id"]})],
            response_goal="answer_price",
            facts=params,
        )

    if operation.type == "service_info":
        service_params = (
            {"service_id": params["service_id"]}
            if "service_id" in params
            else {}
        )
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="service_catalog", parameters=service_params)],
            response_goal="answer_service",
            facts=params,
        )

    if operation.type == "doctor_info":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="doctors", parameters=params)],
            response_goal="answer_doctor",
            facts=params,
        )

    if operation.type == "clinic_info":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="clinic_info")],
            response_goal="answer_clinic_info",
        )

    if operation.type == "payment_info":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="clinic_info")],
            response_goal="answer_clinic_info",
            facts={
                "booking_requires_payment": False,
                "payment_execution_owner": "reception",
                "active_booking_in_progress": getattr(context.active_task, "task_type", None) == "booking",
            },
        )

    if operation.type == "availability":
        reference_step = _plan_verified_availability_reference(
            index=index, operation=operation, context=context
        )
        if reference_step is not None:
            return reference_step
        if "service_id" not in params:
            return _clarify(index=index, operation=operation, field="service")
        params, branch_refs, branch_reason = resolve_scheduling_branch_parameters(
            params, context=context.semantic_context
        )
        if branch_reason is not None:
            return _clarify(
                index=index,
                operation=operation,
                field="branch",
                facts={
                    **params,
                    "_verified_candidate_refs": branch_refs,
                    "branch_resolution_reason": branch_reason,
                },
            )
        params, bare_clock_step = _apply_bare_clock_policy(
            index=index,
            operation=operation,
            params=params,
            context=context,
        )
        if bare_clock_step is not None:
            return bare_clock_step
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="availability", parameters=params)],
            response_goal="present_availability",
            facts=params,
        )

    if operation.type == "book":
        # A same-turn multi-service visit must select one common doctor deterministically.
        # Single-service bookings keep the existing explicit doctor-choice behavior.
        if "doctor_ids" in params and not compound_book:
            return _clarify(index=index, operation=operation, field="doctor", goal="ask_doctor_choice")
        if "service_id" not in params:
            return _clarify(index=index, operation=operation, field="service")
        requires_device = _service_requires_laser_device(operation, context)
        if (
            requires_device
            and "device_key" not in params
            and operation.package_usage != "use_existing"
        ):
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="read",
                reads=[
                    ReadRequest(
                        kind="service_catalog",
                        parameters={"service_id": params["service_id"]},
                    )
                ],
                state_action="start_booking",
                response_goal="answer_price",
                facts={
                    **params,
                    "service_requires_laser_device": True,
                    "booking_device_price_step": True,
                },
            )
        if "date" in params:
            params, branch_refs, branch_reason = resolve_scheduling_branch_parameters(
                params, context=context.semantic_context
            )
            if branch_reason is not None:
                return _clarify(
                    index=index,
                    operation=operation,
                    field="branch",
                    facts={
                        **params,
                        "_verified_candidate_refs": branch_refs,
                        "branch_resolution_reason": branch_reason,
                    },
                )
        params, bare_clock_step = _apply_bare_clock_policy(
            index=index,
            operation=operation,
            params=params,
            context=context,
        )
        if bare_clock_step is not None:
            return bare_clock_step
        if not compound_book:
            commercial_path = (
                "package" if operation.package_usage == "use_existing" else "standalone"
            )
            commercial_key = (
                f"{params['service_id']}|{params.get('device_key') or 'none'}|{commercial_path}"
            )
            commercial_reads = [
                ReadRequest(
                    kind=(
                        "customer_packages"
                        if operation.package_usage == "use_existing"
                        else "service_catalog"
                    ),
                    parameters={
                        **{
                            key: params[key]
                            for key in ("service_id", "device_key")
                            if key in params
                        },
                        **(
                            {"usable_only": True}
                            if operation.package_usage == "use_existing"
                            else {}
                        ),
                    },
                )
            ]
            # If the customer already supplied a date/time, verify availability in
            # the same turn as commercial truth; never ask them to continue before
            # discovering whether the requested slot/date is actually available.
            if "date" in params:
                commercial_reads.append(ReadRequest(kind="availability", parameters=params))
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="read",
                reads=commercial_reads,
                state_action="start_booking",
                response_goal=(
                    "package_information"
                    if operation.package_usage == "use_existing"
                    else "answer_price"
                ),
                facts={
                    **params,
                    "service_requires_laser_device": requires_device,
                    "booking_device_price_step": requires_device,
                    "booking_commercial_basis_step": True,
                    "commercial_basis_key": commercial_key,
                    "exact_time_requested": (
                        operation.entities.time is not None
                        and operation.entities.time.mode == "exact"
                    ),
                    "booking_next_field": (
                        "date" if "date" not in params else "booking"
                    ),
                },
            )
        if "date" not in params:
            return _clarify(
                index=index,
                operation=operation,
                field="date",
                facts=params,
            )
        exact_time = operation.entities.time is not None and operation.entities.time.mode == "exact"
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="availability", parameters=params)],
            write_intent=WriteIntent(
                kind="booking",
                authorized=True,
                parameters={
                    **params,
                    **_explicit_time_authority_parameters(operation, context),
                },
                requires_verification=True,
            ),
            state_action="start_booking",
            response_goal="present_availability",
            facts={
                **params,
                "exact_time_requested": exact_time,
                "service_requires_laser_device": requires_device,
            },
        )

    if operation.type == "appointment_list":
        if operation.appointment_fact_challenge == "time":
            appointment_id = params.get("appointment_id")
            claimed_time = operation.entities.time
            if (
                appointment_id in (None, "")
                or claimed_time is None
                or claimed_time.mode != "exact"
                or claimed_time.start_time is None
            ):
                return _clarify(index=index, operation=operation, field="appointment")
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="read",
                reads=[
                    ReadRequest(
                        kind="appointments",
                        parameters={"appointment_id": appointment_id},
                    )
                ],
                response_goal="answer_customer_history",
                facts={
                    "appointment_fact_challenge": {
                        "field": "time",
                        "claimed_time": claimed_time.start_time,
                    }
                },
            )
        appointment_params = {
            key: value
            for key, value in params.items()
            if key in {"appointment_id", "service_id", "doctor_id", "device_key", "date", "time"}
        }
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="appointments", parameters=appointment_params)],
            response_goal="answer_customer_history",
        )

    if operation.type in {"confirm_appointment", "cancel_appointment"}:
        source_params = _source_appointment_parameters(operation, context, fallback=params)
        if source_params is None:
            return _clarify(index=index, operation=operation, field="appointment")
        kind: WriteKind = (
            "confirm_appointment" if operation.type == "confirm_appointment" else "cancel_appointment"
        )
        goal: ResponseGoal = (
            "appointment_confirmed" if operation.type == "confirm_appointment" else "cancellation_completed"
        )
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="appointments", parameters=source_params)],
            write_intent=WriteIntent(kind=kind, authorized=True, parameters=source_params),
            response_goal=goal,
            facts={"source_appointment": source_params},
        )

    if operation.type == "reschedule":
        if "doctor_ids" in params:
            return _clarify(index=index, operation=operation, field="doctor")
        source_params = _source_appointment_parameters(operation, context, fallback=params)
        if source_params is None:
            return _clarify(index=index, operation=operation, field="appointment")
        replacement_params = {
            key: value
            for key, value in params.items()
            if key not in {"appointment_id", "appointment_ids"}
        }
        turn_local_time_correction = bool(
            operation.source_appointment is not None
            and operation.source_appointment.time is not None
            and operation.entities.time is not None
        )
        if "date" not in replacement_params:
            return PlanStep(
                operation_index=index,
                operation_type=operation.type,
                disposition="clarify",
                reads=[ReadRequest(kind="appointments", parameters=source_params)],
                state_action="start_reschedule",
                response_goal="clarification",
                clarification_field="date",
                facts={
                    **replacement_params,
                    "source_appointment": source_params,
                    **(
                        {TIME_CORRECTION_AUTHORITY_FACT: "turn_local"}
                        if turn_local_time_correction
                        else {}
                    ),
                },
            )
        exact_time = operation.entities.time is not None and operation.entities.time.mode == "exact"
        requires_device = _service_requires_laser_device(operation, context)
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[
                ReadRequest(kind="appointments", parameters=source_params),
                ReadRequest(
                    kind="availability",
                    parameters={**replacement_params, "reschedule": True},
                ),
            ],
            write_intent=WriteIntent(
                kind="reschedule",
                authorized=True,
                parameters={
                    **replacement_params,
                    **_explicit_time_authority_parameters(operation, context),
                },
            ),
            state_action="start_reschedule",
            response_goal="present_availability",
            facts={
                **replacement_params,
                "source_appointment": source_params,
                "exact_time_requested": exact_time,
                "service_requires_laser_device": requires_device,
                **(
                    {TIME_CORRECTION_AUTHORITY_FACT: "turn_local"}
                    if turn_local_time_correction
                    else {}
                ),
            },
        )

    if operation.type == "customer_profile":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[
                ReadRequest(
                    kind="customer_profile",
                    parameters={
                        "requested_patient_details": list(
                            operation.requested_patient_details
                        )
                    },
                )
            ],
            response_goal="answer_customer_profile",
        )

    if operation.type == "customer_history":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="customer_history")],
            response_goal="answer_customer_history",
        )

    if operation.type == "pulse_info":
        details = set(operation.requested_pulse_details)
        if not details:
            details = {"balance"}
        reads: list[ReadRequest] = []
        if "balance" in details:
            reads.append(ReadRequest(kind="pulse_balance", parameters=params))
        if "owned_packs" in details:
            reads.append(ReadRequest(kind="pulse_packs", parameters=params))
        if "offers" in details:
            offer_params = dict(params)
            if "overage_price" in details:
                offer_params.pop("pulse_count", None)
            reads.append(ReadRequest(kind="pulse_pack_offers", parameters=offer_params))
        if "overage_price" in details:
            reads.append(ReadRequest(kind="pulse_billing_settings", parameters=params))
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=reads,
            response_goal="pulse_information",
            facts=params,
        )

    if operation.type == "package_compare":
        if "service_id" not in params:
            return _clarify(index=index, operation=operation, field="service")
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[
                ReadRequest(kind="customer_packages", parameters=params),
                ReadRequest(
                    kind="service_catalog",
                    parameters={"service_id": params["service_id"]},
                ),
            ],
            response_goal="package_comparison",
            facts=params,
        )

    if operation.type == "package_info":
        details = set(operation.requested_package_details) or {"owned"}
        if "offers" in details:
            for field, set_key in (("service", "service_ids"), ("device", "device_keys")):
                entity = getattr(operation.entities, field)
                if entity is None or not (entity.text or "").strip():
                    continue
                if entity.ref is None and not entity.candidate_refs:
                    return _clarify(index=index, operation=operation, field=field)
                if entity.candidate_mode == "set":
                    resolved_set = params.get(set_key)
                    if not isinstance(resolved_set, list) or len(resolved_set) < 2:
                        return _clarify(index=index, operation=operation, field=field)
        reads: list[ReadRequest] = []
        if "owned" in details:
            reads.append(ReadRequest(kind="customer_packages", parameters=params))
        if "offers" in details:
            reads.append(ReadRequest(kind="package_offers", parameters=params))
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=reads,
            response_goal="package_information",
            facts=params,
        )

    if operation.type == "buy_package":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="package_offers", parameters=params)],
            write_intent=WriteIntent(kind="buy_package", authorized=True, parameters=params),
            response_goal="package_purchased",
            facts=params,
        )

    if operation.type == "cancel_package":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="write_ready",
            write_intent=WriteIntent(
                kind="cancel_package",
                authorized=True,
                parameters=params,
                requires_verification=False,
            ),
            response_goal="package_cancelled",
            facts=params,
        )

    if operation.type == "buy_pulse_pack":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="pulse_pack_offers", parameters=params)],
            write_intent=WriteIntent(kind="buy_pulse_pack", authorized=True, parameters=params),
            response_goal="pulse_pack_purchased",
            facts=params,
        )

    if operation.type == "refund_quote":
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="read",
            reads=[ReadRequest(kind="package_refund_quote", parameters=params)],
            response_goal="package_refund_quote",
            facts=params,
        )

    if operation.type == "follow_up":
        if "follow_up_at_local" not in params:
            return _clarify(index=index, operation=operation, field="follow_up_time")
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="write_ready",
            write_intent=WriteIntent(
                kind="follow_up",
                authorized=True,
                parameters=params,
                requires_verification=False,
            ),
            response_goal="follow_up_created",
            facts=params,
        )

    if operation.type == "marketing_update":
        if "marketing_consent" not in params:
            return _clarify(index=index, operation=operation, field="marketing_consent")
        return PlanStep(
            operation_index=index,
            operation_type=operation.type,
            disposition="write_ready",
            write_intent=WriteIntent(
                kind="marketing_update",
                authorized=True,
                parameters=params,
                requires_verification=False,
            ),
            response_goal="marketing_updated",
            facts=params,
        )

    return _clarify(index=index, operation=operation, field="intent")


def _safe_read_companion(step: PlanStep) -> bool:
    """Whether a step may safely coexist with an ordinary customer-request handoff."""
    return (
        step.disposition == "read"
        and step.write_intent is None
        and step.state_action == "none"
    )


def _plan_independent_compound_review(
    turn: TiaTurnUnderstanding, context: PlannerContext
) -> TurnPlan | None:
    # Rebuild a complete explicit restatement from scratch; never reuse a
    # component's previous time, price or device as implicit write authority.
    existing = context.active_task
    if len(turn.operations) < 2:
        return None
    if existing is not None and (
        not isinstance(existing, BookingTaskState) or not existing.independent_service_devices
    ):
        return None
    if existing is not None:
        context = replace(context, active_task=None)
    if not any(op.entities.service_device_selections for op in turn.operations):
        return None
    if not all(
        op.type == "book" and op.execution_intent == "execute"
        and op.continuation_condition == "always"
        and op.package_usage != "use_existing"
        and op.selection is None
        and op.entities.date is not None and op.entities.date.mode == "exact"
        and op.entities.time is not None and op.entities.time.mode == "exact"
        and op.entities.time.start_time_ambiguity == "none"
        and op.clock_source != "bare_spoken_12h"
        for op in turn.operations
    ):
        return None
    anchors = {(op.entities.date.start_date, op.entities.time.start_time)
               for op in turn.operations}
    if len(anchors) != 1 or any(not item for item in next(iter(anchors))):
        return None
    catalog = context.semantic_context.server_metadata.get("booking_service_catalog")
    if not isinstance(catalog, dict):
        return None
    steps = []
    categories = set()
    all_ids = set()
    for index, operation in enumerate(turn.operations):
        if operation.entities.service_device_selections:
            params, ambiguous = _base_parameters(operation, context)
            if any(ambiguous.values()):
                return None
            planned = _plan_independent_booking(index, operation, context, params, compound_book=False)
            if planned.disposition != "read" or planned.response_goal != "answer_price":
                return None
            facts = dict(planned.facts)
            ids = facts.get("requested_service_ids")
            if not isinstance(ids, list) or not facts.get("service_device_keys"):
                return None
            availability = {key: facts[key] for key in
                            ("service_id", "device_key", "doctor_id", "branch_id", "date", "time")
                            if facts.get(key) is not None}
        else:
            planned = _plan_operation(index, operation, context, compound_book=True)
            if planned.disposition != "read" or planned.write_intent is None:
                return None
            facts = dict(planned.facts)
            # Only a singleton legacy companion is supported here. Never drop a
            # canonical service set that was not represented in the operation.
            if operation.entities.service is None or operation.entities.service.ref is None:
                return None
            ids = [str(facts.get("service_id") or "")]
            availability = {key: facts[key] for key in
                            ("service_id", "device_key", "doctor_id", "branch_id", "date", "time")
                            if facts.get(key) is not None}
        category = {service_operational_category(catalog, sid) for sid in ids}
        if len(category) != 1 or None in category or categories.intersection(category):
            return None
        if all_ids.intersection(ids):
            return None
        categories.update(category)
        all_ids.update(ids)
        steps.append(planned.model_copy(update={
            "reads": [ReadRequest(kind="availability", parameters=availability)],
            "write_intent": None, "state_action": "none", "response_goal": "present_availability",
            "facts": {**facts, "requested_service_ids": ids,
                      "independent_device_operation": True,
                      "independent_compound_review": True,
                      "independent_compound_count": len(turn.operations),
                      "compound_visit_group": "independent-compound-review",
                      "compound_visit_grouped": True},
        }))
    if existing is not None and all_ids != set(existing.requested_service_ids):
        # Narrowing/replacement is a different customer action, not a restatement.
        return None
    return TurnPlan(steps=steps)


def _plan_independent_compound_draft(
    turn: TiaTurnUnderstanding, context: PlannerContext
) -> TurnPlan | None:
    """Collect a known compound service set without ever authorizing a component write.

    A draft stores canonical constraints, never model reference tokens or old slots.
    Only exact shared anchors and complete compatible device pairs enter preflight.
    """
    catalog = context.semantic_context.server_metadata.get("booking_service_catalog")
    if not isinstance(catalog, dict):
        return None
    task = context.active_task
    prior = task if isinstance(task, BookingTaskState) and task.independent_service_devices else None
    ops = turn.operations
    components: list[CustomerConstraints] = []
    if any(any(getattr(op.entities, name) is not None for name in (
        "appointment", "package", "package_sessions", "pulse_count",
        "marketing_consent", "follow_up_at_local",
    )) for op in ops):
        return None

    if prior is not None and prior.grouped is not None:
        if len(ops) != 1:
            return None
        op = ops[0]
        if (op.type not in {"book", "continue_active"}
                or op.execution_intent != "execute"
                or op.active_task_relationship != "continue"
                or op.fresh_task or op.selection is not None
                or op.continuation_condition != "always"
                or op.grouped_booking_action != "preserve_group"
                or op.package_usage != "unspecified"
                or op.cleared_active_task_fields or op.active_task_relative_date is not None):
            return None
        components = list(prior.grouped.components)
        params, ambiguous = _base_parameters(op, context)
        if any(ambiguous.values()):
            return None
        ids = [c.service_id for c in components if c.service_id is not None]
        scoped = params.get("service_ids") or ([params["service_id"]] if params.get("service_id") else [])
        if op.entities.service is not None and (
            not scoped or any(context.semantic_context.resolve(ref, expected_kind="service") is None
                             for ref in op.entities.service.candidate_refs)
        ):
            return None
        if set(scoped) - set(ids):
            return None
        required = set(laser_service_ids(catalog, ids))
        pairs = resolve_service_device_selections(
            op.entities.service_device_selections, context.semantic_context
        ) if op.entities.service_device_selections else {}
        if pairs is None:
            return None
        if op.entities.device is not None:
            missing = [c.service_id for c in components if c.service_id in required and not c.device_key]
            target = scoped[0] if len(scoped) == 1 else missing[0] if len(missing) == 1 else None
            if pairs or not target or not params.get("device_key"):
                return None
            pairs = {target: str(params["device_key"])}
        if set(pairs) - required or any(key not in configured_laser_device_keys(catalog, sid)
                                         for sid, key in pairs.items()):
            return None
        # A doctor or branch update must identify the affected category.
        if op.entities.doctor is not None and (not scoped or not params.get("doctor_id")):
            return None
        if op.entities.branch is not None and not params.get("branch_id"):
            return None
        scoped_categories = {service_operational_category(catalog, sid) for sid in scoped}
        all_categories = {
            service_operational_category(catalog, component.service_id)
            for component in components
        }
        if len(scoped_categories) > 1 and op.entities.doctor is not None:
            return None
        if (
            (op.entities.date is not None or op.entities.time is not None)
            and scoped_categories
            and scoped_categories != all_categories
        ):
            # Compound preflight has one shared start anchor for the sequential visit.
            # A correction scoped to only one category must not silently move the others.
            return TurnPlan(steps=[PlanStep(
                operation_index=0,
                operation_type=op.type,
                disposition="clarify",
                state_action="update_active",
                response_goal="clarification",
                clarification_field="selection",
                facts={
                    "independent_device_operation": True,
                    "independent_compound_scope_ambiguous": True,
                },
            )])
        if not (pairs or op.entities.date is not None or op.entities.time is not None
                or op.entities.doctor is not None or op.entities.branch is not None):
            return None
        updated = []
        for c in components:
            changes = {}
            if c.service_id in pairs:
                changes["device_key"] = pairs[c.service_id]
            if op.entities.date is not None:
                changes["date"] = op.entities.date
            if op.entities.time is not None:
                incoming = op.entities.time
                # The runtime's literal HH:MM extraction is stronger than the
                # model's ambiguous 12-hour rendering of the same clock.
                literal = context.explicit_user_time
                if literal and incoming.mode == "exact" and incoming.start_time:
                    try:
                        explicit_clock = datetime.strptime(literal, "%H:%M").time()
                        semantic_clock = datetime.strptime(incoming.start_time, "%H:%M").time()
                    except ValueError:
                        return None
                    if (explicit_clock.minute == semantic_clock.minute
                        and explicit_clock.hour % 12 == semantic_clock.hour % 12):
                        incoming = incoming.model_copy(update={
                            "start_time": literal, "start_time_ambiguity": "none",
                            "spoken_period_hint": "none",
                        })
                changes["time"] = incoming
                changes["time_clock_source"] = op.clock_source
            if service_operational_category(catalog, c.service_id) in scoped_categories:
                if op.entities.doctor is not None:
                    changes["doctor_id"] = params["doctor_id"]
            if op.entities.branch is not None:
                category = service_operational_category(catalog, c.service_id)
                branch_scope = scoped_categories or all_categories
                if category in branch_scope:
                    changes["branch_id"] = params["branch_id"]
                    changes["doctor_id"] = params.get("doctor_id") if scoped_categories else None
            updated.append(c.model_copy(update=changes))
        components = updated
    else:
        if task is not None or len(ops) < 2 or not any(op.entities.service_device_selections for op in ops):
            return None
        seen_categories = set()
        for index, op in enumerate(ops):
            if (op.type != "book" or op.execution_intent != "execute"
                    or op.continuation_condition != "always" or op.selection is not None
                    or op.package_usage != "unspecified"):
                return None
            params, ambiguous = _base_parameters(op, context)
            if any(ambiguous.values()):
                return None
            ids = params.get("service_ids") or ([params["service_id"]] if params.get("service_id") else [])
            if not ids or op.entities.service is None or any(
                context.semantic_context.resolve(ref, expected_kind="service") is None
                for ref in op.entities.service.candidate_refs
            ):
                return None
            categories = {service_operational_category(catalog, sid) for sid in ids}
            if len(categories) != 1 or None in categories or seen_categories.intersection(categories):
                return None
            seen_categories.update(categories)
            required = set(laser_service_ids(catalog, ids))
            if op.entities.service_device_selections:
                planned = _plan_independent_booking(index, op, context, params, compound_book=False)
                if planned.facts.get("independent_device_selection_rejected"):
                    return None
                keys = planned.facts.get("service_device_keys")
                if not isinstance(keys, dict):
                    return None
            elif len(ids) == 1 and not required and op.entities.device is None:
                keys = {}
            else:
                return None
            if op.entities.doctor is not None and not params.get("doctor_id"):
                return None
            if op.entities.branch is not None and not params.get("branch_id"):
                return None
            for sid in ids:
                components.append(CustomerConstraints(
                    service_id=sid, device_key=keys.get(sid),
                    doctor_id=params.get("doctor_id"), branch_id=params.get("branch_id"),
                    date=op.entities.date, time=op.entities.time, time_clock_source=op.clock_source,
                ))

    ids = [c.service_id for c in components if c.service_id is not None]
    if len(ids) != len(components) or len(set(ids)) != len(ids):
        return None
    groups = {}
    for c in components:
        category = service_operational_category(catalog, c.service_id)
        if category is None:
            return None
        groups.setdefault(category, []).append(c)
    if len(groups) < 2:
        return None
    required = set(laser_service_ids(catalog, ids))
    keys = {c.service_id: c.device_key for c in components if c.device_key}
    if set(keys) - required or any(key not in configured_laser_device_keys(catalog, sid)
                                  for sid, key in keys.items()):
        return None

    # A single shared anchor may be stated once. Conflicting anchors are not merged.
    dates = {c.date.start_date for c in components if c.date and c.date.mode == "exact"}
    if len(dates) > 1:
        return None
    date = DateConstraint(mode="exact", start_date=next(iter(dates))) if dates and None not in dates else None
    if any(c.date and c.date.mode != "exact" for c in components):
        date = None
    clocks = [c.time for c in components if c.time is not None]
    clock = None
    if clocks and all(c.mode == "exact" and c.start_time for c in clocks):
        if len({(c.start_time, c.start_time_ambiguity, c.spoken_period_hint) for c in clocks}) > 1:
            return None
        candidate = clocks[0]
        if candidate.start_time_ambiguity == "none":
            clock = candidate
        elif candidate.start_time_ambiguity == "twelve_hour":
            resolved = [
                resolve_bare_clock_constraint(candidate, date_constraint=date,
                    context=context.semantic_context, branch_id=c.branch_id)
                for c in components
            ]
            if all(r.status == "resolved" and r.constraint is not None for r in resolved):
                values = {r.constraint.start_time for r in resolved}
                if len(values) == 1:
                    clock = resolved[0].constraint
    # Keep an unresolved typed clock for a later date or explicit period reply;
    # it cannot reach preflight until all branch interpretations agree.
    stored_clock = clock or (clocks[0] if clocks and all(c == clocks[0] for c in clocks) else None)
    components = [c.model_copy(update={"date": date, "time": stored_clock,
                  "time_clock_source": ("bare_spoken_12h" if stored_clock and
                    stored_clock.start_time_ambiguity == "twelve_hour" else "unspecified")}) for c in components]
    draft = GroupedBookingState(components=components).model_dump(mode="json")
    if stored_clock and stored_clock.start_time_ambiguity == "twelve_hour":
        for component in draft["components"]:
            component["time"]["spoken_period_hint"] = stored_clock.spoken_period_hint
    common_facts = {"independent_device_operation": True,
                    "_independent_compound_draft": draft,
                    "requested_service_ids": ids}
    missing = required - set(keys)
    if missing or date is None or clock is None:
        field = "device" if missing else "date" if date is None else "time"
        return TurnPlan(steps=[PlanStep(
            operation_index=0, operation_type=ops[0].type, disposition="clarify",
            clarification_field=field, response_goal="clarification",
            facts={**common_facts, "missing_device_service_ids": [sid for sid in ids if sid in missing]},
        )])

    steps = []
    for index, group in enumerate(groups.values()):
        group_ids = [c.service_id for c in group]
        selection = {sid: keys[sid] for sid in group_ids if sid in keys}
        try:
            main = select_main_service_id(catalog, group_ids, service_device_keys=selection)
        except MultiServiceBookingError:
            return None
        doctors = {c.doctor_id for c in group if c.doctor_id}
        branches = {c.branch_id for c in group if c.branch_id}
        if len(doctors) > 1 or len(branches) > 1:
            return None
        availability = {"service_id": main, "date": date.model_dump(mode="json"),
                        "time": clock.model_dump(mode="json")}
        if selection.get(main):
            availability["device_key"] = selection[main]
        if doctors:
            availability["doctor_id"] = next(iter(doctors))
        if branches:
            availability["branch_id"] = next(iter(branches))
        steps.append(PlanStep(
            operation_index=index, operation_type="book", disposition="read",
            reads=[ReadRequest(kind="availability", parameters=availability)],
            response_goal="present_availability",
            facts={**common_facts, **availability, "requested_service_ids": group_ids,
                   "service_device_keys": selection,
                   "independent_compound_review": True,
                   "independent_compound_count": len(groups),
                   "compound_visit_group": "independent-compound-review",
                   "compound_visit_grouped": True},
        ))
    # Only preflight sees synthetic per-category indexes; it must collapse to the
    # real operation zero before the orchestrator executes any response step.
    return TurnPlan(steps=steps)


def plan_turn(turn: TiaTurnUnderstanding, context: PlannerContext) -> TurnPlan:
    safety = _safety_handoff(turn)
    if safety is not None:
        return safety

    steps: list[PlanStep] = []
    task = context.active_task
    booking_ops = [
        op for op in turn.operations
        if op.type in {"book", "reschedule", "continue_active", "select_active", "confirm_booking_proposal"}
    ]
    stale_service_ids: list[str] = []
    if isinstance(task, BookingTaskState) and task.independent_service_devices:
        catalog = context.semantic_context.server_metadata.get("booking_service_catalog")
        if isinstance(catalog, dict):
            for service_id in task.requested_service_ids:
                try:
                    service_operational_category(catalog, service_id)
                except MultiServiceBookingError:
                    stale_service_ids.append(service_id)
    explicit_replacement = any(
        op.type in {"book", "reschedule"}
        and (op.fresh_task or op.active_task_relationship == "replace")
        for op in booking_ops
    )
    if stale_service_ids and booking_ops and not explicit_replacement:
        first = next(i for i, op in enumerate(turn.operations) if op in booking_ops)
        return TurnPlan(steps=[PlanStep(
            operation_index=first, operation_type=turn.operations[first].type,
            disposition="clarify", state_action="cancel_active",
            response_goal="clarification", clarification_field="service",
            facts={
                "independent_device_operation": True,
                "independent_booking_catalog_stale": True,
                "stale_service_ids": stale_service_ids,
            },
        )])
    # A fully specified new cross-category request can use the existing read-only
    # compound preflight and one atomic confirmation. No component write is emitted.
    independent_compound = _plan_independent_compound_review(turn, context)
    if independent_compound is not None:
        return independent_compound
    draft = _plan_independent_compound_draft(turn, context)
    if draft is not None:
        return draft
    # Other explicit-pair compound shapes must not execute a subset.
    # Until the explicit-pair path is wired to compound preflight, never execute
    # just one component of a compound request or confirm a pre-correction proposal.
    catalog = context.semantic_context.server_metadata.get("booking_service_catalog")
    compound_active = False
    if (
        isinstance(task, BookingTaskState)
        and task.independent_service_devices
        and isinstance(catalog, dict)
        and not stale_service_ids
    ):
        try:
            compound_active = len({
                service_operational_category(catalog, sid) for sid in task.requested_service_ids
            }) > 1
        except MultiServiceBookingError:
            compound_active = False
    # Incomplete modifications cannot degrade a compound request into one visit.
    # A plain confirmation of a current proposal is the only write path here.
    compound_correction = compound_active and any(
        not (
            op.type in {"book", "reschedule"}
            and (op.fresh_task or op.active_task_relationship == "replace")
        )
        and (
            op.type != "confirm_booking_proposal"
            or op.entities != type(op.entities)()
            or op.selection is not None
            or op.execution_intent != "execute"
        )
        for op in booking_ops
    )
    if compound_correction or (len(booking_ops) > 1 and (
        any(op.entities.service_device_selections for op in booking_ops)
        or (isinstance(task, BookingTaskState) and task.independent_service_devices)
    )):
        first = next(i for i, op in enumerate(turn.operations) if op in booking_ops)
        return TurnPlan(steps=[PlanStep(
            operation_index=first, operation_type=turn.operations[first].type,
            disposition="clarify", state_action="none",
            response_goal="clarification", clarification_field="selection",
            facts={"independent_device_operation": True,
                   "independent_device_selection_rejected": True},
        )])
    executable_book_indexes = {
        index
        for index, operation in enumerate(turn.operations)
        if operation.type == "book" and operation.execution_intent == "execute"
    }
    compound_booking = len(executable_book_indexes) >= 2
    for index, operation in enumerate(turn.operations):
        steps.append(
            _plan_operation(
                index,
                operation,
                context,
                compound_book=compound_booking and index in executable_book_indexes,
            )
        )

    handoff_steps = [step for step in steps if step.disposition == "handoff"]
    if not handoff_steps:
        return TurnPlan(steps=steps)

    handoff = handoff_steps[0]
    companions = [step for step in steps if step.disposition != "handoff"]
    if companions and not all(_safe_read_companion(step) for step in companions):
        companions = []

    return TurnPlan(
        steps=[*companions, handoff],
        handoff_category=str(handoff.facts.get("category") or "customer_request"),
        handoff_priority=str(handoff.facts.get("priority") or "normal"),
    )


def _verified_reschedule_time_correction_collapses_to_source(
    step: PlanStep,
    parameters: dict[str, object],
) -> bool:
    if step.facts.get(TIME_CORRECTION_AUTHORITY_FACT) != "turn_local":
        return False
    source_raw = parameters.get("_source_appointment_start_at")
    if source_raw in (None, ""):
        return False
    try:
        source_start = datetime.fromisoformat(str(source_raw).replace("Z", "+00:00"))
    except ValueError:
        return False

    target_raw = parameters.get("start_at")
    if target_raw not in (None, ""):
        try:
            target_start = datetime.fromisoformat(str(target_raw).replace("Z", "+00:00"))
        except ValueError:
            return False
        if source_start.tzinfo is None or target_start.tzinfo is None:
            same_start = source_start == target_start
        else:
            same_start = source_start.astimezone(UTC) == target_start.astimezone(UTC)
        if not same_start:
            return False
        identity_values = parameters
    else:
        source_local_raw = parameters.get("_source_appointment_start_local")
        raw_time = step.facts.get("time")
        if source_local_raw in (None, "") or not isinstance(raw_time, dict):
            return False
        target_clock = str(raw_time.get("start_time") or "")[:5]
        if raw_time.get("mode") != "exact" or not target_clock:
            return False
        try:
            source_local = datetime.fromisoformat(
                str(source_local_raw).replace("Z", "+00:00")
            )
        except ValueError:
            return False
        if target_clock != source_local.strftime("%H:%M"):
            return False
        identity_values = step.facts

    for target_key, source_key in (
        ("branch_id", "_source_appointment_branch_id"),
        ("service_id", "_source_appointment_service_id"),
        ("doctor_id", "_source_appointment_doctor_id"),
        ("device_key", "_source_appointment_device_key"),
    ):
        source_value = parameters.get(source_key)
        target_value = identity_values.get(target_key, source_value)
        if (target_value or None) != (source_value or None):
            return False
    return True


def advance_step_after_verification(
    step: PlanStep,
    verification: VerificationFacts,
) -> PlanStep:
    """Promote an authorized semantic write only after deterministic verification."""
    if step.write_intent is None:
        if step.state_action != "start_reschedule":
            return step
        appointment_count = verification.appointment_match_count
        if appointment_count == 1:
            verified_facts = {**step.facts, **verification.verified_parameters}
            if _verified_reschedule_time_correction_collapses_to_source(
                step,
                verified_facts,
            ):
                return step.model_copy(
                    update={
                        "disposition": "clarify",
                        "response_goal": "clarification",
                        "clarification_field": "time",
                        "write_intent": None,
                        "facts": {
                            **verified_facts,
                            TIME_CORRECTION_AUTHORITY_FACT: "conflict",
                        },
                    }
                )
            return step.model_copy(update={"facts": verified_facts})
        if appointment_count == 0:
            return step.model_copy(
                update={"disposition": "blocked", "response_goal": "clarification"}
            )
        if appointment_count is not None and appointment_count > 1:
            return step.model_copy(
                update={
                    "disposition": "clarify",
                    "clarification_field": "appointment",
                    "response_goal": "ask_appointment_choice",
                }
            )
        return step
    intent = step.write_intent
    kind = intent.kind
    exact_booking_proposal_candidate = (
        kind == "booking"
        and not intent.authorized
        and step.facts.get("booking_proposal_required") is True
        and bool(step.facts.get("exact_time_requested"))
    )
    if not intent.authorized and not exact_booking_proposal_candidate:
        return step
    if verification.requires_human:
        return step.model_copy(
            update={
                "disposition": "handoff",
                "response_goal": "handoff",
                "write_intent": None if exact_booking_proposal_candidate else intent,
                "facts": {**step.facts, **verification.verified_parameters},
            }
        )

    verified_parameters = {
        **intent.parameters,
        **verification.verified_parameters,
    }

    if kind == "booking":
        if not bool(step.facts.get("exact_time_requested")):
            return step
        count = verification.exact_slot_match_count
        if count == 1:
            if (
                bool(step.facts.get("service_requires_laser_device"))
                and not verified_parameters.get("device_key")
            ):
                return step.model_copy(
                    update={
                        "disposition": "clarify",
                        "clarification_field": "device",
                        "response_goal": "clarification",
                        "write_intent": None if exact_booking_proposal_candidate else intent,
                    }
                )
            if exact_booking_proposal_candidate:
                return step.model_copy(
                    update={
                        "disposition": "respond",
                        "response_goal": "booking_proposal",
                        "write_intent": intent.model_copy(
                            update={"parameters": verified_parameters}
                        ),
                        "facts": {
                            **step.facts,
                            "_verified_booking_proposal_candidate": True,
                        },
                    }
                )
            return step.model_copy(
                update={
                    "disposition": "write_ready",
                    "write_intent": intent.model_copy(
                        update={"parameters": verified_parameters}
                    ),
                }
            )
        if count == 0:
            return step.model_copy(
                update={
                    "disposition": "blocked",
                    "response_goal": "requested_time_unavailable",
                    "write_intent": None if exact_booking_proposal_candidate else intent,
                }
            )
        if count is not None and count > 1:
            field = _slot_ambiguity_field(step)
            return step.model_copy(
                update={
                    "disposition": "clarify",
                    "clarification_field": field,
                    "response_goal": "clarification",
                    "write_intent": None if exact_booking_proposal_candidate else intent,
                }
            )
        return step

    if kind in {"confirm_appointment", "cancel_appointment"}:
        count = verification.appointment_match_count
        if count == 1:
            return step.model_copy(
                update={
                    "disposition": "write_ready",
                    "write_intent": step.write_intent.model_copy(
                        update={"parameters": verified_parameters}
                    ),
                }
            )
        if count == 0:
            return step.model_copy(
                update={"disposition": "blocked", "response_goal": "clarification"}
            )
        if count is not None and count > 1:
            return step.model_copy(
                update={
                    "disposition": "clarify",
                    "clarification_field": "appointment",
                    "response_goal": "ask_appointment_choice",
                }
            )
        return step

    if kind == "reschedule":
        appointment_count = verification.appointment_match_count
        if appointment_count is not None and appointment_count != 1:
            if appointment_count > 1:
                return step.model_copy(
                    update={
                        "disposition": "clarify",
                        "clarification_field": "appointment",
                        "response_goal": "ask_appointment_choice",
                    }
                )
            return step.model_copy(
                update={"disposition": "blocked", "response_goal": "clarification"}
            )
        if not bool(step.facts.get("exact_time_requested")):
            return step
        slot_count = verification.exact_slot_match_count
        if slot_count == 1 and appointment_count == 1:
            if _verified_reschedule_time_correction_collapses_to_source(
                step,
                verified_parameters,
            ):
                return step.model_copy(
                    update={
                        "disposition": "clarify",
                        "response_goal": "clarification",
                        "clarification_field": "time",
                        "write_intent": None,
                        "facts": {
                            **step.facts,
                            **verification.verified_parameters,
                            TIME_CORRECTION_AUTHORITY_FACT: "conflict",
                        },
                    }
                )
            if (
                bool(step.facts.get("service_requires_laser_device"))
                and not verified_parameters.get("device_key")
            ):
                return step.model_copy(
                    update={
                        "disposition": "clarify",
                        "clarification_field": "device",
                        "response_goal": "clarification",
                    }
                )
            verified_parameters = {
                **verified_parameters,
                "_reschedule_required_fields_resolved": True,
            }
            return step.model_copy(
                update={
                    "disposition": "write_ready",
                    "write_intent": step.write_intent.model_copy(
                        update={"parameters": verified_parameters}
                    ),
                }
            )
        if slot_count == 0:
            return step.model_copy(
                update={"disposition": "blocked", "response_goal": "requested_time_unavailable"}
            )
        if slot_count is not None and slot_count > 1:
            field = _slot_ambiguity_field(step)
            return step.model_copy(
                update={
                    "disposition": "clarify",
                    "clarification_field": field,
                    "response_goal": "ask_doctor_choice" if field == "doctor" else "clarification",
                }
            )
        return step

    if kind == "buy_pulse_pack":
        count = verification.pulse_offer_match_count
        if count == 1:
            return step.model_copy(
                update={
                    "disposition": "write_ready",
                    "write_intent": step.write_intent.model_copy(
                        update={"parameters": verified_parameters}
                    ),
                }
            )
        if count == 0:
            return step.model_copy(
                update={"disposition": "blocked", "response_goal": "pulse_information"}
            )
        if count is not None and count > 1:
            return step.model_copy(
                update={
                    "disposition": "clarify",
                    "clarification_field": "intent",
                    "response_goal": "clarification",
                }
            )
        return step

    if kind == "buy_package":
        count = verification.package_offer_match_count
        if count == 1:
            return step.model_copy(
                update={
                    "disposition": "write_ready",
                    "write_intent": step.write_intent.model_copy(
                        update={"parameters": verified_parameters}
                    ),
                }
            )
        if count == 0:
            return step.model_copy(
                update={"disposition": "blocked", "response_goal": "package_information"}
            )
        if count is not None and count > 1:
            return step.model_copy(
                update={
                    "disposition": "clarify",
                    "clarification_field": "package",
                    "response_goal": "ask_package_choice",
                }
            )
        return step

    return step.model_copy(
        update={
            "disposition": "write_ready",
            "write_intent": step.write_intent.model_copy(update={"parameters": verified_parameters}),
        }
    )