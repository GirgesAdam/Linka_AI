from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage

from app.agents.v2.availability_pagination import (
    availability_windows_from_outcome_facts,
    select_availability_window_page,
)
from app.agents.v2.availability_reference_interpreter import (
    interpret_availability_reference_turn,
)
from app.agents.v2.responder import compose_v2_customer_reply
from app.agents.v2.semantic_context import SemanticContext, build_semantic_context
from app.agents.v2.semantic_state_view import (
    with_safe_availability_reference_context,
    with_safe_read_context,
    with_safe_task_context,
)
from app.agents.v2.turn_contract import Selection, TiaTurnUnderstanding, TurnEntities, TurnOperation
from app.agents.v2.turn_interpreter import interpret_customer_turn_v2
from app.services.agent_v2.active_task_progress import (
    adapt_matching_active_task_step,
    persist_initial_task_intent,
    plan_active_task_progress,
    prepare_active_task_clock_progress,
    resolve_pending_bare_clock_period,
)
from app.services.agent_v2.compound_turn_policy import (
    compound_write_group,
    normalize_compound_turn_plan,
)
from app.services.agent_v2.grouped_booking_continuity import (
    explicitly_narrow_grouped_booking_task,
    restore_grouped_booking_understanding,
)
from app.services.agent_v2.orchestrator import (
    _advance_after_reads,
    _attach_verified_booking_proposal_to_task,
    _auto_resolve_single_booking_device,
    _compatibility_failure_step,
    _current_review_proposal_reference_plan,
    _grouped_visit_reference_understanding,
    _prepare_booking_proposal,
    _verified_booking_selection_plan,
)
from app.services.agent_v2.outcome import TurnOutcome
from app.services.agent_v2.outcome_builder import build_handoff_outcome, build_step_outcome
from app.services.agent_v2.planner import (
    PlannerContext,
    PlanStep,
    TurnPlan,
    plan_turn,
)
from app.services.agent_v2.read_executor import ReadExecutionBundle
from app.services.agent_v2.reference_resolution import build_availability_reference_options
from app.services.agent_v2.state import ActiveTaskState, BookingProposal, BookingTaskState
from app.services.agent_v2.state_executor import (
    apply_step_state,
    complete_state_after_action,
    finalize_step_after_state_transition,
)
from app.services.agent_v2.test_harness import (
    V2FixtureEnvironment,
    V2HarnessStepTrace,
    execute_fixture_reads,
)
from app.services.agent_v2.turn_normalization import (
    collapse_booking_service_sets,
    expand_multi_service_operations,
    guard_multiple_booking_writes,
    merge_same_turn_grouped_availability_operations,
    merge_same_visit_booking_operations,
    recollapse_restored_booking_visit_groups,
    tag_booking_service_sets,
)


@dataclass(frozen=True)
class V2StatefulHarnessResult:
    understanding: TiaTurnUnderstanding
    plan: TurnPlan
    traces: tuple[V2HarnessStepTrace, ...]
    outcomes: tuple[TurnOutcome, ...]
    reply: str
    responder_model: str
    active_task: ActiveTaskState | None
    recent_read_context: dict[str, Any] | None = None
    availability_reference_context: dict[str, Any] | None = None
    reference_semantic_path_used: bool = False
    reference_action: str | None = None
    selected_option_ref: str | None = None
    reference_exact_time: str | None = None
    reference_selection_scope: str | None = None
    full_interpreter_called: bool = True
    reference_structured_output_error: bool = False



def _fixture_availability_context(
    *,
    plan: TurnPlan,
    traces: list[V2HarnessStepTrace],
    fixture: V2FixtureEnvironment,
    active_task: ActiveTaskState | None,
) -> dict[str, Any] | None:
    requested = (
        list(dict.fromkeys(active_task.requested_service_ids))
        if isinstance(active_task, BookingTaskState)
        else []
    )
    canonical_grouped_requested: list[str] = []
    components: list[tuple[str, dict[str, object], list[dict[str, object]], list[str]]] = []
    for trace in traces:
        step = next(
            (
                item
                for item in reversed(plan.steps)
                if item.operation_index == trace.operation_index
                and any(request.kind == "availability" for request in item.reads)
            ),
            None,
        )
        if step is None:
            continue
        step_requested = step.facts.get("requested_service_ids")
        if (
            step.facts.get("multi_service_single_appointment") is True
            and isinstance(step_requested, list)
        ):
            canonical_requested = list(
                dict.fromkeys(
                    str(item) for item in step_requested if item not in (None, "")
                )
            )
            if len(canonical_requested) > 1 and set(canonical_requested) == set(requested):
                canonical_grouped_requested = canonical_requested
        availability_read = next(
            (request for request in step.reads if request.kind == "availability"),
            None,
        )
        if availability_read is None:
            continue
        service_id = str(availability_read.parameters.get("service_id") or "")
        service_name, windows = availability_windows_from_outcome_facts(trace.outcome.facts)
        if not service_id or not windows:
            continue
        selected_windows, selected_keys, _ = select_availability_window_page(
            windows,
            service_name=service_name,
            shown_keys=set(),
        )
        bundle = execute_fixture_reads(step, fixture)
        verified_slots: list[dict[str, object]] = []
        for result in bundle.results:
            if result.kind != "availability":
                continue
            raw_slots = result.payload.get("slots")
            if isinstance(raw_slots, list):
                verified_slots.extend(dict(item) for item in raw_slots if isinstance(item, dict))
        options = build_availability_reference_options(
            displayed_windows=selected_windows,
            verified_slots=verified_slots,
        )
        if options:
            components.append((service_id, availability_read.parameters, options, selected_keys))
    if not components:
        return None

    if canonical_grouped_requested:
        selected_components = [
            item for item in components if item[0] in canonical_grouped_requested
        ]
        requested = canonical_grouped_requested
    elif len(requested) > 1 and {item[0] for item in components} >= set(requested):
        selected_components = [item for item in components if item[0] in requested]
    else:
        selected_components = [components[-1]]
        requested = []

    options: list[dict[str, object]] = []
    keys: set[str] = set()
    common_scope: dict[str, object] | None = None
    for service_id, params, component_options, selected_keys in selected_components:
        keys.update(selected_keys)
        scope = {
            key: value
            for key in (
                "service_id",
                "branch_id",
                "doctor_id",
                "doctor_ids",
                "device_key",
                "date",
                "time",
                "package_usage",
            )
            if (value := params.get(key)) not in (None, "", [], {})
        }
        common_scope = scope if common_scope is None else {
            key: value
            for key, value in common_scope.items()
            if scope.get(key) == value
        }
        for option in component_options:
            item = dict(option)
            item["index"] = len(options) + 1
            item["option_ref"] = f"opt_{len(options) + 1}"
            item["service_id"] = service_id
            options.append(item)
    context: dict[str, Any] = {
        "operation_type": "availability",
        "availability_reference_options": options,
        "availability_option_count": len(options),
        **(common_scope or {}),
    }
    if requested:
        context["requested_service_ids"] = requested
        context["multi_service_single_appointment"] = True
    else:
        requested_from_steps = [
            str(item)
            for trace in traces
            for step in plan.steps
            if step.operation_index == trace.operation_index
            for item in (
                step.facts.get("requested_service_ids")
                if isinstance(step.facts.get("requested_service_ids"), list)
                else []
            )
            if item not in (None, "")
        ]
        if requested_from_steps:
            context["requested_service_ids"] = list(dict.fromkeys(requested_from_steps))
    if keys:
        context["availability_presented_window_keys"] = sorted(keys)
    return context


def _fixture_recent_read_context(
    *,
    plan: TurnPlan,
    traces: list[V2HarnessStepTrace],
    fixture: V2FixtureEnvironment,
    active_task: ActiveTaskState | None,
    previous_read_context: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Mirror live_chat's last-verified-read scope independently of availability refs."""
    for step in reversed(plan.steps):
        if step.facts.get("verified_availability_reference") is True and isinstance(
            previous_read_context, dict
        ):
            context = dict(previous_read_context)
            selected_index = step.facts.get("availability_reference_index")
            if isinstance(selected_index, int) and not isinstance(selected_index, bool):
                context["availability_reference_anchor_index"] = selected_index
            return context

    for step in reversed(plan.steps):
        if step.disposition != "read" or step.write_intent is not None or not step.reads:
            continue
        context: dict[str, Any] = {"operation_type": step.operation_type}
        scope_source = step.facts
        if step.operation_type == "appointment_list":
            appointment_read = next(
                (request for request in step.reads if request.kind == "appointments"),
                None,
            )
            if appointment_read is not None:
                scope_source = appointment_read.parameters

        for key in (
            "service_id",
            "branch_id",
            "requested_service_ids",
            "doctor_id",
            "doctor_ids",
            "device_key",
            "date",
            "time",
            "package_usage",
        ):
            value = scope_source.get(key)
            if value not in (None, "", [], {}):
                context[key] = value

        trace = next(
            (
                item for item in reversed(traces)
                if item.operation_index == step.operation_index
            ),
            None,
        )
        if trace is not None:
            verified = getattr(trace, "verified_parameters", {})
            if isinstance(verified, dict):
                if step.operation_type == "appointment_list":
                    appointment_id = verified.get("appointment_id")
                    if appointment_id not in (None, ""):
                        context["appointment_id"] = str(appointment_id)
                if any(request.kind == "package_offers" for request in step.reads):
                    package_offer_id = verified.get("package_offer_id")
                    package_sessions = verified.get("package_sessions")
                    service_id = verified.get("service_id")
                    if (
                        package_offer_id not in (None, "")
                        and isinstance(package_sessions, int)
                        and not isinstance(package_sessions, bool)
                        and package_sessions > 0
                        and service_id not in (None, "")
                    ):
                        context["package_offer_id"] = str(package_offer_id)
                        context["package_sessions"] = package_sessions
                        context["service_id"] = str(service_id)
                        if verified.get("device_key") not in (None, ""):
                            context["device_key"] = str(verified["device_key"])

            if step.operation_type in {"availability", "book", "reschedule"}:
                availability_context = _fixture_availability_context(
                    plan=plan,
                    traces=traces,
                    fixture=fixture,
                    active_task=active_task,
                )
                if availability_context is not None:
                    context.update(availability_context)

        if step.operation_type == "doctor_info" and context.get("service_id") and not (
            context.get("doctor_id") or context.get("doctor_ids")
        ):
            service_id = str(context["service_id"])
            doctor_ids = [
                str(row["id"])
                for row in (fixture.catalog.get("doctors") or [])
                if isinstance(row, dict)
                and row.get("id")
                and isinstance(row.get("service_ids"), list)
                and service_id in {str(item) for item in row["service_ids"]}
            ]
            if doctor_ids:
                context["doctor_ids"] = doctor_ids
        return context
    return None


def _task_dict(active_task: ActiveTaskState | None) -> dict[str, Any] | None:
    return active_task.model_dump(mode="json") if active_task is not None else None


def _advance(step: PlanStep, bundle: ReadExecutionBundle) -> PlanStep:
    return _advance_after_reads(step, bundle)


def _simulated_action(step: PlanStep, *, simulate_writes: bool) -> tuple[str | None, dict[str, object] | None]:
    if step.disposition != "write_ready":
        return None, None
    if not simulate_writes:
        raise RuntimeError(
            f"V2 stateful test reached write-ready operation {step.operation_type}; "
            "enable simulation or test the write executor separately."
        )
    kind = step.write_intent.kind if step.write_intent is not None else None
    return kind, {"ok": True}


def _operation_for_step(
    understanding: TiaTurnUnderstanding,
    step: PlanStep,
) -> TurnOperation:
    try:
        return understanding.operations[step.operation_index]
    except IndexError as exc:
        raise RuntimeError("V2 plan referenced an operation outside the structured turn.") from exc


def _fixture_additional_service_resolver(
    proposal: BookingProposal,
    *,
    catalog: dict[str, Any],
) -> list[object]:
    services = {
        str(row.get("id")): row
        for row in (catalog.get("services") or [])
        if isinstance(row, dict) and row.get("id") not in (None, "")
    }
    resolved: list[object] = []
    for service_id in proposal.additional_service_ids:
        row = services.get(str(service_id))
        if row is None:
            return []
        device_key = proposal.device_key if row.get("requires_laser_device") is True else None
        resolved.append(SimpleNamespace(service_id=service_id, device_key=device_key))
    return resolved


def _execute_step(
    *,
    step: PlanStep,
    operation: TurnOperation,
    understanding: TiaTurnUnderstanding,
    semantic_context: SemanticContext,
    fixture: V2FixtureEnvironment,
    current_task: ActiveTaskState | None,
    local_now: datetime,
    timezone_name: str,
    turn_id: str,
    simulate_writes: bool,
    step_group_key: str | None = None,
    executed_step_collector: list[PlanStep] | None = None,
    read_bundle_transform: Callable[[ReadExecutionBundle, str], ReadExecutionBundle] | None = None,
) -> tuple[V2HarnessStepTrace, TurnOutcome, ActiveTaskState | None]:
    executed_steps: list[PlanStep] = [step]
    bundle = execute_fixture_reads(step, fixture) if step.reads else ReadExecutionBundle()
    if read_bundle_transform is not None and bundle.results:
        bundle = read_bundle_transform(bundle, step.operation_type)

    compatibility_step = _compatibility_failure_step(step, bundle)
    advanced = compatibility_step or _advance(step, bundle)
    advanced = _auto_resolve_single_booking_device(advanced, bundle)
    advanced, pending_proposal = _prepare_booking_proposal(
        advanced,
        operation=operation,
        reads=bundle,
        current_task=current_task,
        db=object(),
        workspace=SimpleNamespace(id="fixture-workspace", timezone=timezone_name),
        patient=SimpleNamespace(id="fixture-patient"),
        catalog=fixture.catalog,
        now=local_now,
        turn_id=turn_id,
        additional_service_resolver=lambda proposal: _fixture_additional_service_resolver(
            proposal,
            catalog=fixture.catalog,
        ),
    )
    transition = apply_step_state(
        current_task,
        step=advanced,
        operation=operation,
        reads=bundle if bundle.results else None,
        now=local_now,
        turn_id=turn_id,
        catalog=fixture.catalog,
    )
    advanced = finalize_step_after_state_transition(advanced, transition)
    task_after_transition = transition.active_task
    if pending_proposal is not None and isinstance(task_after_transition, BookingTaskState):
        task_after_transition = _attach_verified_booking_proposal_to_task(
            task_after_transition,
            proposal=pending_proposal,
            selected_option_ref=(
                str(advanced.facts.get("selected_option_ref") or "")
                if advanced.facts.get("verified_booking_slot_selection") is True
                else None
            ),
            catalog=fixture.catalog,
            timezone_name=timezone_name,
        )

    continue_same_turn_booking = (
        advanced.facts.get("device_auto_resolved") is True
        or (
            advanced.facts.get("booking_commercial_basis_step") is True
            and advanced.facts.get("booking_next_field") == "booking"
            and advanced.facts.get("exact_time_requested") is True
        )
    )
    if (
        continue_same_turn_booking
        and isinstance(task_after_transition, BookingTaskState)
        and step_group_key is None
    ):
        task_after_transition, clock_gate = prepare_active_task_clock_progress(
            task_after_transition,
            operation_index=advanced.operation_index,
            context=semantic_context,
        )
        continuation_step = clock_gate or plan_active_task_progress(
            task_after_transition,
            operation_index=advanced.operation_index,
            context=semantic_context,
        )
        continuation_bundle = (
            execute_fixture_reads(continuation_step, fixture)
            if continuation_step.reads
            else ReadExecutionBundle()
        )
        if read_bundle_transform is not None and continuation_bundle.results:
            continuation_bundle = read_bundle_transform(
                continuation_bundle,
                continuation_step.operation_type,
            )
        continuation_compatibility = _compatibility_failure_step(
            continuation_step,
            continuation_bundle,
        )
        continuation_advanced = continuation_compatibility or _advance(
            continuation_step,
            continuation_bundle,
        )
        combined_bundle = ReadExecutionBundle(
            results=[*bundle.results, *continuation_bundle.results],
            verification=continuation_bundle.verification,
        )
        continuation_advanced, continuation_proposal = _prepare_booking_proposal(
            continuation_advanced,
            operation=operation,
            reads=combined_bundle,
            current_task=task_after_transition,
            db=object(),
            workspace=SimpleNamespace(id="fixture-workspace", timezone=timezone_name),
            patient=SimpleNamespace(id="fixture-patient"),
            catalog=fixture.catalog,
            now=local_now,
            turn_id=turn_id,
            additional_service_resolver=lambda proposal: _fixture_additional_service_resolver(
                proposal,
                catalog=fixture.catalog,
            ),
        )
        continuation_transition = apply_step_state(
            task_after_transition,
            step=continuation_advanced,
            operation=operation,
            reads=combined_bundle if combined_bundle.results else None,
            now=local_now,
            turn_id=turn_id,
            catalog=fixture.catalog,
        )
        continuation_advanced = finalize_step_after_state_transition(
            continuation_advanced,
            continuation_transition,
        )
        task_after_transition = continuation_transition.active_task
        if continuation_proposal is not None and isinstance(
            task_after_transition, BookingTaskState
        ):
            task_after_transition = _attach_verified_booking_proposal_to_task(
                task_after_transition,
                proposal=continuation_proposal,
                selected_option_ref=(
                    str(continuation_advanced.facts.get("selected_option_ref") or "")
                    if continuation_advanced.facts.get("verified_booking_slot_selection") is True
                    else None
                ),
                catalog=fixture.catalog,
                timezone_name=timezone_name,
            )
        advanced = continuation_advanced
        bundle = combined_bundle
        executed_steps.append(continuation_step)

    simulated_write, action_result = _simulated_action(
        advanced,
        simulate_writes=simulate_writes,
    )
    if action_result is not None:
        task_after_transition = complete_state_after_action(
            task_after_transition,
            step=advanced,
            action_result=action_result,
        ).active_task

    outcome = build_step_outcome(
        advanced,
        turn=understanding,
        semantic_context=semantic_context,
        reads=bundle if bundle.results else None,
        action_result=action_result,
        active_task_summary=None,
    )
    trace = V2HarnessStepTrace(
        operation_index=advanced.operation_index,
        operation_type=advanced.operation_type,
        disposition_before=step.disposition,
        disposition_after=advanced.disposition,
        read_kinds=tuple(result.kind for result in bundle.results),
        simulated_write=simulated_write,
        outcome=outcome,
        verified_parameters=dict(bundle.verification.verified_parameters),
        availability_slots=tuple(
            dict(slot)
            for result in bundle.results
            if result.kind == "availability"
            and isinstance(result.payload.get("slots"), list)
            for slot in result.payload["slots"]
            if isinstance(slot, dict)
        ),
    )
    if executed_step_collector is not None:
        executed_step_collector.extend(executed_steps)
    return trace, outcome, task_after_transition

def run_v2_stateful_fixture_turn(
    *,
    history: list[BaseMessage],
    local_now: datetime,
    timezone_name: str = "Africa/Cairo",
    clinic_name: str = "Linka Test Clinic",
    env: V2FixtureEnvironment | None = None,
    active_task: ActiveTaskState | None = None,
    recent_read_context: dict[str, Any] | None = None,
    availability_reference_context: dict[str, Any] | None = None,
    simulate_writes: bool = True,
    turn_id: str | None = None,
    read_bundle_transform: Callable[[ReadExecutionBundle, str], ReadExecutionBundle] | None = None,
) -> V2StatefulHarnessResult:
    """Run one real V2 semantic turn while persisting workflow state in memory only.

    The state is returned to the caller for the next turn. No database persistence, V1 code,
    clinic write adapter, production customer delivery, or real write action is used.
    """
    fixture = env or V2FixtureEnvironment()
    semantic_context: SemanticContext = build_semantic_context(fixture.catalog)
    semantic_context = with_safe_task_context(
        semantic_context,
        active_task=_task_dict(active_task),
    )
    semantic_context = with_safe_read_context(
        semantic_context,
        read_context=recent_read_context,
    )
    semantic_context = with_safe_availability_reference_context(
        semantic_context,
        availability_context=availability_reference_context,
    )
    latest_customer_text = next(
        (
            str(message.content).strip()
            for message in reversed(history)
            if isinstance(message, HumanMessage)
            and isinstance(message.content, str)
            and message.content.strip()
        ),
        "",
    )
    reference_interpretation = None
    full_interpreter_called = False
    grouped_reference_understanding = None
    grouped_reference_task = None
    reference_plan_override = None
    if (
        latest_customer_text
        and isinstance(availability_reference_context, dict)
        and isinstance(
            availability_reference_context.get("availability_reference_options"), list
        )
    ):
        reference_interpretation = interpret_availability_reference_turn(
            latest_customer_text=latest_customer_text,
            availability_context=availability_reference_context,
        )
        current_review_proposal_plan = _current_review_proposal_reference_plan(
            active_task,
            decision=reference_interpretation.decision,
            availability_context=availability_reference_context,
            catalog=fixture.catalog,
            now=local_now,
        )
        if current_review_proposal_plan is not None:
            reference_plan_override = current_review_proposal_plan
        verified_selection = _verified_booking_selection_plan(
            active_task,
            decision=reference_interpretation.decision,
            availability_context=availability_reference_context,
            catalog=fixture.catalog,
            selection_time=reference_interpretation.decision.exact_time,
            now=local_now,
        )
        if reference_plan_override is None and verified_selection is not None:
            reference_plan_override, availability_reference_context = verified_selection
        grouped_reference = (
            _grouped_visit_reference_understanding(
                active_task,
                decision=reference_interpretation.decision,
                availability_context=availability_reference_context,
                catalog=fixture.catalog,
            )
            if reference_plan_override is None
            and reference_interpretation.decision.action in {"clarify", "select_presented_option"}
            else None
        )
        if grouped_reference is not None:
            grouped_reference_understanding, grouped_reference_task = grouped_reference

    decision = reference_interpretation.decision if reference_interpretation is not None else None
    if decision is not None and decision.action in {"new_search", "refresh_availability"}:
        model_input = dict(semantic_context.model_input)
        model_input["availability_followup_intent"] = {
            "action": decision.action,
            "time_constraint": (
                decision.time_constraint.model_dump(mode="json")
                if decision.time_constraint is not None
                else None
            ),
        }
        semantic_context = SemanticContext(
            model_input=model_input,
            reference_map=semantic_context.reference_map,
            server_metadata=semantic_context.server_metadata,
        )

    if reference_plan_override is not None:
        understanding = TiaTurnUnderstanding(
            operations=[
                TurnOperation(
                    type="book",
                    entities=TurnEntities(),
                    selection=Selection(
                        kind="ref",
                        ref=str(reference_interpretation.decision.option_ref),
                    ),
                    execution_intent="informational",
                    active_task_relationship="continue",
                    continues_previous=True,
                )
            ]
        )
    elif grouped_reference_understanding is not None:
        understanding = grouped_reference_understanding
        active_task = grouped_reference_task
    else:
        full_interpreter_called = True
        understanding = interpret_customer_turn_v2(
            history=history,
            semantic_context=semantic_context,
            timezone_name=timezone_name,
            local_now=local_now,
        )

    typed_period_hints = {
        hint
        for operation in understanding.operations
        for hint in (
            getattr(operation.entities.time, "spoken_period_hint", "none"),
            getattr(operation.selection, "spoken_period_hint", "none")
            if operation.selection is not None
            else "none",
        )
        if hint in {"am", "pm"}
    }
    if len(typed_period_hints) == 1:
        typed_period_resolution = resolve_pending_bare_clock_period(
            active_task,
            next(iter(typed_period_hints)),
            context=semantic_context,
        )
        if typed_period_resolution is not None:
            active_task, _resolved_period = typed_period_resolution
            semantic_context = with_safe_task_context(
                semantic_context,
                active_task=_task_dict(active_task),
            )
            understanding = TiaTurnUnderstanding(
                operations=[
                    TurnOperation(
                        type="continue_active",
                        entities=TurnEntities(),
                        execution_intent="execute",
                        active_task_relationship="continue",
                        continues_previous=True,
                    )
                ]
            )
    reference_semantic_path_used = reference_interpretation is not None
    reference_action = (
        reference_interpretation.decision.action
        if reference_interpretation is not None
        else None
    )
    selected_option_ref = (
        reference_interpretation.decision.option_ref
        if reference_interpretation is not None
        else None
    )
    reference_exact_time = (
        reference_interpretation.decision.exact_time
        if reference_interpretation is not None
        else None
    )
    reference_selection_scope = (
        reference_interpretation.decision.selection_scope
        if reference_interpretation is not None
        else None
    )
    reference_structured_output_error = (
        reference_interpretation.structured_output_error
        if reference_interpretation is not None
        else False
    )
    understanding = merge_same_visit_booking_operations(understanding)
    understanding = merge_same_turn_grouped_availability_operations(
        understanding,
        semantic_context=semantic_context,
        catalog=fixture.catalog,
    )
    initial_booking_task = active_task if isinstance(active_task, BookingTaskState) else None
    understanding, booking_service_sets = collapse_booking_service_sets(
        understanding,
        semantic_context=semantic_context,
        catalog=fixture.catalog,
        active_task=initial_booking_task,
    )
    understanding, semantic_visit_groups = expand_multi_service_operations(
        understanding,
        semantic_context=semantic_context,
        booking_service_sets=booking_service_sets,
    )
    narrowed_booking_task = explicitly_narrow_grouped_booking_task(
        understanding,
        active_task=initial_booking_task,
        context=semantic_context,
        catalog=fixture.catalog,
        booking_service_sets=booking_service_sets,
    )
    understanding, restored_visit_groups = restore_grouped_booking_understanding(
        understanding,
        active_task=initial_booking_task,
        context=semantic_context,
        booking_service_sets=booking_service_sets,
    )
    if restored_visit_groups:
        understanding, restored_service_sets, restored_visit_groups = (
            recollapse_restored_booking_visit_groups(
                understanding,
                semantic_context=semantic_context,
                catalog=fixture.catalog,
                restored_visit_groups=restored_visit_groups,
            )
        )
        booking_service_sets = {**booking_service_sets, **restored_service_sets}
    semantic_visit_groups = {
        **semantic_visit_groups,
        **restored_visit_groups,
    }
    planner_active_task: ActiveTaskState | None = narrowed_booking_task or active_task
    plan = reference_plan_override or plan_turn(
        understanding,
        PlannerContext(
            semantic_context=semantic_context,
            active_task=planner_active_task,
            now=local_now,
        ),
    )
    plan = tag_booking_service_sets(
        plan, service_sets=booking_service_sets, catalog=fixture.catalog
    )
    plan = normalize_compound_turn_plan(
        plan,
        catalog=fixture.catalog,
        operation_visit_groups=semantic_visit_groups,
    )
    plan = guard_multiple_booking_writes(plan)
    resolved_turn_id = turn_id or f"fixture-turn-{len(history)}"

    if plan.handoff_category is not None:
        outcome = build_handoff_outcome(plan)
        reply, model = compose_v2_customer_reply(
            clinic_name=clinic_name,
            timezone_name=timezone_name,
            local_now=local_now,
            history=history,
            outcomes=[outcome],
        )
        return V2StatefulHarnessResult(
            understanding=understanding,
            plan=plan,
            traces=(),
            outcomes=(outcome,),
            reply=reply,
            responder_model=model,
            active_task=active_task,
            recent_read_context=recent_read_context,
            availability_reference_context=availability_reference_context,
            reference_semantic_path_used=reference_semantic_path_used,
            reference_action=reference_action,
            selected_option_ref=selected_option_ref,
            reference_exact_time=reference_exact_time,
            reference_selection_scope=reference_selection_scope,
            full_interpreter_called=full_interpreter_called,
            reference_structured_output_error=reference_structured_output_error,
        )

    current_task: ActiveTaskState | None = narrowed_booking_task or active_task
    traces: list[V2HarnessStepTrace] = []
    outcomes: list[TurnOutcome] = []
    executed_steps: list[PlanStep] = []

    for planned_step in plan.steps:
        operation = _operation_for_step(understanding, planned_step)
        effective_step = adapt_matching_active_task_step(
            planned_step,
            operation=operation,
            active_task=current_task,
            context=semantic_context,
        )
        effective_step = persist_initial_task_intent(
            effective_step,
            operation=operation,
            context=semantic_context,
        )

        if effective_step.state_action == "update_active":
            initial_transition = apply_step_state(
                current_task,
                step=effective_step,
                operation=operation,
                reads=None,
                now=local_now,
                turn_id=resolved_turn_id,
                catalog=fixture.catalog,
            )
            current_task = initial_transition.active_task
            if current_task is None:
                trace, outcome, current_task = _execute_step(
                    step=effective_step,
                    operation=operation,
                    understanding=understanding,
                    semantic_context=semantic_context,
                    fixture=fixture,
                    current_task=current_task,
                    local_now=local_now,
                    timezone_name=timezone_name,
                    turn_id=resolved_turn_id,
                    simulate_writes=simulate_writes,
                    step_group_key=(
                        compound_write_group(effective_step)
                        or compound_write_group(planned_step)
                    ),
                    executed_step_collector=executed_steps,
                    read_bundle_transform=read_bundle_transform,
                )
            else:
                executed_steps.append(effective_step)
                current_task, clock_gate = prepare_active_task_clock_progress(
                    current_task,
                    operation_index=effective_step.operation_index,
                    context=semantic_context,
                )
                progress = clock_gate or plan_active_task_progress(
                    current_task,
                    operation_index=effective_step.operation_index,
                    context=semantic_context,
                )
                trace, outcome, current_task = _execute_step(
                    step=progress,
                    operation=operation,
                    understanding=understanding,
                    semantic_context=semantic_context,
                    fixture=fixture,
                    current_task=current_task,
                    local_now=local_now,
                    timezone_name=timezone_name,
                    turn_id=resolved_turn_id,
                    simulate_writes=simulate_writes,
                    step_group_key=(
                        compound_write_group(effective_step)
                        or compound_write_group(planned_step)
                    ),
                    executed_step_collector=executed_steps,
                    read_bundle_transform=read_bundle_transform,
                )
        else:
            trace, outcome, current_task = _execute_step(
                step=effective_step,
                operation=operation,
                understanding=understanding,
                semantic_context=semantic_context,
                fixture=fixture,
                current_task=current_task,
                local_now=local_now,
                timezone_name=timezone_name,
                turn_id=resolved_turn_id,
                simulate_writes=simulate_writes,
                step_group_key=(
                    compound_write_group(effective_step)
                    or compound_write_group(planned_step)
                ),
                executed_step_collector=executed_steps,
                read_bundle_transform=read_bundle_transform,
            )

        traces.append(trace)
        outcomes.append(outcome)

    reply, model = compose_v2_customer_reply(
        clinic_name=clinic_name,
        timezone_name=timezone_name,
        local_now=local_now,
        history=history,
        outcomes=outcomes,
    )
    effective_plan = plan.model_copy(update={"steps": executed_steps})
    next_read_context = _fixture_recent_read_context(
        plan=effective_plan,
        traces=traces,
        fixture=fixture,
        active_task=current_task,
        previous_read_context=recent_read_context,
    )
    next_availability_context = _fixture_availability_context(
        plan=effective_plan,
        traces=traces,
        fixture=fixture,
        active_task=current_task,
    )
    completed_booking_or_reschedule = any(
        outcome.status == "completed"
        and outcome.response_goal in {"booking_completed", "reschedule_completed"}
        for outcome in outcomes
    )
    if completed_booking_or_reschedule:
        next_availability_context = None
    elif next_availability_context is None:
        next_availability_context = availability_reference_context
    return V2StatefulHarnessResult(
        understanding=understanding,
        plan=effective_plan,
        traces=tuple(traces),
        outcomes=tuple(outcomes),
        reply=reply,
        responder_model=model,
        active_task=current_task,
        recent_read_context=next_read_context,
        availability_reference_context=next_availability_context,
        reference_semantic_path_used=reference_semantic_path_used,
        reference_action=reference_action,
        selected_option_ref=selected_option_ref,
        reference_exact_time=reference_exact_time,
        reference_selection_scope=reference_selection_scope,
        full_interpreter_called=full_interpreter_called,
        reference_structured_output_error=reference_structured_output_error,
    )
