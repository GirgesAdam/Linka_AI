from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Literal

from app.agents.v2.semantic_context import SemanticContext
from app.agents.v2.time_resolution import BareClockResolution, resolve_bare_clock_constraint
from app.agents.v2.turn_contract import DateConstraint, TimeConstraint, TurnOperation
from app.services.agent_v2.branch_task_resolution import resolve_scheduling_branch_parameters
from app.services.agent_v2.planner import PlanStep, ReadRequest, WriteIntent
from app.services.agent_v2.state import ActiveTaskState, BookingTaskState, RescheduleTaskState
from app.services.agent_v2.state_rules import (
    TIME_CORRECTION_AUTHORITY_FACT,
    apply_booking_branch_change,
    apply_booking_time_change,
    apply_reschedule_branch_change,
    apply_reschedule_time_change,
    booking_commercial_basis_key,
)


def _canonical_ref(
    operation: TurnOperation,
    *,
    field: str,
    kind: str,
    context: SemanticContext,
) -> str | None:
    entity = getattr(operation.entities, field)
    if entity is None or entity.ref is None:
        return None
    return context.resolve(entity.ref, expected_kind=kind)


def resolved_operation_parameters(
    operation: TurnOperation,
    *,
    context: SemanticContext,
) -> dict[str, object]:
    """Resolve only structured ephemeral refs; never inspect customer text."""
    params: dict[str, object] = {}
    for field, kind, key in (
        ("service", "service", "service_id"),
        ("doctor", "doctor", "doctor_id"),
        ("branch", "branch", "branch_id"),
        ("device", "device", "device_key"),
        ("appointment", "appointment", "appointment_id"),
        ("package", "package", "package_id"),
    ):
        value = _canonical_ref(operation, field=field, kind=kind, context=context)
        if value is not None:
            params[key] = value
    if operation.entities.date is not None:
        params["date"] = operation.entities.date.model_dump(mode="json")
    if operation.entities.time is not None:
        params["time"] = operation.entities.time.model_dump(mode="json")
    if operation.entities.package_sessions is not None:
        params["package_sessions"] = operation.entities.package_sessions
    if operation.package_usage != "unspecified":
        params["package_usage"] = operation.package_usage
    return params


def _drop_implicit_identity_refs(
    params: dict[str, object],
    *,
    operation: TurnOperation,
) -> dict[str, object]:
    """Keep context-only refs from overwriting a verified active-task identity."""
    cleaned = dict(params)
    for field, key in (
        ("service", "service_id"),
        ("doctor", "doctor_id"),
        ("branch", "branch_id"),
        ("device", "device_key"),
    ):
        entity = getattr(operation.entities, field)
        if entity is not None and entity.ref is not None and not entity.text:
            cleaned.pop(key, None)
    return cleaned


def _canonical_ref_for_identity(
    context: SemanticContext,
    *,
    kind: str,
    canonical_id: str,
) -> str | None:
    return next(
        (
            ref
            for ref, target in context.reference_map.items()
            if target.kind == kind and target.canonical_id == canonical_id
        ),
        None,
    )


def _identity_compatible_with_service(
    context: SemanticContext,
    *,
    service_id: str,
    identity_kind: str,
    identity_id: str,
) -> bool | None:
    """Return False only when current server metadata proves incompatibility."""
    service_ref = _canonical_ref_for_identity(
        context,
        kind="service",
        canonical_id=service_id,
    )
    identity_ref = _canonical_ref_for_identity(
        context,
        kind=identity_kind,
        canonical_id=identity_id,
    )
    if service_ref is None or identity_ref is None:
        return None

    service_target = context.reference_map.get(service_ref)
    if (
        identity_kind == "device"
        and service_target is not None
        and service_target.metadata.get("requires_laser_device") is False
    ):
        return False

    raw_focus = context.server_metadata.get("focus_details")
    focus = raw_focus if isinstance(raw_focus, dict) else {}
    relationship_key = "doctor_refs" if identity_kind == "doctor" else "device_refs"

    service_detail = focus.get(service_ref)
    if isinstance(service_detail, dict) and relationship_key in service_detail:
        refs = service_detail.get(relationship_key)
        if isinstance(refs, list):
            return identity_ref in refs

    identity_detail = focus.get(identity_ref)
    if isinstance(identity_detail, dict) and "service_refs" in identity_detail:
        refs = identity_detail.get("service_refs")
        if isinstance(refs, list):
            return service_ref in refs
    return None


def _apply_explicit_active_task_clears(
    params: dict[str, object],
    *,
    operation: TurnOperation,
) -> dict[str, object]:
    if "doctor" not in set(operation.cleared_active_task_fields):
        return params
    cleared = dict(params)
    cleared["doctor_id"] = None
    return cleared


def _verified_alternative_doctor_candidates(
    operation: TurnOperation,
    *,
    service_id: str | None,
    current_doctor_id: str | None,
    context: SemanticContext,
) -> list[tuple[str, str]] | None:
    """Return server-compatible alternatives only when candidates explicitly exclude current doctor."""
    entity = operation.entities.doctor
    if (
        entity is None
        or entity.ref is not None
        or entity.candidate_mode != "ambiguous"
        or not entity.candidate_refs
        or current_doctor_id is None
        or service_id is None
    ):
        return None

    grounded: list[tuple[str, str]] = []
    for ref in dict.fromkeys(entity.candidate_refs):
        target = context.reference_map.get(ref)
        if target is None or target.kind != "doctor":
            continue
        grounded.append((ref, target.canonical_id))
    if not grounded:
        return None
    if any(canonical_id == current_doctor_id for _, canonical_id in grounded):
        return None

    compatible: list[tuple[str, str]] = []
    for ref, canonical_id in grounded:
        if (
            _identity_compatible_with_service(
                context,
                service_id=service_id,
                identity_kind="doctor",
                identity_id=canonical_id,
            )
            is True
        ):
            compatible.append((ref, canonical_id))
    return compatible


def _explicit_unresolved_doctor(operation: TurnOperation) -> bool:
    entity = operation.entities.doctor
    return bool(
        entity is not None
        and entity.ref is None
        and not entity.candidate_refs
        and entity.text not in (None, "")
        and "doctor" not in set(operation.cleared_active_task_fields)
    )


def _doctor_choice_step(
    step: PlanStep,
    *,
    params: dict[str, object],
    verified_refs: list[str],
) -> PlanStep:
    return step.model_copy(
        update={
            "disposition": "clarify",
            "state_action": "update_active",
            "response_goal": "ask_doctor_choice",
            "clarification_field": "doctor",
            "facts": {
                **params,
                "doctor_id": None,
                "_verified_candidate_refs": verified_refs,
            },
        }
    )


def _invalidate_incompatible_booking_identities(
    params: dict[str, object],
    *,
    active_task: BookingTaskState,
    context: SemanticContext,
) -> dict[str, object]:
    """Clear only server-proven invalid doctor/device dependencies after service replacement."""
    new_service = params.get("service_id")
    if not isinstance(new_service, str) or new_service == active_task.constraints.service_id:
        return params

    cleaned = dict(params)
    for key, kind, existing in (
        ("doctor_id", "doctor", active_task.constraints.doctor_id),
        ("device_key", "device", active_task.constraints.device_key),
    ):
        candidate = cleaned.get(key) if key in cleaned else existing
        if not isinstance(candidate, str):
            continue
        compatible = _identity_compatible_with_service(
            context,
            service_id=new_service,
            identity_kind=kind,
            identity_id=candidate,
        )
        if compatible is False:
            cleaned[key] = None
    return cleaned


def _past_temporal_resume_updates(
    active_task: BookingTaskState,
    *,
    now: datetime | None,
) -> dict[str, object]:
    """Drop only temporal constraints that can no longer describe a future booking."""
    if now is None:
        return {}

    date_constraint = active_task.constraints.date
    time_constraint = active_task.constraints.time
    updates: dict[str, object] = {}
    today = now.date()

    if date_constraint is not None:
        start_date = (
            datetime.fromisoformat(date_constraint.start_date).date()
            if date_constraint.start_date
            else None
        )
        end_date = (
            datetime.fromisoformat(date_constraint.end_date).date()
            if date_constraint.end_date
            else None
        )
        fully_past = (
            date_constraint.mode == "exact"
            and start_date is not None
            and start_date < today
        ) or (
            date_constraint.mode == "range"
            and end_date is not None
            and end_date < today
        )
        if fully_past:
            return {
                "date": None,
                "time": None,
                "_backend_time_state_action": "clear_past",
            }

        if (
            date_constraint.mode == "exact"
            and start_date == today
            and time_constraint is not None
        ):
            now_time = now.timetz().replace(tzinfo=None)
            start = (
                time.fromisoformat(time_constraint.start_time)
                if time_constraint.start_time
                else None
            )
            end = (
                time.fromisoformat(time_constraint.end_time)
                if time_constraint.end_time
                else None
            )
            time_fully_past = (
                time_constraint.mode in {"exact", "before"}
                and start is not None
                and start <= now_time
            ) or (
                time_constraint.mode == "range"
                and end is not None
                and end <= now_time
            ) or (
                time_constraint.mode == "nearest"
                and start is not None
                and start <= now_time
            )
            if time_fully_past:
                updates["time"] = None
                updates["_backend_time_state_action"] = "clear_past"
    return updates


def _booking_followup_parameters(
    operation: TurnOperation,
    *,
    active_task: BookingTaskState,
    context: SemanticContext,
    now: datetime | None = None,
) -> dict[str, object]:
    params = _drop_implicit_identity_refs(
        resolved_operation_parameters(operation, context=context),
        operation=operation,
    )
    params = {
        **_past_temporal_resume_updates(active_task, now=now),
        **params,
    }
    params = _apply_explicit_active_task_clears(params, operation=operation)
    return _invalidate_incompatible_booking_identities(
        params,
        active_task=active_task,
        context=context,
    )


def _active_reschedule_date_anchor(state: RescheduleTaskState) -> date | None:
    replacement_date = state.replacement.date
    if (
        replacement_date is not None
        and replacement_date.mode == "exact"
        and replacement_date.start_date is not None
    ):
        try:
            return date.fromisoformat(replacement_date.start_date)
        except ValueError:
            return None

    start_local = state.target.start_local
    if not start_local:
        return None
    try:
        return datetime.fromisoformat(start_local.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _resolve_active_reschedule_relative_date(
    operation: TurnOperation,
    *,
    state: RescheduleTaskState,
) -> DateConstraint | None:
    relative_date = operation.active_task_relative_date
    if relative_date is None:
        return None
    anchor = _active_reschedule_date_anchor(state)
    if anchor is None:
        return None
    target_weekday = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ).index(relative_date.weekday)
    delta = (target_weekday - anchor.weekday()) % 7
    if delta == 0:
        delta = 7
    resolved = anchor + timedelta(days=delta)
    return DateConstraint(mode="exact", start_date=resolved.isoformat())


ActiveTaskLifecycle = Literal["preserve", "continue", "replace"]


def classify_active_task_lifecycle(
    operation: TurnOperation,
    *,
    active_task: ActiveTaskState | None,
) -> ActiveTaskLifecycle:
    """Classify task-local lifecycle from typed semantics, never customer text."""
    if active_task is None or operation.execution_intent != "execute":
        return "preserve"

    requested_task_type = (
        "booking"
        if operation.type == "book"
        else "reschedule"
        if operation.type == "reschedule"
        else None
    )
    if requested_task_type is None:
        return "preserve"

    # A booking cannot continue a reschedule and vice versa. This deterministic
    # boundary prevents a stale task from blocking a clearly different primary goal.
    if requested_task_type != active_task.task_type:
        return "replace"

    if operation.fresh_task or operation.active_task_relationship == "replace":
        return "replace"
    return "continue"


def adapt_matching_active_task_step(
    step: PlanStep,
    *,
    operation: TurnOperation,
    active_task: ActiveTaskState | None,
    context: SemanticContext,
    now: datetime | None = None,
) -> PlanStep:
    """Merge continuations or mark an explicit fresh task for safe replacement."""
    if step.facts.get("independent_device_operation") is True:
        return step
    if (
        isinstance(active_task, BookingTaskState)
        and step.facts.get("verified_booking_slot_selection") is True
    ):
        # A concrete server-owned slot selection is already a deterministic workflow event.
        # Do not reinterpret it through generic active-task progression before fresh verification.
        return step

    if (
        isinstance(active_task, BookingTaskState)
        and active_task.proposal is not None
        and active_task.status == "awaiting_confirmation"
        and operation.type == "book"
        and step.state_action == "none"
        and step.response_goal == "booking_proposal"
        and step.facts.get("compound_category_proposal") is True
    ):
        # A backend-built compound category proposal is already a completed workflow event.
        # Do not reinterpret its synthetic responder step as a fresh customer correction.
        return step

    grouped_step = step.facts.get("compound_visit_group") not in (None, "") or step.facts.get(
        "compound_write_group"
    ) not in (None, "")
    if (
        isinstance(active_task, BookingTaskState)
        and active_task.grouped is not None
        and operation.type in {"continue_active", "book"}
        and grouped_step
    ):
        return step.model_copy(update={"state_action": "none"})

    lifecycle = classify_active_task_lifecycle(operation, active_task=active_task)
    if lifecycle == "replace":
        params = resolved_operation_parameters(operation, context=context)
        return step.model_copy(
            update={
                "state_action": "replace_active",
                "facts": {**step.facts, **params, "fresh_task_started": True},
            }
        )
    if isinstance(active_task, BookingTaskState):
        if active_task.grouped is not None and operation.type in {"continue_active", "book"}:
            return step.model_copy(update={"state_action": "none"})
        semantic_time = operation.entities.time
        current_time = active_task.constraints.time
        same_time_correction_conflict = (
            operation.type in {"continue_active", "book"}
            and "time" in set(operation.active_task_corrected_fields)
            and semantic_time is not None
            and current_time is not None
            and (
                semantic_time.mode,
                semantic_time.start_time,
                semantic_time.end_time,
                semantic_time.start_time_ambiguity,
                semantic_time.end_time_ambiguity,
            )
            == (
                current_time.mode,
                current_time.start_time,
                current_time.end_time,
                current_time.start_time_ambiguity,
                current_time.end_time_ambiguity,
            )
        )
        if same_time_correction_conflict:
            params = _booking_followup_parameters(
                operation,
                active_task=active_task,
                context=context,
                now=now,
            )
            params[TIME_CORRECTION_AUTHORITY_FACT] = "conflict"
            return PlanStep(
                operation_index=step.operation_index,
                operation_type=operation.type,
                disposition="clarify",
                state_action="update_active",
                response_goal="clarification",
                clarification_field="time",
                facts=params,
            )
        if operation.type in {"continue_active", "book"}:
            alternatives = _verified_alternative_doctor_candidates(
                operation,
                service_id=active_task.constraints.service_id,
                current_doctor_id=active_task.constraints.doctor_id,
                context=context,
            )
            if alternatives is not None:
                params = _booking_followup_parameters(
                    operation,
                    active_task=active_task,
                    context=context,
                    now=now,
                )
                if len(alternatives) == 1:
                    params["doctor_id"] = alternatives[0][1]
                    return PlanStep(
                        operation_index=step.operation_index,
                        operation_type=operation.type,
                        disposition="state_update",
                        state_action="update_active",
                        response_goal="clarification",
                        facts=params,
                    )
                return _doctor_choice_step(
                    step,
                    params=params,
                    verified_refs=[ref for ref, _ in alternatives],
                )
            doctor_entity = operation.entities.doctor
            if (
                doctor_entity is not None
                and doctor_entity.ref is None
                and doctor_entity.candidate_refs
            ):
                return step.model_copy(
                    update={
                        "disposition": "clarify",
                        "state_action": "none",
                        "response_goal": "ask_doctor_choice",
                        "clarification_field": "doctor",
                    }
                )
            if _explicit_unresolved_doctor(operation):
                return step.model_copy(
                    update={
                        "disposition": "clarify",
                        "state_action": "none",
                        "response_goal": "clarification",
                        "clarification_field": "doctor",
                    }
                )
        if operation.type == "continue_active":
            params = _booking_followup_parameters(
                operation,
                active_task=active_task,
                context=context,
                now=now,
            )
            if step.facts.get("verified_availability_window_narrowing") is True:
                for key in (
                    "doctor_id",
                    "device_key",
                    "verified_availability_window_narrowing",
                    "verified_availability_reference",
                    "availability_reference_option_ref",
                ):
                    if key in step.facts:
                        params[key] = step.facts[key]
            return step.model_copy(update={"facts": params})
        if operation.type == "book":
            # A persisted booking task is the single authoritative in-progress booking.
            # The interpreter's continues_previous flag describes semantic read continuity
            # and is not reliable evidence that an active booking correction is a new task.
            # A genuinely separate booking starts only after the old task is completed or
            # explicitly cancelled, so any book operation while this state exists is a patch.
            params = _booking_followup_parameters(
                operation,
                active_task=active_task,
                context=context,
                now=now,
            )
            if step.facts.get("verified_availability_reference") is True:
                for key in (
                    "service_id",
                    "doctor_id",
                    "branch_id",
                    "device_key",
                    "date",
                    "time",
                    "selected_option_ref",
                    "verified_availability_reference",
                ):
                    if key in step.facts:
                        params[key] = step.facts[key]
            return PlanStep(
                operation_index=step.operation_index,
                operation_type=operation.type,
                disposition="state_update",
                state_action="update_active",
                response_goal="clarification",
                facts=params,
            )

    if not isinstance(active_task, RescheduleTaskState) or operation.type != "reschedule":
        return step
    if step.clarification_field == "appointment":
        return step

    appointment = operation.entities.appointment
    if appointment is not None and appointment.candidate_refs:
        return step

    if operation.selection is not None and operation.selection.kind == "relative":
        return PlanStep(
            operation_index=step.operation_index,
            operation_type=operation.type,
            disposition="clarify",
            state_action="none",
            response_goal="clarification",
            clarification_field="date",
            facts={"reason": "relative_selection_is_not_calendar_authority"},
        )

    alternatives = _verified_alternative_doctor_candidates(
        operation,
        service_id=active_task.replacement.service_id,
        current_doctor_id=active_task.replacement.doctor_id,
        context=context,
    )
    if alternatives is not None:
        params = _apply_explicit_active_task_clears(
            resolved_operation_parameters(operation, context=context),
            operation=operation,
        )
        params.pop("appointment_id", None)
        if len(alternatives) == 1:
            params["doctor_id"] = alternatives[0][1]
        else:
            return _doctor_choice_step(
                step,
                params=params,
                verified_refs=[ref for ref, _ in alternatives],
            )
    elif operation.entities.doctor is not None and operation.entities.doctor.ref is None:
        if operation.entities.doctor.candidate_refs or _explicit_unresolved_doctor(operation):
            return step.model_copy(
                update={
                    "disposition": "clarify",
                    "state_action": "none",
                    "response_goal": (
                        "ask_doctor_choice"
                        if operation.entities.doctor.candidate_refs
                        else "clarification"
                    ),
                    "clarification_field": "doctor",
                }
            )
        params = _apply_explicit_active_task_clears(
            resolved_operation_parameters(operation, context=context),
            operation=operation,
        )
    else:
        params = _apply_explicit_active_task_clears(
            resolved_operation_parameters(operation, context=context),
            operation=operation,
        )
    explicit_target = params.pop("appointment_id", None)
    if explicit_target is not None and str(explicit_target) != active_task.target.appointment_id:
        return step

    if operation.active_task_relative_date is not None:
        resolved_relative_date = _resolve_active_reschedule_relative_date(
            operation,
            state=active_task,
        )
        if resolved_relative_date is None:
            return PlanStep(
                operation_index=step.operation_index,
                operation_type=operation.type,
                disposition="clarify",
                state_action="none",
                response_goal="clarification",
                clarification_field="date",
                facts={"reason": "missing_authoritative_reschedule_date_anchor"},
            )
        params["date"] = resolved_relative_date.model_dump(mode="json")

    # ``next_available`` is a search scope, not a concrete reschedule date.  If the
    # durable task still has no replacement date while an exact time is already
    # known, do not let a same-turn model default silently fill the missing date and
    # become write authority.  A legitimate next-available request without a
    # concrete time is still persisted and searched; after that earlier turn it is
    # valid inherited state, and a later exact time may continue normally.
    candidate_date = params.get("date")
    candidate_time = params.get("time")
    inherited_time = active_task.replacement.time
    effective_time_mode = (
        str(candidate_time.get("mode"))
        if isinstance(candidate_time, dict)
        else inherited_time.mode
        if inherited_time is not None
        else None
    )
    if (
        active_task.replacement.date is None
        and isinstance(candidate_date, dict)
        and candidate_date.get("mode") == "next_available"
        and effective_time_mode == "exact"
        and "date" not in set(operation.active_task_explicit_fields)
    ):
        params["date"] = None

    semantic_time = operation.entities.time
    if (
        "time" in set(operation.active_task_corrected_fields)
        and semantic_time is not None
        and semantic_time.mode == "exact"
        and semantic_time.start_time
        and active_task.target.start_local
    ):
        try:
            source_start = datetime.fromisoformat(
                active_task.target.start_local.replace("Z", "+00:00")
            )
        except ValueError:
            source_start = None
        effective_date = params.get("date")
        if effective_date is None and active_task.replacement.date is not None:
            effective_date = active_task.replacement.date.model_dump(mode="json")
        same_source_date = (
            effective_date is None
            or (
                isinstance(effective_date, dict)
                and effective_date.get("mode") == "exact"
                and effective_date.get("start_date") == source_start.date().isoformat()
            )
        ) if source_start is not None else False
        effective_branch = params.get("branch_id", active_task.replacement.branch_id)
        same_source_identity = (
            params.get("service_id", active_task.replacement.service_id)
            == active_task.target.service_id
            and params.get("doctor_id", active_task.replacement.doctor_id)
            == active_task.target.doctor_id
            and params.get("device_key", active_task.replacement.device_key)
            == active_task.target.device_key
            and effective_branch in (None, "")
        )
        if (
            source_start is not None
            and semantic_time.start_time == source_start.strftime("%H:%M")
            and same_source_date
            and same_source_identity
        ):
            params[TIME_CORRECTION_AUTHORITY_FACT] = "conflict"
            return PlanStep(
                operation_index=step.operation_index,
                operation_type=operation.type,
                disposition="clarify",
                state_action="update_active",
                response_goal="clarification",
                clarification_field="time",
                facts=params,
            )

    return PlanStep(
        operation_index=step.operation_index,
        operation_type=operation.type,
        disposition="state_update",
        state_action="update_active",
        response_goal="clarification",
        facts=params,
    )


def persist_initial_task_intent(
    step: PlanStep,
    *,
    operation: TurnOperation,
    context: SemanticContext,
) -> PlanStep:
    """Keep an explicit booking intent alive even when the first turn needs clarification."""
    if step.facts.get("independent_device_operation") is True:
        return step
    if step.disposition != "clarify" or step.state_action != "none":
        return step
    if operation.type != "book":
        return step
    params = resolved_operation_parameters(operation, context=context)
    facts = {**params, **step.facts}
    if operation.fresh_task:
        facts["fresh_task_started"] = True
    return step.model_copy(
        update={
            "state_action": "start_booking",
            "facts": facts,
        }
    )


def _constraint_parameters(state: BookingTaskState | RescheduleTaskState) -> dict[str, object]:
    constraints = state.constraints if state.task_type == "booking" else state.replacement
    dumped = constraints.model_dump(mode="json")
    dumped.pop("pulse_usage", None)
    dumped.pop("time_clock_source", None)
    params = {
        key: value
        for key, value in dumped.items()
        if value not in (None, "", {}, [])
    }
    if (
        isinstance(state, BookingTaskState)
        and state.constraints.package_usage == "use_existing"
        and state.derived.selected_package_id is not None
        and state.derived.package_validated
    ):
        params["package_id"] = state.derived.selected_package_id
    return params


def _clock_resolution_facts(
    resolution: BareClockResolution,
    *,
    clock_source: str,
) -> dict[str, object]:
    return {
        "clock_source": clock_source,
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


def _sync_grouped_clock(
    state: BookingTaskState,
    *,
    time_constraint: TimeConstraint,
    clock_source: str,
) -> BookingTaskState:
    if state.grouped is None:
        return state
    components = [
        component.model_copy(
            update={
                "time": time_constraint,
                "time_clock_source": clock_source,
            }
        )
        for component in state.grouped.components
    ]
    return state.model_copy(
        update={"grouped": state.grouped.model_copy(update={"components": components})}
    )


def resolve_pending_bare_clock_period(
    state: ActiveTaskState | None,
    spoken_period_hint: Literal["am", "pm"] | None,
    *,
    context: SemanticContext,
) -> tuple[ActiveTaskState, Literal["am", "pm"]] | None:
    """Resolve a persisted 10/11 ambiguity from one typed semantic hint.

    The hint never outranks clinic hours: this path is available only when both
    backend-generated candidates are operationally valid.
    """
    if state is None or spoken_period_hint not in {"am", "pm"}:
        return None
    constraints = state.constraints if state.task_type == "booking" else state.replacement
    clock = constraints.time
    if (
        clock is None
        or clock.mode != "exact"
        or clock.start_time is None
        or clock.start_time_ambiguity != "twelve_hour"
        or constraints.time_clock_source != "bare_spoken_12h"
        or constraints.date is None
        or constraints.date.mode != "exact"
        or constraints.branch_id is None
    ):
        return None

    raw_clock = str(clock.start_time).strip()
    try:
        parts = raw_clock.split(":")
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
    except (TypeError, ValueError):
        return None
    if hour not in {10, 11}:
        return None

    resolution = resolve_bare_clock_constraint(
        clock,
        date_constraint=constraints.date,
        context=context,
        branch_id=constraints.branch_id,
    )
    if resolution.status != "clarify_period" or len(resolution.valid_operating_hour_candidates) != 2:
        return None

    canonical_time = (
        f"{hour:02d}:{minute:02d}"
        if spoken_period_hint == "am"
        else f"{hour + 12:02d}:{minute:02d}"
    )
    if canonical_time not in resolution.valid_operating_hour_candidates:
        return None

    canonical = clock.model_copy(
        update={
            "start_time": canonical_time,
            "start_time_ambiguity": "none",
            "spoken_period_hint": "none",
        }
    )
    if isinstance(state, BookingTaskState):
        updated: ActiveTaskState = apply_booking_time_change(
            state,
            time=canonical,
            clock_source="bare_spoken_12h",
        )
        updated = _sync_grouped_clock(
            updated,
            time_constraint=canonical,
            clock_source="bare_spoken_12h",
        )
    else:
        updated = apply_reschedule_time_change(
            state,
            time=canonical,
            clock_source="bare_spoken_12h",
        )
    return updated, spoken_period_hint

def prepare_active_task_clock_progress(
    state: ActiveTaskState,
    *,
    operation_index: int,
    context: SemanticContext,
) -> tuple[ActiveTaskState, PlanStep | None]:
    """Resolve or block persisted exact clock ambiguity before scheduling authority.

    The product policy lives in ``resolve_bare_clock_constraint``. This boundary
    only preserves typed provenance, persists a unique canonical result in memory,
    and prevents unresolved clocks from reaching availability/proposal/write paths.
    """
    constraints = state.constraints if state.task_type == "booking" else state.replacement
    time_constraint = constraints.time
    if (
        time_constraint is None
        or time_constraint.mode != "exact"
        or time_constraint.start_time is None
        or time_constraint.start_time_ambiguity != "twelve_hour"
    ):
        return state, None

    params = _constraint_parameters(state)
    clock_source = constraints.time_clock_source
    if clock_source != "bare_spoken_12h":
        return state, PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="time",
            facts={
                **params,
                "unresolved_exact_clock": True,
                "clock_source": clock_source,
                "clock_source_missing_or_inconsistent": True,
            },
        )

    date_constraint = constraints.date
    if date_constraint is None or date_constraint.mode != "exact":
        resolution = resolve_bare_clock_constraint(
            time_constraint,
            date_constraint=date_constraint,
            context=context,
            branch_id=constraints.branch_id,
        )
        if resolution.status == "resolved" and resolution.constraint is not None:
            updated: ActiveTaskState
            if isinstance(state, BookingTaskState):
                updated = apply_booking_time_change(
                    state,
                    time=resolution.constraint,
                    clock_source="bare_spoken_12h",
                )
                updated = _sync_grouped_clock(
                    updated,
                    time_constraint=resolution.constraint,
                    clock_source="bare_spoken_12h",
                )
            else:
                updated = apply_reschedule_time_change(
                    state,
                    time=resolution.constraint,
                    clock_source="bare_spoken_12h",
                )
            return updated, None
        return state, PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="date",
            facts={
                **params,
                **_clock_resolution_facts(resolution, clock_source=clock_source),
                "bare_clock_context_required": "date",
            },
        )

    branch_params, branch_refs, branch_reason = resolve_scheduling_branch_parameters(
        params,
        context=context,
    )
    if branch_reason is not None:
        return state, PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="branch",
            facts={
                **branch_params,
                "_verified_candidate_refs": branch_refs,
                "branch_resolution_reason": branch_reason,
                "bare_clock_context_required": "branch",
            },
        )

    raw_branch = branch_params.get("branch_id")
    branch_id = str(raw_branch) if raw_branch not in (None, "") else None
    resolution = resolve_bare_clock_constraint(
        time_constraint,
        date_constraint=date_constraint,
        context=context,
        branch_id=branch_id,
    )
    facts = {
        **branch_params,
        **_clock_resolution_facts(resolution, clock_source=clock_source),
    }

    if resolution.status == "resolved" and resolution.constraint is not None:
        updated = state
        if isinstance(updated, BookingTaskState):
            if branch_id != updated.constraints.branch_id:
                updated = apply_booking_branch_change(updated, branch_id=branch_id)
            updated = apply_booking_time_change(
                updated,
                time=resolution.constraint,
                clock_source="bare_spoken_12h",
            )
            updated = _sync_grouped_clock(
                updated,
                time_constraint=resolution.constraint,
                clock_source="bare_spoken_12h",
            )
        else:
            if branch_id != updated.replacement.branch_id:
                updated = apply_reschedule_branch_change(updated, branch_id=branch_id)
            updated = apply_reschedule_time_change(
                updated,
                time=resolution.constraint,
                clock_source="bare_spoken_12h",
            )
        return updated, None

    if resolution.status == "clarify_period":
        return state, PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="time",
            facts={**facts, "clock_period_clarification": True},
        )

    if resolution.status == "outside_operating_hours":
        return state, PlanStep(
            operation_index=operation_index,
            operation_type=("book" if state.task_type == "booking" else "reschedule"),
            disposition="blocked",
            state_action="update_active",
            response_goal="requested_time_unavailable",
            facts={**facts, "clock_outside_operating_hours": True},
        )

    return state, PlanStep(
        operation_index=operation_index,
        operation_type="continue_active",
        disposition="clarify",
        state_action="update_active",
        response_goal="clarification",
        clarification_field="branch" if branch_id is None else "time",
        facts={**facts, "bare_clock_context_required": True},
    )


def _service_requires_device(service_id: str | None, context: SemanticContext) -> bool:
    if service_id is None:
        return False
    target = next(
        (
            target
            for target in context.reference_map.values()
            if target.kind == "service" and target.canonical_id == service_id
        ),
        None,
    )
    if target is None:
        return False
    return target.metadata.get("requires_laser_device") is True


def _service_ref_for_id(service_id: str, context: SemanticContext) -> str | None:
    return next(
        (
            ref
            for ref, target in context.reference_map.items()
            if target.kind == "service" and target.canonical_id == service_id
        ),
        None,
    )


def _booking_laser_service_ids(
    state: BookingTaskState,
    context: SemanticContext,
) -> list[str]:
    service_ids = state.requested_service_ids or (
        [state.constraints.service_id] if state.constraints.service_id is not None else []
    )
    return [service_id for service_id in service_ids if _service_requires_device(service_id, context)]


def _common_visit_device_keys(
    service_ids: list[str],
    context: SemanticContext,
) -> list[str]:
    if not service_ids:
        return []
    raw_map = context.model_input.get("service_device_refs")
    if not isinstance(raw_map, dict):
        return []
    ordered_sets: list[list[str]] = []
    for service_id in service_ids:
        service_ref = _service_ref_for_id(service_id, context)
        raw_refs = raw_map.get(service_ref) if service_ref is not None else None
        if not isinstance(raw_refs, list):
            return []
        keys = [
            canonical
            for ref in raw_refs
            if isinstance(ref, str)
            and (canonical := context.resolve(ref, expected_kind="device")) is not None
        ]
        ordered_sets.append(list(dict.fromkeys(keys)))
    common = list(ordered_sets[0])
    for keys in ordered_sets[1:]:
        allowed = set(keys)
        common = [key for key in common if key in allowed]
    return common


def _commercial_basis_key(state: BookingTaskState) -> str | None:
    return booking_commercial_basis_key(state)


def _booking_device_price_read(
    state: BookingTaskState,
    *,
    laser_service_ids: list[str],
    common_device_keys: list[str],
) -> ReadRequest:
    if len(state.requested_service_ids) > 1:
        return ReadRequest(
            kind="service_catalog_set",
            parameters={"service_ids": list(state.requested_service_ids)},
        )
    service_id = laser_service_ids[0]
    return ReadRequest(
        kind="service_catalog",
        parameters={
            "service_id": service_id,
            **(
                {"device_keys": list(common_device_keys)}
                if len(laser_service_ids) > 1
                else {}
            ),
        },
    )


def _booking_progress(
    state: BookingTaskState,
    *,
    operation_index: int,
    context: SemanticContext,
) -> PlanStep:
    params = _constraint_parameters(state)
    if state.requested_service_ids:
        params = {
            **params,
            "requested_service_ids": list(state.requested_service_ids),
            "multi_service_single_appointment": True,
            "booking_proposal_required": True,
        }
    service_id = state.constraints.service_id
    if service_id is None:
        return PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="service",
            facts=params,
        )
    if not state.requested_service_ids and state.derived.selected_slot_ref is not None:
        # A customer selecting one server-owned availability option is a workflow
        # selection, not an instruction to bypass the proposal/confirmation gate.
        # Represent the single service as a one-item proposal set only for this
        # already-verified selected-slot continuation.
        params = {
            **params,
            "requested_service_ids": [service_id],
            "booking_proposal_required": True,
        }
    main_requires_device = _service_requires_device(service_id, context)
    laser_service_ids = _booking_laser_service_ids(state, context)
    requires_device = bool(laser_service_ids)
    common_device_keys = _common_visit_device_keys(laser_service_ids, context)
    independent = state.independent_service_devices
    if independent:
        mapping = state.service_device_keys
        valid = (
            set(mapping) == set(laser_service_ids)
            and all(key in _common_visit_device_keys([sid], context) for sid, key in mapping.items())
            and state.constraints.device_key == mapping.get(service_id)
        )
        if not valid or state.independent_device_selection_pending:
            return PlanStep(
                operation_index=operation_index, operation_type="continue_active",
                disposition="clarify", state_action="none",
                response_goal="clarification", clarification_field="device",
                facts={"independent_device_selection_invalid": True},
            )
        params["service_device_keys"] = dict(mapping)
    if requires_device and not independent and not common_device_keys:
        return PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="device",
            facts={
                **params,
                "service_requires_laser_device": True,
                "multi_service_no_common_device": True,
            },
        )
    if (
        requires_device
        and not independent
        and state.constraints.device_key is not None
        and state.constraints.device_key not in common_device_keys
    ):
        device_price_read = _booking_device_price_read(
            state,
            laser_service_ids=laser_service_ids,
            common_device_keys=common_device_keys,
        )
        return PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="read",
            reads=[device_price_read],
            state_action="update_active",
            response_goal="answer_price",
            facts={
                **params,
                "device_key": None,
                "service_requires_laser_device": True,
                "multi_service_device_invalid": True,
                "booking_device_price_step": True,
                "compatible_visit_device_keys": list(common_device_keys),
                "device_anchor_service_id": laser_service_ids[0],
            },
        )
    if requires_device and not independent and state.constraints.device_key is None:
        device_price_read = _booking_device_price_read(
            state,
            laser_service_ids=laser_service_ids,
            common_device_keys=common_device_keys,
        )
        return PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="read",
            reads=[device_price_read],
            state_action="update_active",
            response_goal="answer_price",
            facts={
                **params,
                "service_requires_laser_device": True,
                "booking_device_price_step": True,
                "compatible_visit_device_keys": list(common_device_keys),
                "device_anchor_service_id": laser_service_ids[0],
            },
        )
    if state.constraints.date is not None:
        params, branch_refs, branch_reason = resolve_scheduling_branch_parameters(
            params, context=context
        )
        if branch_reason is not None:
            return PlanStep(
                operation_index=operation_index,
                operation_type="continue_active",
                disposition="clarify",
                state_action="update_active",
                response_goal="clarification",
                clarification_field="branch",
                facts={
                    **params,
                    "_verified_candidate_refs": branch_refs,
                    "branch_resolution_reason": branch_reason,
                },
            )
    commercial_key = _commercial_basis_key(state)
    commercial_presented = (
        commercial_key is not None
        and state.derived.commercial_basis_presented_key == commercial_key
    )
    # Backward-compatible laser tasks persisted by the first iteration already
    # proved the same standalone device price to the customer.
    if (
        not commercial_presented
        and not independent
        and requires_device
        and state.constraints.package_usage != "use_existing"
        and state.derived.commercial_basis_presented_device_key == state.constraints.device_key
    ):
        commercial_presented = True
    if not commercial_presented:
        if state.constraints.package_usage != "use_existing" and len(state.requested_service_ids) > 1:
            commercial_read = ReadRequest(
                kind="service_catalog_set",
                parameters={
                    "service_ids": list(state.requested_service_ids),
                    **(
                        {"service_device_keys": dict(state.service_device_keys)}
                        if independent else
                        {"device_key": state.constraints.device_key}
                        if state.constraints.device_key is not None
                        else {}
                    ),
                },
            )
        else:
            commercial_read = ReadRequest(
                kind=(
                    "customer_packages"
                    if state.constraints.package_usage == "use_existing"
                    else "service_catalog"
                ),
                parameters={
                    **{
                        key: params[key]
                        for key in ("service_id", "device_key")
                        if key in params and (key != "device_key" or main_requires_device)
                    },
                    **(
                        {"usable_only": True}
                        if state.constraints.package_usage == "use_existing"
                        else {}
                    ),
                },
            )
        reads = [commercial_read]
        if state.constraints.date is not None:
            availability_params = dict(params)
            availability_params.pop("service_device_keys", None)
            if not main_requires_device:
                availability_params.pop("device_key", None)
            reads.append(ReadRequest(kind="availability", parameters=availability_params))
        return PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="read",
            reads=reads,
            state_action="update_active",
            response_goal=(
                "package_information"
                if state.constraints.package_usage == "use_existing"
                else "answer_price"
            ),
            facts={
                **params,
                "service_requires_laser_device": requires_device,
                "booking_device_price_step": requires_device,
                "booking_commercial_basis_step": True,
                "commercial_basis_key": commercial_key,
                "exact_time_requested": (
                    state.constraints.time is not None
                    and state.constraints.time.mode == "exact"
                ),
                "booking_next_field": "date" if state.constraints.date is None else "booking",
            },
        )
    if state.constraints.date is None:
        return PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="date",
            facts=params,
        )

    exact_time = state.constraints.time is not None and state.constraints.time.mode == "exact"
    availability_params = dict(params)
    availability_params.pop("service_device_keys", None)
    if not main_requires_device:
        availability_params.pop("device_key", None)
    proposal_reads = []
    if len(state.requested_service_ids) > 1 and state.constraints.package_usage != "use_existing":
        proposal_reads.append(
            ReadRequest(
                kind="service_catalog_set",
                parameters={
                    "service_ids": list(state.requested_service_ids),
                    **(
                        {"service_device_keys": dict(state.service_device_keys)}
                        if independent else
                        {"device_key": state.constraints.device_key}
                        if state.constraints.device_key is not None
                        else {}
                    ),
                },
            )
        )
    proposal_reads.append(ReadRequest(kind="availability", parameters=availability_params))
    return PlanStep(
        operation_index=operation_index,
        operation_type="book",
        disposition="read",
        reads=proposal_reads,
        write_intent=WriteIntent(
            kind="booking",
            authorized=state.write_authorization.authorized,
            parameters=params,
            requires_verification=True,
        ),
        state_action="update_active",
        response_goal="present_availability",
        facts={
            **params,
            "exact_time_requested": exact_time,
            "service_requires_laser_device": requires_device,
        },
    )


def _reschedule_progress(
    state: RescheduleTaskState,
    *,
    operation_index: int,
    context: SemanticContext,
) -> PlanStep:
    params = _constraint_parameters(state)
    params["appointment_id"] = state.target.appointment_id
    if state.replacement.service_id is None:
        return PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="service",
            facts=params,
        )
    if state.replacement.date is None:
        return PlanStep(
            operation_index=operation_index,
            operation_type="continue_active",
            disposition="clarify",
            state_action="update_active",
            response_goal="clarification",
            clarification_field="date",
            facts=params,
        )

    exact_time = state.replacement.time is not None and state.replacement.time.mode == "exact"
    requires_device = _service_requires_device(state.replacement.service_id, context)
    read_params = {**params, "reschedule": True}
    return PlanStep(
        operation_index=operation_index,
        operation_type="reschedule",
        disposition="read",
        reads=[
            ReadRequest(kind="appointments", parameters={"appointment_id": state.target.appointment_id}),
            ReadRequest(kind="availability", parameters=read_params),
        ],
        write_intent=WriteIntent(
            kind="reschedule",
            authorized=state.write_authorization.authorized,
            parameters=params,
            requires_verification=True,
        ),
        state_action="update_active",
        response_goal="present_availability",
        facts={
            **params,
            "exact_time_requested": exact_time,
            "service_requires_laser_device": requires_device,
        },
    )


def plan_active_task_progress(
    state: ActiveTaskState,
    *,
    operation_index: int,
    context: SemanticContext,
) -> PlanStep:
    """Plan the next deterministic workflow step from persisted state only."""
    prepared, clock_gate = prepare_active_task_clock_progress(
        state,
        operation_index=operation_index,
        context=context,
    )
    if clock_gate is not None:
        return clock_gate
    if prepared.task_type == "booking":
        return _booking_progress(prepared, operation_index=operation_index, context=context)
    return _reschedule_progress(prepared, operation_index=operation_index, context=context)
