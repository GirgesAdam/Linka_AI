from __future__ import annotations

from typing import Any

from app.agents.v2.semantic_context import (
    ReferenceKind,
    SemanticContext,
    SemanticReferenceTarget,
)


def _reverse_refs(context: SemanticContext, kind: ReferenceKind) -> dict[str, str]:
    return {
        target.canonical_id: ref
        for ref, target in context.reference_map.items()
        if target.kind == kind
    }


def _entity_ref(
    value: object,
    *,
    kind: ReferenceKind,
    context: SemanticContext,
) -> str | None:
    if value in (None, ""):
        return None
    return _reverse_refs(context, kind).get(str(value))


def _entity_refs(
    value: object,
    *,
    kind: ReferenceKind,
    context: SemanticContext,
) -> list[str]:
    if not isinstance(value, list):
        return []
    reverse = _reverse_refs(context, kind)
    return [reverse[str(item)] for item in value if str(item) in reverse]


def _safe_constraints(value: object, context: SemanticContext) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    safe: dict[str, object] = {}
    mappings: tuple[tuple[str, ReferenceKind, str], ...] = (
        ("service_id", "service", "service_ref"),
        ("doctor_id", "doctor", "doctor_ref"),
        ("branch_id", "branch", "branch_ref"),
        ("device_key", "device", "device_ref"),
        ("package_id", "package", "package_ref"),
    )
    for input_key, kind, output_key in mappings:
        ref = _entity_ref(value.get(input_key), kind=kind, context=context)
        if ref is not None:
            safe[output_key] = ref
    service_refs = _entity_refs(
        value.get("service_ids") or value.get("requested_service_ids"),
        kind="service",
        context=context,
    )
    if service_refs:
        safe["service_refs"] = service_refs
    doctor_refs = _entity_refs(value.get("doctor_ids"), kind="doctor", context=context)
    if doctor_refs:
        safe["doctor_refs"] = doctor_refs
    pulse_count = value.get("pulse_count")
    if isinstance(pulse_count, int) and not isinstance(pulse_count, bool) and pulse_count > 0:
        safe["pulse_count"] = pulse_count
    for key in ("date", "time", "time_clock_source", "package_usage"):
        item = value.get(key)
        if item not in (None, "", {}, []):
            safe[key] = item
    return safe


def _safe_target(value: object, context: SemanticContext) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    safe: dict[str, object] = {}
    appointment_ref = _entity_ref(
        value.get("appointment_id"),
        kind="appointment",
        context=context,
    )
    if appointment_ref is not None:
        safe["appointment_ref"] = appointment_ref
    safe.update(_safe_constraints(value, context))
    if value.get("start_local") not in (None, ""):
        safe["start_local"] = value.get("start_local")
    return safe


def _safe_option_snapshot(
    value: object,
    *,
    context: SemanticContext,
) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    safe: dict[str, object] = {}
    purpose = value.get("purpose")
    if purpose not in (None, ""):
        safe["purpose"] = purpose
    lifecycle_action = value.get("lifecycle_action")
    if lifecycle_action in {"cancel_appointment", "confirm_appointment", "reschedule"}:
        safe["lifecycle_action"] = lifecycle_action
    raw_options = value.get("options")
    if not isinstance(raw_options, list):
        return safe
    options: list[dict[str, object]] = []
    for index, raw in enumerate(raw_options, start=1):
        if not isinstance(raw, dict):
            continue
        option: dict[str, object] = {"index": index}
        if raw.get("label") not in (None, ""):
            option["label"] = raw.get("label")
        payload = raw.get("payload")
        if isinstance(payload, dict):
            for key in (
                "start_time_24h",
                "end_time_24h",
                "start_local",
                "doctor_name",
                "laser_device_name",
                "service_name",
            ):
                if payload.get(key) not in (None, ""):
                    option[key] = payload.get(key)
            appointment_ref = _entity_ref(
                payload.get("appointment_id"),
                kind="appointment",
                context=context,
            )
            if appointment_ref is not None:
                option["appointment_ref"] = appointment_ref
            device_ref = _entity_ref(
                payload.get("device_key") or payload.get("laser_device_key"),
                kind="device",
                context=context,
            )
            if device_ref is not None:
                option["device_ref"] = device_ref
        options.append(option)
    if options:
        safe["options"] = options
    return safe


def active_task_semantic_view(
    active_task: dict[str, Any] | None,
    *,
    context: SemanticContext,
) -> dict[str, object]:
    """Expose only ephemeral refs and conversational task facts to the interpreter."""
    if not isinstance(active_task, dict):
        return {}
    task_type = active_task.get("task_type")
    if task_type not in {"booking", "reschedule"}:
        return {}

    safe: dict[str, object] = {"task_type": task_type}
    if active_task.get("status") not in (None, ""):
        safe["status"] = active_task.get("status")

    if task_type == "booking":
        # Conversational hint only: the persisted backend task remains the sole
        # authority for writes. Never expose grant IDs, timestamps or raw metadata.
        authorization = active_task.get("write_authorization")
        safe["booking_execution_authorized"] = (
            isinstance(authorization, dict)
            and authorization.get("operation") == "booking"
            and authorization.get("authorized") is True
        )
        constraints = _safe_constraints(active_task.get("constraints"), context)
        if constraints:
            safe["constraints"] = constraints
        requested = active_task.get("requested_service_ids")
        requested_refs: list[str] = []
        if isinstance(requested, list):
            for service_id in requested:
                ref = _entity_ref(service_id, kind="service", context=context)
                if ref is not None and ref not in requested_refs:
                    requested_refs.append(ref)
        if requested_refs:
            safe["requested_service_refs"] = requested_refs
        else:
            grouped = active_task.get("grouped")
            if isinstance(grouped, dict):
                raw_components = grouped.get("components")
                if isinstance(raw_components, list):
                    components = [
                        _safe_constraints(component, context)
                        for component in raw_components
                        if isinstance(component, dict)
                    ]
                    components = [component for component in components if component]
                    if len(components) >= 2:
                        safe["grouped_components"] = components
        proposal = active_task.get("proposal")
        if isinstance(proposal, dict):
            safe["pending_booking_proposal"] = {
                "awaiting_confirmation": True,
                "service_refs": requested_refs,
                **{
                    key: proposal[key]
                    for key in ("start_at", "end_at", "expires_at")
                    if proposal.get(key) not in (None, "")
                },
            }
    else:
        target = _safe_target(active_task.get("target"), context)
        replacement = _safe_constraints(active_task.get("replacement"), context)
        if target:
            safe["target"] = target
        if replacement:
            safe["replacement"] = replacement

    snapshot = _safe_option_snapshot(
        active_task.get("option_snapshot"),
        context=context,
    )
    if snapshot:
        safe["pending_choice"] = snapshot
    return safe


def verified_read_semantic_view(
    read_context: dict[str, Any] | None,
    *,
    context: SemanticContext,
) -> dict[str, object]:
    """Expose only the immediately previous verified read scope and safe result summary."""
    if not isinstance(read_context, dict):
        return {}
    operation_type = read_context.get("operation_type")
    if not isinstance(operation_type, str) or not operation_type:
        return {}
    safe: dict[str, object] = {"operation_type": operation_type}
    safe.update(_safe_constraints(read_context, context))
    status = read_context.get("status")
    if isinstance(status, str) and status:
        safe["status"] = status
    branch_refs = read_context.get("branch_candidate_refs")
    if isinstance(branch_refs, list):
        safe_branch_refs = [
            str(value) for value in branch_refs if isinstance(value, str) and value
        ]
        if safe_branch_refs:
            safe["branch_candidate_refs"] = safe_branch_refs
    branch_reason = read_context.get("branch_resolution_reason")
    if isinstance(branch_reason, str) and branch_reason:
        safe["branch_resolution_reason"] = branch_reason
    appointment_ref = _entity_ref(
        read_context.get("appointment_id"),
        kind="appointment",
        context=context,
    )
    if appointment_ref is not None:
        safe["appointment_ref"] = appointment_ref
    raw_reference_options = read_context.get("availability_reference_options")
    if isinstance(raw_reference_options, list):
        safe_options: list[dict[str, object]] = []
        for raw_option in raw_reference_options:
            if not isinstance(raw_option, dict):
                continue
            safe_option = {
                key: raw_option[key]
                for key in (
                    "index",
                    "concrete",
                    "start_local",
                    "end_local",
                    "start_time_24h",
                    "end_time_24h",
                    "doctor_name",
                    "laser_device_name",
                )
                if raw_option.get(key) not in (None, "")
            }
            safe_options.append(safe_option)
        if safe_options:
            safe["availability_reference_options"] = safe_options
    anchor = read_context.get("availability_reference_anchor_index")
    if isinstance(anchor, int) and not isinstance(anchor, bool) and anchor > 0:
        safe["availability_reference_anchor_index"] = anchor

    option_count = read_context.get("availability_option_count")
    if isinstance(option_count, int) and option_count >= 0:
        safe["availability_option_count"] = option_count
        safe["availability_found"] = option_count > 0
    return safe


def presented_availability_semantic_view(
    value: dict[str, Any] | None,
    *,
    context: SemanticContext,
) -> dict[str, object]:
    """Expose the latest displayed availability list without canonical slot authority."""
    if not isinstance(value, dict):
        return {}
    raw_options = value.get("availability_reference_options")
    if not isinstance(raw_options, list) or not raw_options:
        return {}

    safe: dict[str, object] = {}
    safe.update(_safe_constraints(value, context))
    options: list[dict[str, object]] = []
    for raw in raw_options:
        if not isinstance(raw, dict):
            continue
        option = {
            key: raw[key]
            for key in (
                "option_ref",
                "concrete",
                "start_local",
                "end_local",
                "start_time_24h",
                "end_time_24h",
                "doctor_name",
                "laser_device_name",
            )
            if raw.get(key) not in (None, "")
        }
        if option.get("option_ref"):
            options.append(option)
    if not options:
        return {}
    safe["options"] = options
    selected = value.get("last_selected_option_ref")
    if isinstance(selected, str) and selected:
        safe["last_selected_option_ref"] = selected
    return safe


def verified_action_semantic_view(
    action_context: dict[str, Any] | None,
    *,
    context: SemanticContext,
) -> dict[str, object]:
    """Expose a minimal immediately previous completed action scope."""
    if not isinstance(action_context, dict):
        return {}
    operation_type = action_context.get("operation_type")
    supported_operation = operation_type in {
        "buy_pulse_pack", "buy_package", "book", "cancel_appointment", "reschedule"
    }
    if operation_type == "reschedule" and (
        action_context.get("status") not in {"pending", "confirmed"}
        or action_context.get("appointment_id") in (None, "")
    ):
        return {}
    raw_package_actions = action_context.get("package_actions")
    if not supported_operation and not isinstance(raw_package_actions, list):
        return {}

    safe: dict[str, object] = (
        {"operation_type": operation_type} if supported_operation else {}
    )
    if action_context.get("status") not in (None, ""):
        safe["status"] = action_context["status"]

    if operation_type == "cancel_appointment":
        appointment_ref = _entity_ref(
            action_context.get("appointment_id"),
            kind="appointment",
            context=context,
        )
        if appointment_ref is not None:
            safe["appointment_ref"] = appointment_ref

    safe.update(_safe_constraints(action_context, context))
    if isinstance(raw_package_actions, list):
        package_actions: list[dict[str, object]] = []
        for raw in raw_package_actions:
            if not isinstance(raw, dict):
                continue
            item: dict[str, object] = {}
            package_ref = _entity_ref(
                raw.get("patient_package_id"), kind="package", context=context
            )
            service_ref = _entity_ref(
                raw.get("service_id"), kind="service", context=context
            )
            device_ref = _entity_ref(
                raw.get("device_key"), kind="device", context=context
            )
            if package_ref is not None:
                item["package_ref"] = package_ref
            if service_ref is not None:
                item["service_ref"] = service_ref
            if device_ref is not None:
                item["device_ref"] = device_ref
            sessions = raw.get("package_sessions")
            if isinstance(sessions, int) and not isinstance(sessions, bool) and sessions > 0:
                item["package_sessions"] = sessions
            if item:
                package_actions.append(item)
        if package_actions:
            safe["package_actions"] = package_actions
    if operation_type in {"book", "reschedule"}:
        appointment_ref = _entity_ref(
            action_context.get("appointment_id"),
            kind="appointment",
            context=context,
        )
        if appointment_ref is not None:
            safe["appointment_ref"] = appointment_ref
        if action_context.get("start_at") not in (None, ""):
            safe["start_at"] = action_context["start_at"]
    return safe


def automation_context_semantic_view(
    automation_context: dict[str, Any] | None,
    *,
    context: SemanticContext,
) -> dict[str, object]:
    """Expose only server-verified automation focus through opaque refs."""
    if not isinstance(automation_context, dict):
        return {}
    if automation_context.get("source") != "automation_engine":
        return {}

    safe: dict[str, object] = {"source": "automation_engine"}
    rule_key = automation_context.get("automation_rule_key")
    if isinstance(rule_key, str) and rule_key:
        safe["automation_rule_key"] = rule_key

    appointment_ref = _entity_ref(
        automation_context.get("appointment_id"),
        kind="appointment",
        context=context,
    )
    if appointment_ref is not None:
        safe["appointment_ref"] = appointment_ref

    service_ref = _entity_ref(
        automation_context.get("service_id"),
        kind="service",
        context=context,
    )
    if service_ref is not None:
        safe["service_ref"] = service_ref

    device_ref = _entity_ref(
        automation_context.get("device_key"),
        kind="device",
        context=context,
    )
    if device_ref is not None:
        safe["device_ref"] = device_ref

    if automation_context.get("appointment_status") not in (None, ""):
        safe["appointment_status"] = automation_context["appointment_status"]
    if automation_context.get("start_at") not in (None, ""):
        safe["start_at"] = automation_context["start_at"]
    return safe


def pending_choice_semantic_view(
    value: dict[str, Any] | None,
    *,
    context: SemanticContext,
) -> dict[str, object]:
    return _safe_option_snapshot(value, context=context)



_STATE_ID_KINDS: dict[str, ReferenceKind] = {
    "service_id": "service",
    "doctor_id": "doctor",
    "branch_id": "branch",
    "device_key": "device",
    "appointment_id": "appointment",
    "package_id": "package",
    "patient_package_id": "package",
}


def _state_has_stale_refs(value: object, *, context: SemanticContext) -> bool:
    """Return True when persisted canonical state points outside the current catalog."""
    if isinstance(value, dict):
        for key, item in value.items():
            kind = _STATE_ID_KINDS.get(key)
            if kind is not None and item not in (None, ""):
                if _entity_ref(item, kind=kind, context=context) is None:
                    return True
            if key == "doctor_ids" and isinstance(item, list):
                reverse = _reverse_refs(context, "doctor")
                if any(str(doctor_id) not in reverse for doctor_id in item):
                    return True
            if _state_has_stale_refs(item, context=context):
                return True
    elif isinstance(value, list):
        return any(_state_has_stale_refs(item, context=context) for item in value)
    return False


def _collect_verified_refs(value: object, *, context: SemanticContext) -> set[str]:
    refs: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key.endswith("_ref") and isinstance(item, str) and item in context.reference_map:
                refs.add(item)
                continue
            if key.endswith("_refs") and isinstance(item, list):
                refs.update(
                    str(ref)
                    for ref in item
                    if isinstance(ref, str) and ref in context.reference_map
                )
                continue
            refs.update(_collect_verified_refs(item, context=context))
    elif isinstance(value, list):
        for item in value:
            refs.update(_collect_verified_refs(item, context=context))
    return refs


def _apply_verified_focus(
    context: SemanticContext,
    model_input: dict[str, object],
    *,
    block_focus: bool = False,
) -> SemanticContext:
    """Keep broad identity discovery while focusing verified operational detail."""
    metadata = dict(context.server_metadata)
    blocked = bool(metadata.get("semantic_focus_blocked")) or block_focus
    metadata["semantic_focus_blocked"] = blocked

    broad_appointments = list(metadata.get("broad_appointments") or ())
    broad_packages = list(metadata.get("broad_packages") or ())
    if blocked:
        model_input["appointments"] = broad_appointments
        model_input["packages"] = broad_packages
        model_input["focused_context"] = {}
        return SemanticContext(
            model_input=model_input,
            reference_map=context.reference_map,
            server_metadata=metadata,
        )

    refs: set[str] = set()
    for key in (
        "active_task",
        "pending_choice",
        "recent_verified_read",
        "recent_verified_action",
        "automation_context",
    ):
        refs.update(_collect_verified_refs(model_input.get(key), context=context))

    if not refs:
        model_input["appointments"] = broad_appointments
        model_input["packages"] = broad_packages
        model_input["focused_context"] = {}
        return SemanticContext(
            model_input=model_input,
            reference_map=context.reference_map,
            server_metadata=metadata,
        )

    raw_details = metadata.get("focus_details")
    details = raw_details if isinstance(raw_details, dict) else {}
    grouped: dict[str, list[dict[str, object]]] = {}
    appointment_refs: set[str] = set()
    package_refs: set[str] = set()
    for ref in sorted(refs):
        target = context.reference_map.get(ref)
        detail = details.get(ref)
        if target is None or not isinstance(detail, dict):
            continue
        grouped.setdefault(f"{target.kind}s", []).append(dict(detail))
        if target.kind == "appointment":
            appointment_refs.add(ref)
        elif target.kind == "package":
            package_refs.add(ref)

    model_input["appointments"] = [
        row for row in broad_appointments
        if isinstance(row, dict) and row.get("ref") in appointment_refs
    ]
    model_input["packages"] = [
        row for row in broad_packages
        if isinstance(row, dict) and row.get("ref") in package_refs
    ]
    model_input["focused_context"] = grouped
    return SemanticContext(
        model_input=model_input,
        reference_map=context.reference_map,
        server_metadata=metadata,
    )


def with_safe_task_context(
    context: SemanticContext,
    *,
    active_task: dict[str, Any] | None = None,
    pending_choice: dict[str, Any] | None = None,
) -> SemanticContext:
    model_input = dict(context.model_input)
    model_input["active_task"] = active_task_semantic_view(active_task, context=context)
    model_input["pending_choice"] = pending_choice_semantic_view(
        pending_choice,
        context=context,
    )
    stale = _state_has_stale_refs(active_task, context=context) or _state_has_stale_refs(
        pending_choice,
        context=context,
    )
    return _apply_verified_focus(context, model_input, block_focus=stale)

def _with_recent_verified_read_appointment_reference(
    context: SemanticContext,
    read_context: dict[str, Any],
) -> SemanticContext:
    """Add one server-owned ephemeral ref for the bounded verified appointment anchor."""
    appointment_id = read_context.get("appointment_id")
    if appointment_id in (None, ""):
        return context
    if _entity_ref(appointment_id, kind="appointment", context=context) is not None:
        return context

    reference_map = dict(context.reference_map)
    index = 1
    while f"A{index}" in reference_map:
        index += 1
    appointment_ref = f"A{index}"
    reference_map[appointment_ref] = SemanticReferenceTarget(
        kind="appointment",
        canonical_id=str(appointment_id),
    )

    metadata = dict(context.server_metadata)
    raw_details = metadata.get("focus_details")
    focus_details = dict(raw_details) if isinstance(raw_details, dict) else {}
    focus_details[appointment_ref] = {"ref": appointment_ref}
    metadata["focus_details"] = focus_details
    return SemanticContext(
        model_input=dict(context.model_input),
        reference_map=reference_map,
        server_metadata=metadata,
    )


def with_safe_read_context(
    context: SemanticContext,
    *,
    read_context: dict[str, Any] | None = None,
) -> SemanticContext:
    if read_context is None:
        return context
    context = _with_recent_verified_read_appointment_reference(context, read_context)
    model_input = dict(context.model_input)
    model_input["recent_verified_read"] = verified_read_semantic_view(
        read_context,
        context=context,
    )
    stale = _state_has_stale_refs(read_context, context=context)
    return _apply_verified_focus(context, model_input, block_focus=stale)


def _with_recent_booking_appointment_reference(
    context: SemanticContext,
    action_context: dict[str, Any],
) -> SemanticContext:
    """Add one server-owned ephemeral ref for a just-completed booking target."""
    if action_context.get("operation_type") != "book":
        return context
    appointment_id = action_context.get("appointment_id")
    if appointment_id in (None, ""):
        return context
    if _entity_ref(appointment_id, kind="appointment", context=context) is not None:
        return context

    reference_map = dict(context.reference_map)
    index = 1
    while f"A{index}" in reference_map:
        index += 1
    appointment_ref = f"A{index}"
    reference_map[appointment_ref] = SemanticReferenceTarget(
        kind="appointment",
        canonical_id=str(appointment_id),
    )

    metadata = dict(context.server_metadata)
    raw_details = metadata.get("focus_details")
    focus_details = dict(raw_details) if isinstance(raw_details, dict) else {}
    focus_details[appointment_ref] = {"ref": appointment_ref}
    metadata["focus_details"] = focus_details
    return SemanticContext(
        model_input=dict(context.model_input),
        reference_map=reference_map,
        server_metadata=metadata,
    )


def with_safe_action_context(
    context: SemanticContext,
    *,
    action_context: dict[str, Any] | None = None,
) -> SemanticContext:
    if action_context is None:
        return context
    context = _with_recent_booking_appointment_reference(context, action_context)
    model_input = dict(context.model_input)
    model_input["recent_verified_action"] = verified_action_semantic_view(
        action_context,
        context=context,
    )
    stale = _state_has_stale_refs(action_context, context=context)
    return _apply_verified_focus(context, model_input, block_focus=stale)


def _with_automation_appointment_reference(
    context: SemanticContext,
    automation_context: dict[str, Any],
) -> SemanticContext:
    """Add one opaque appointment ref from verified automation metadata."""
    appointment_id = automation_context.get("appointment_id")
    if appointment_id in (None, ""):
        return context
    if _entity_ref(appointment_id, kind="appointment", context=context) is not None:
        return context

    reference_map = dict(context.reference_map)
    index = 1
    while f"A{index}" in reference_map:
        index += 1
    appointment_ref = f"A{index}"
    reference_map[appointment_ref] = SemanticReferenceTarget(
        kind="appointment",
        canonical_id=str(appointment_id),
    )

    metadata = dict(context.server_metadata)
    raw_details = metadata.get("focus_details")
    focus_details = dict(raw_details) if isinstance(raw_details, dict) else {}
    focus_details[appointment_ref] = {"ref": appointment_ref}
    metadata["focus_details"] = focus_details
    return SemanticContext(
        model_input=dict(context.model_input),
        reference_map=reference_map,
        server_metadata=metadata,
    )


def with_safe_automation_context(
    context: SemanticContext,
    *,
    automation_context: dict[str, Any] | None = None,
) -> SemanticContext:
    """Expose automation focus without promoting it to verified read/action authority."""
    if automation_context is None:
        return context
    context = _with_automation_appointment_reference(context, automation_context)
    model_input = dict(context.model_input)
    model_input["automation_context"] = automation_context_semantic_view(
        automation_context,
        context=context,
    )
    stale = _state_has_stale_refs(automation_context, context=context)
    return _apply_verified_focus(context, model_input, block_focus=stale)

def with_safe_availability_reference_context(
    context: SemanticContext,
    *,
    availability_context: dict[str, Any] | None = None,
) -> SemanticContext:
    """Carry server-owned displayed availability independently of side-read focus."""
    if availability_context is None:
        return context
    model_input = dict(context.model_input)
    model_input["presented_availability"] = presented_availability_semantic_view(
        availability_context,
        context=context,
    )
    stale = _state_has_stale_refs(availability_context, context=context)
    return _apply_verified_focus(context, model_input, block_focus=stale)
