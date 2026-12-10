from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.agents.v2.semantic_context import (
    build_semantic_context,
    ground_turn_references,
    resolve_service_device_selections,
)
from app.agents.v2.semantic_state_view import with_safe_task_context
from app.agents.v2.turn_contract import (
    EntityReference,
    ServiceDeviceSelection,
    TiaTurnUnderstanding,
    TurnEntities,
    TurnOperation,
)
from app.services.agent_v2.planner import PlannerContext, ReadRequest, plan_turn
from app.services.agent_v2.read_executor import ReadExecutionContext, _read_service_catalog_set
from app.services.agent_v2.state import BookingTaskState, CustomerConstraints, WriteAuthorization

NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)
A = "canonical-service-a"
B = "canonical-service-b"


def catalog():
    def row(service_id, name, device, price):
        return {
            "id": service_id, "name": name, "requires_laser_device": True,
            "operational_category": "laser", "currency": "EGP",
            "laser_devices": [{
                "device_key": device, "device_name": device.title(),
                "configured": True, "price_minor": price,
                "currency": "EGP", "duration_minutes": 30,
            }],
        }
    return {"services": [row(A, "Service A", "candela", 30000),
                         row(B, "Service B", "prime_lase", 17000)]}


def ref(context, kind, value):
    return next(r for r, target in context.reference_map.items()
                if target.kind == kind and target.canonical_id == value)


def selections(context):
    return [
        ServiceDeviceSelection(service_ref=ref(context, "service", A),
                               device_ref=ref(context, "device", "candela")),
        ServiceDeviceSelection(service_ref=ref(context, "service", B),
                               device_ref=ref(context, "device", "prime_lase")),
    ]


def turn(context, *, kind="pricing", pairs=None):
    return TiaTurnUnderstanding(operations=[TurnOperation(
        type=kind,
        execution_intent="informational" if kind == "pricing" else "execute",
        entities=TurnEntities(
            service=EntityReference(candidate_refs=[ref(context, "service", A),
                                                     ref(context, "service", B)],
                                    candidate_mode="set"),
            service_device_selections=selections(context) if pairs is None else pairs,
        ),
    )])


def test_grounded_independent_pairs_remain_distinct():
    context = build_semantic_context(catalog())
    grounded = ground_turn_references(turn(context), context)
    assert resolve_service_device_selections(
        grounded.operations[0].entities.service_device_selections, context
    ) == {A: "candela", B: "prime_lase"}


@pytest.mark.parametrize("bad", ["invented", "wrong_kind", "incompatible", "duplicate"])
def test_bad_pair_is_not_silently_removed(bad):
    context = build_semantic_context(catalog())
    pairs = selections(context)
    if bad == "duplicate":
        pairs.append(pairs[0])
    else:
        wrong = {"invented": "made-up", "wrong_kind": ref(context, "service", B),
                 "incompatible": ref(context, "device", "prime_lase")}[bad]
        pairs[0] = pairs[0].model_copy(update={"device_ref": wrong})
    grounded = ground_turn_references(turn(context, pairs=pairs), context)
    result = grounded.operations[0].entities.service_device_selections
    assert len(result) == len(pairs)
    assert resolve_service_device_selections(result, context) is None
    step = plan_turn(grounded, PlannerContext(semantic_context=context, active_task=None, now=NOW)).steps[0]
    assert step.disposition == "clarify"
    assert not step.reads
    assert step.write_intent is None


def test_explicit_pair_price_reads_each_device_not_a_common_device():
    data = catalog()
    context = build_semantic_context(data)
    step = plan_turn(turn(context), PlannerContext(semantic_context=context, active_task=None, now=NOW)).steps[0]
    assert step.disposition == "read"
    assert step.write_intent is None
    assert step.reads[0].parameters == {
        "service_ids": [A, B], "service_device_keys": {A: "candela", B: "prime_lase"}
    }
    result = _read_service_catalog_set(step.reads[0], ReadExecutionContext(
        db=SimpleNamespace(), workspace=SimpleNamespace(), patient=SimpleNamespace(),
        now=NOW, catalog=data, adapter=None,
    ))
    assert result.ok
    assert result.payload["device_resolved"]
    assert len(result.payload["variants"]) == 1
    variant = result.payload["variants"][0]
    assert variant["total_price_minor"] == 47000
    assert variant["device_name"] is None
    assert [c["price_minor"] for c in variant["components"]] == [30000, 17000]
    assert [c["device_name"] for c in variant["components"]] == ["Candela", "Prime_Lase"]


@pytest.mark.parametrize("mapping", [{A: "candela"}, {A: "candela", B: "candela"},
                                     {A: "candela", B: "prime_lase", "unknown": "candela"}])
def test_explicit_price_read_rejects_missing_or_invalid_pairs(mapping):
    result = _read_service_catalog_set(ReadRequest(
        kind="service_catalog_set",
        parameters={"service_ids": [A, B], "service_device_keys": mapping},
    ), ReadExecutionContext(db=SimpleNamespace(), workspace=SimpleNamespace(),
                            patient=SimpleNamespace(), now=NOW, catalog=catalog(), adapter=None))
    assert not result.ok
    assert not result.payload


def test_booking_cannot_drop_explicit_pairs_into_old_single_device_path():
    context = build_semantic_context(catalog())
    step = plan_turn(turn(context, kind="book"), PlannerContext(semantic_context=context, active_task=None, now=NOW)).steps[0]
    assert step.disposition == "read"
    assert step.state_action == "start_booking"
    assert step.facts["service_device_keys"] == {A: "candela", B: "prime_lase"}
    assert step.write_intent is None


def test_active_task_price_preserves_independent_device_mapping():
    context = build_semantic_context(catalog())
    task = BookingTaskState(
        requested_service_ids=[A, B],
        service_device_keys={A: "candela", B: "prime_lase"},
        constraints=CustomerConstraints(service_id=A, device_key="candela"),
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
    )
    understanding = TiaTurnUnderstanding(operations=[TurnOperation(
        type="pricing", execution_intent="informational", entities=TurnEntities(),
    )])
    step = plan_turn(understanding, PlannerContext(
        semantic_context=context, active_task=task, now=NOW,
    )).steps[0]
    assert step.reads[0].parameters == {
        "service_ids": [A, B], "service_device_keys": {A: "candela", B: "prime_lase"}
    }
    assert step.write_intent is None


def test_safe_task_view_exposes_only_ephemeral_service_device_refs():
    import json

    context = build_semantic_context(catalog())
    active = {
        "task_type": "booking",
        "requested_service_ids": [A, B],
        "service_device_keys": {A: "candela", B: "prime_lase", "unknown": "private-key"},
    }
    safe = with_safe_task_context(context, active_task=active)
    view = safe.model_input["active_task"]
    assert view["service_device_selections"] == [p.model_dump() for p in selections(context)]
    serialized = json.dumps(view)
    assert A not in serialized and B not in serialized
    assert "private-key" not in serialized


def test_pricing_outcome_retains_component_device_names():
    from app.services.agent_v2.outcome_builder import _read_facts
    from app.services.agent_v2.response_contract import _service_commercial_truth

    result = _read_service_catalog_set(ReadRequest(
        kind="service_catalog_set",
        parameters={"service_ids": [A, B], "service_device_keys": {A: "candela", B: "prime_lase"}},
    ), ReadExecutionContext(db=SimpleNamespace(), workspace=SimpleNamespace(),
                            patient=SimpleNamespace(), now=NOW, catalog=catalog(), adapter=None))
    facts = _read_facts(result, requested_service_details={"price"})
    components = facts["visit_price"]["variants"][0]["components"]
    assert [c["device_name"] for c in components] == ["Candela", "Prime_Lase"]
    truth = _service_commercial_truth(facts)
    assert truth is not None and truth.complete_set
    assert truth.kind == "visit_service_total"
    assert "Candela" in truth.options[0].service_name
    assert "Prime_Lase" in truth.options[0].service_name


def test_explicit_booking_normalization_and_state_transition_preserve_pairs():
    from app.services.agent_v2.active_task_progress import plan_active_task_progress
    from app.services.agent_v2.state_executor import apply_step_state
    from app.services.agent_v2.turn_normalization import (
        collapse_booking_service_sets,
        expand_multi_service_operations,
    )

    data = catalog()
    context = build_semantic_context(data)
    understanding, sets = collapse_booking_service_sets(turn(context, kind="book"),
        semantic_context=context, catalog=data)
    understanding, groups = expand_multi_service_operations(understanding,
        semantic_context=context, booking_service_sets=sets)
    assert len(understanding.operations) == 1 and not groups
    step = plan_turn(understanding, PlannerContext(
        semantic_context=context, active_task=None, now=NOW)).steps[0]
    result = _read_service_catalog_set(step.reads[0], ReadExecutionContext(
        db=SimpleNamespace(), workspace=SimpleNamespace(), patient=SimpleNamespace(),
        now=NOW, catalog=data, adapter=None))
    from app.services.agent_v2.read_executor import ReadExecutionBundle
    state = apply_step_state(None, step=step, operation=understanding.operations[0],
        reads=ReadExecutionBundle(results=[result]), now=NOW, turn_id="new", catalog=data).active_task
    assert state.independent_service_devices
    assert state.service_device_keys == {A: "candela", B: "prime_lase"}
    assert state.requested_service_ids == [A, B]
    assert state.constraints.service_id == A
    assert state.write_authorization.authorized
    assert plan_active_task_progress(state, operation_index=0, context=context).clarification_field == "date"

    # An explicit correction of one service preserves the other and invalidates the old price.
    data["services"][1]["laser_devices"].append({
        "device_key": "candela", "device_name": "Candela", "duration_minutes": 10,
        "price_minor": 20000, "configured": True, "currency": "EGP",
    })
    context = build_semantic_context(data)
    correction = TiaTurnUnderstanding(operations=[TurnOperation(
        type="continue_active", active_task_relationship="continue",
        entities=TurnEntities(service_device_selections=[
            ServiceDeviceSelection(service_ref=ref(context, "service", B),
                                   device_ref=ref(context, "device", "candela")),
        ]),
    )])
    patch = plan_turn(correction, PlannerContext(
        semantic_context=context, active_task=state, now=NOW)).steps[0]
    assert patch.state_action == "update_active"
    updated = apply_step_state(state, step=patch, operation=correction.operations[0],
        reads=None, now=NOW, turn_id="correction", catalog=data).active_task
    assert updated.service_device_keys == {A: "candela", B: "candela"}
    assert updated.independent_service_devices
    assert updated.derived.commercial_basis_presented_key is None
    assert updated.proposal is None and updated.option_snapshot is None


def test_independent_booking_incomplete_selection_fails_closed():
    context = build_semantic_context(catalog())
    step = plan_turn(turn(context, kind="book", pairs=selections(context)[:1]),
        PlannerContext(semantic_context=context, active_task=None, now=NOW)).steps[0]
    assert step.disposition == "clarify"
    assert step.write_intent is None
    assert step.facts["independent_device_selection_pending"]
    assert step.facts["missing_device_service_ids"] == [B]


def test_missing_pair_is_collected_without_losing_first_choice():
    from app.services.agent_v2.active_task_progress import plan_active_task_progress
    from app.services.agent_v2.state_executor import apply_step_state

    data = catalog()
    context = build_semantic_context(data)
    first = turn(context, kind="book", pairs=selections(context)[:1])
    step = plan_turn(first, PlannerContext(semantic_context=context, active_task=None, now=NOW)).steps[0]
    pending = apply_step_state(None, step=step, operation=first.operations[0], reads=None,
                              now=NOW, turn_id="partial", catalog=data).active_task
    assert pending.independent_service_devices and pending.independent_device_selection_pending
    assert pending.service_device_keys == {A: "candela"}
    assert pending.requested_service_ids == [A, B]
    blocked = plan_active_task_progress(pending, operation_index=0, context=context)
    assert blocked.write_intent is None and blocked.clarification_field == "device"

    # Ordinary device choice is unambiguous when only one service is missing a device.
    followup = TiaTurnUnderstanding(operations=[TurnOperation(
        type="continue_active", active_task_relationship="continue",
        entities=TurnEntities(device=EntityReference(ref=ref(context, "device", "prime_lase"))),
    )])
    patch = plan_turn(followup, PlannerContext(semantic_context=context, active_task=pending, now=NOW)).steps[0]
    assert patch.state_action == "update_active"
    complete = apply_step_state(pending, step=patch, operation=followup.operations[0], reads=None,
                               now=NOW, turn_id="complete", catalog=data).active_task
    assert not complete.independent_device_selection_pending
    assert complete.service_device_keys == {A: "candela", B: "prime_lase"}
    assert plan_active_task_progress(complete, operation_index=0, context=context).reads[0].kind == "service_catalog_set"


def test_compound_request_with_explicit_pairs_does_not_book_a_subset():
    context = build_semantic_context(catalog())
    understanding = turn(context, kind="book")
    understanding = understanding.model_copy(update={"operations": [
        understanding.operations[0],
        TurnOperation(type="book", entities=TurnEntities(
            service=EntityReference(ref=ref(context, "service", A))
        )),
    ]})
    plan = plan_turn(understanding, PlannerContext(semantic_context=context, active_task=None, now=NOW))
    assert len(plan.steps) == 1
    assert plan.steps[0].disposition == "clarify"
    assert plan.steps[0].write_intent is None
    assert plan.steps[0].state_action == "none"


def test_partial_device_pair_for_second_service_is_retained_and_completed():
    from app.services.agent_v2.state_executor import apply_step_state

    data = catalog()
    context = build_semantic_context(data)
    second_only = turn(context, kind="book", pairs=[selections(context)[1]])
    step = plan_turn(second_only, PlannerContext(
        semantic_context=context, active_task=None, now=NOW,
    )).steps[0]
    assert step.disposition == "clarify"
    assert step.clarification_field == "device"
    assert step.facts["service_id"] == B
    assert step.facts["device_key"] == "prime_lase"
    assert step.facts["service_device_keys"] == {B: "prime_lase"}
    pending = apply_step_state(
        None, step=step, operation=second_only.operations[0], reads=None,
        now=NOW, turn_id="second-service-first", catalog=data,
    ).active_task
    assert isinstance(pending, BookingTaskState)
    assert pending.service_device_keys == {B: "prime_lase"}
    assert pending.constraints.service_id == B
    assert pending.independent_device_selection_pending

    followup = TiaTurnUnderstanding(operations=[TurnOperation(
        type="continue_active", active_task_relationship="continue",
        entities=TurnEntities(service_device_selections=[selections(context)[0]]),
    )])
    completed_step = plan_turn(followup, PlannerContext(
        semantic_context=context, active_task=pending, now=NOW,
    )).steps[0]
    assert completed_step.disposition == "state_update"
    assert completed_step.facts["service_device_keys"] == {
        A: "candela", B: "prime_lase",
    }
    completed = apply_step_state(
        pending, step=completed_step, operation=followup.operations[0], reads=None,
        now=NOW, turn_id="second-service-first-completed", catalog=data,
    ).active_task
    assert isinstance(completed, BookingTaskState)
    assert completed.service_device_keys == {A: "candela", B: "prime_lase"}
    assert not completed.independent_device_selection_pending


def test_informational_partial_device_selection_never_changes_booking_state():
    from app.services.agent_v2.state_executor import apply_step_state

    data = catalog()
    context = build_semantic_context(data)
    information = turn(context, kind="book", pairs=[selections(context)[0]])
    operation = information.operations[0].model_copy(update={"execution_intent": "informational"})
    information = TiaTurnUnderstanding(operations=[operation])
    step = plan_turn(information, PlannerContext(
        semantic_context=context, active_task=None, now=NOW,
    )).steps[0]
    assert step.disposition == "clarify"
    assert step.clarification_field == "device"
    assert step.state_action == "none"
    assert step.write_intent is None
    transition = apply_step_state(
        None, step=step, operation=operation, reads=None,
        now=NOW, turn_id="informational-partial", catalog=data,
    )
    assert transition.active_task is None

    active = BookingTaskState(
        constraints=CustomerConstraints(service_id=A, device_key="candela"),
        requested_service_ids=[A, B],
        service_device_keys={A: "candela"},
        independent_service_devices=True,
        independent_device_selection_pending=True,
        write_authorization=WriteAuthorization(operation="booking", authorized=False),
    )
    continuing = operation.model_copy(update={
        "type": "continue_active",
        "active_task_relationship": "continue",
    })
    continuation = TiaTurnUnderstanding(operations=[continuing])
    active_step = plan_turn(continuation, PlannerContext(
        semantic_context=context, active_task=active, now=NOW,
    )).steps[0]
    assert active_step.disposition == "clarify"
    assert active_step.state_action == "none"
    unchanged = apply_step_state(
        active, step=active_step, operation=continuing, reads=None,
        now=NOW, turn_id="informational-active-partial", catalog=data,
    )
    assert unchanged.active_task == active
