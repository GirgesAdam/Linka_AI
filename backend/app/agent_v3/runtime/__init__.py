"""Synchronous W2 boundary. Caller provides a dedicated session and persisted inbound."""

from copy import deepcopy
from time import monotonic
from uuid import uuid4

from sqlalchemy import select, text

from app.agent_v3.context import build, ref
from app.agent_v3.model_gateway import PROMPT_VERSION as PROMPT_VERSION
from app.agent_v3.model_gateway import (
    Call,
    Claim,
    FakeModel,
    Gateway,
    MuseGateway,
    Reply,
)
from app.agent_v3.records import Run, summarize
from app.agent_v3.reply import (
    HANDOFF_AR,
    HANDOFF_EN,
    HOLD,
    HOLD_EN,
    ConfirmationButton,
    TestSink,
    TrustedConfirmation,
    render_reply,
)
from app.agent_v3.tasks import Update, apply_update
from app.agent_v3.tools.registry import (
    CONTRACTS,
    HANDOFF,
    READ,
    Gate,
    OwnershipLost,
    inbound_fingerprint,
    owns_turn,
    patient_inbounds,
)
from app.models.agent_v3_proposal import V3BookingProposalDisplay
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.services.handoffs import create_handoff

MAX_STEPS = 8
GROUNDING_REJECTION_REASON = (
    "The previous reply included an ungrounded value or a claim without a supporting "
    "current-turn tool result. Retry once using only typed claims and their exact "
    "backend placeholders; do not type digits, dates, times or currency in free text."
)


class GroundingRejected(ValueError):
    """The single permitted regeneration did not produce a grounded reply."""


def _language_text(language, arabic, english):
    return english if language == "en" else arabic


def _outbound_message(db, *, workspace, conversation, inbound, now, content, metadata):
    message = Message(
        workspace_id=workspace.id,
        conversation_id=conversation.id,
        sender_type="ai",
        direction="outbound",
        message_type="text",
        content=content,
        delivery_status="sent",
        in_reply_to_message_id=inbound.id,
        metadata_json={**metadata, "agent_runtime_version": "v3"},
        created_at=now,
    )
    db.add(message)
    db.flush()
    return message


def _record_rendered_reply(db, *, workspace, conversation, inbound, now, rendered, language):
    if rendered.suppress:
        return
    if rendered.proposal_to_display is not None:
        proposal = rendered.proposal_to_display
        display_id = uuid4()
        history = db.scalars(patient_inbounds(workspace.id, conversation.id).with_only_columns(Message.id))
        message = _outbound_message(
            db,
            workspace=workspace,
            conversation=conversation,
            inbound=inbound,
            now=now,
            content=rendered.text,
            metadata={
                "source": "agent_v3_test_sink",
                "confirmation_button": str(display_id),
                "inbound_fingerprint": inbound_fingerprint(history),
                "proposal_display": {
                    "proposal_ref": ref("proposal", proposal),
                    "fingerprint": proposal.fingerprint,
                },
            },
        )
        db.add(
            V3BookingProposalDisplay(
                id=display_id,
                workspace_id=workspace.id,
                conversation_id=conversation.id,
                proposal_id=proposal.id,
                message_id=message.id,
                proposal_fingerprint=proposal.fingerprint,
                displayed_at=now,
            )
        )
        db.flush()
        return ConfirmationButton(
            display_id, message.id, ref("proposal", proposal),
            _language_text(language, "تأكيد الحجز", "Confirm booking"),
        )
    if rendered.confirmation_proposal is not None:
        proposal = rendered.confirmation_proposal
        if proposal.confirmation_message_id is not None:
            return
        message = _outbound_message(
            db,
            workspace=workspace,
            conversation=conversation,
            inbound=inbound,
            now=now,
            content=rendered.text,
            metadata={
                "source": "agent_v3_test_sink",
                "booking_confirmation": {
                    "proposal_ref": ref("proposal", proposal),
                    "fingerprint": proposal.fingerprint,
                },
            },
        )
        proposal.confirmation_message_id = message.id
        db.flush()


def _matching_availability(action, requests):
    if action.name != "plan_booking" or not requests:
        return False
    name, args, result = requests[-1]
    if name != "find_availability" or result["outcome"] != "ok":
        return False
    if not (result.get("data") or {}).get("exact_slot_available"):
        return False
    plan = action.arguments
    items = plan.get("service_items") or []
    # Multi-service (WP-MULTI-SERVICE): the exact lookup grounds one of the
    # requested services; plan_booking rechecks every service together.
    matches = [item for item in items if item.get("service_ref") == args.get("service_ref")]
    if len(matches) != 1 or not isinstance(args.get("requested_time"), str):
        return False
    item = matches[0]
    return (
        all(args.get(k) == plan.get(k) for k in ("branch_ref", "requested_date", "requested_time"))
        and args.get("service_ref") == item.get("service_ref")
        and args.get("device_ref") == item.get("device_ref")
        and args.get("doctor_ref") == item.get("doctor_preference_ref")
    )


def _confirmation_action(event, inbound, requests, language):
    if not requests:
        return Call("execute_proposal", {
            "proposal_ref": event.button.proposal_ref,
            "approval_message_ref": ref("message", inbound),
        })
    if requests[0][2]["outcome"] == "ok":
        return Reply("{{booking_confirmed}}", (Claim("booking_confirmed", 0, "{{booking_confirmed}}"),))
    return Reply(_language_text(
        language,
        "تعذر تأكيد الحجز بهذا الزر. هل تريد مراجعة تفاصيل الحجز من جديد؟",
        "This button could not confirm the booking. Would you like to review fresh details?",
    ))


def run_turn(db, *, workspace_id, conversation_id, inbound_id, now, model: Gateway, sink: TestSink,
             confirmation: TrustedConfirmation | None = None):
    if confirmation is not None and (
        type(confirmation) is not TrustedConfirmation
        or type(confirmation.button) is not ConfirmationButton
        or confirmation.inbound_id != inbound_id
    ):
        raise ValueError("Invalid isolated confirmation event")
    if type(sink) is not TestSink or now.utcoffset() is None:
        raise ValueError("Isolated test sink and aware timestamp required")
    if type(model) is FakeModel:
        pass
    elif type(model) is MuseGateway:
        model.assert_isolated_eval_environment()
    else:
        raise ValueError("Only FakeModel or the guarded MuseGateway is supported")
    if db.new or db.dirty or db.deleted:
        raise ValueError("Persist inputs first")
    started = monotonic()
    key = int.from_bytes(conversation_id.bytes[:8], "big", signed=True)
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": key}):
        db.rollback()
        return "busy"
    scope = dict(workspace_id=workspace_id, conversation_id=conversation_id)
    if db.scalar(select(Run.id).filter_by(**scope, inbound_id=inbound_id)):
        db.rollback()
        return "duplicate"
    query = (
        select(Conversation)
        .filter_by(workspace_id=workspace_id, id=conversation_id)
        .execution_options(populate_existing=True)
    )
    c = db.scalars(query).one()
    inbound = db.scalars(
        select(Message)
        .filter_by(
            **scope,
            id=inbound_id,
            sender_type="patient",
            direction="inbound",
            delivery_status="received",
        )
        .execution_options(populate_existing=True)
    ).one()
    workspace = db.scalars(
        select(Workspace).filter_by(id=workspace_id, is_active=True, is_demo=True)
    ).one()
    if (
        c.agent_processing_token
        and c.agent_processing_lease_expires_at
        and c.agent_processing_lease_expires_at > now
    ):
        db.rollback()
        return "busy"
    epoch = c.ownership_changed_at
    identity = c.patient_id

    calls = []
    requests = []
    button = None
    output = None
    outcome = "suppressed"
    patient = None
    context = None

    def authorized(*, write=False):
        return owns_turn(db, workspace_id, conversation_id, identity, epoch, inbound, now, write=write)

    def check(*, write=False):
        if not authorized(write=write):
            raise OwnershipLost

    recovery = {"failed", "blocked", "not_supported", "step_limit"}
    if authorized():
        try:
            with db.begin_nested():
                context, patient, active, expired = build(db, c, inbound, now)
                gate = Gate(db, workspace, c, patient, now, inbound=inbound, confirmation=confirmation)
                saved_availability = False
                for _ in range(MAX_STEPS):
                    check()
                    action = (
                        _confirmation_action(confirmation, inbound, requests, patient.preferred_language)
                        if confirmation is not None
                        else model.step(deepcopy(context), deepcopy([r for _, _, r in requests]))
                    )
                    check()
                    if isinstance(action, Reply):
                        rendered = render_reply(
                            action,
                            requests,
                            db,
                            workspace=workspace,
                            conversation=c,
                            patient=patient,
                            inbound=inbound,
                            now=now,
                        )
                        if rendered is None and confirmation is not None:
                            raise GroundingRejected
                        if rendered is None:
                            calls.append(
                                dict(
                                    name="grounding_regeneration",
                                    result="attempted",
                                    reason=GROUNDING_REJECTION_REASON,
                                )
                            )
                            retry_context = deepcopy(context)
                            retry_context["grounding_rejection_reason"] = GROUNDING_REJECTION_REASON
                            check()
                            try:
                                regenerated = model.step(
                                    retry_context,
                                    deepcopy([r for _, _, r in requests]),
                                )
                            except Exception as exc:
                                raise GroundingRejected from exc
                            check()
                            if not isinstance(regenerated, Reply):
                                raise GroundingRejected
                            action = regenerated
                            rendered = render_reply(
                                action,
                                requests,
                                db,
                                workspace=workspace,
                                conversation=c,
                                patient=patient,
                                inbound=inbound,
                                now=now,
                            )
                            if rendered is None:
                                raise GroundingRejected
                        check(write=True)
                        if action.update is not None:
                            if not isinstance(action.update, Update):
                                raise ValueError("invalid task update")
                            apply_update(db, c, action.update, active, requests, now)
                        if rendered.suppress:
                            outcome = "suppressed"
                            output = None
                        else:
                            button = _record_rendered_reply(
                                db,
                                workspace=workspace,
                                conversation=c,
                                inbound=inbound,
                                now=now,
                                rendered=rendered,
                                language=patient.preferred_language,
                            )
                            outcome = "ok"
                            output = rendered.text
                        break
                    if not isinstance(action, Call) or action.name not in CONTRACTS:
                        raise ValueError("unknown action")
                    contract = CONTRACTS[action.name]
                    calls.append(
                        dict(
                            name=action.name,
                            capabilities=contract["capability_ids"],
                            result="rejected",
                        )
                    )
                    call_start = monotonic()
                    # A direct request can reach planning before the first Reply.
                    # Persist only the immediately preceding, validated exact lookup.
                    if not saved_availability and _matching_availability(action, requests):
                        open_refs = [key for key, task in active.items() if task.status == "open"]
                        if len(open_refs) <= 1:
                            check(write=True)
                            update = Update(
                                source=len(requests) - 1,
                                task_ref=open_refs[0] if open_refs else None,
                            )
                            apply_update(db, c, update, active, requests, now)
                            db.flush()
                            saved_availability = True
                    check()
                    result = gate.execute(action)
                    # A successful self-handoff deliberately changes ownership under our lock.
                    if action.name != HANDOFF or result["outcome"] != "ok":
                        check()
                    calls[-1]["latency_ms"] = int((monotonic() - call_start) * 1000)
                    calls[-1]["evidence"] = summarize(action.name, result)
                    calls[-1]["result"] = result["outcome"]
                    requests.append((action.name, deepcopy(action.arguments), result))
                    if result["outcome"] == "not_supported":
                        outcome = "not_supported"
                        break
                    if result["outcome"] in {"failed", "blocked", "handoff_required"}:
                        outcome = "failed" if result["outcome"] == "failed" else "blocked"
                        break
                    if action.name == HANDOFF:
                        outcome = "handoff"
                        output = _language_text(context.get("language"), HANDOFF_AR, HANDOFF_EN)
                        break
                else:
                    outcome = "step_limit"
                if outcome == "ok":
                    # The reply lock is held through Run, sink delivery and commit.
                    check()
                if outcome in {"ok", "handoff"}:
                    for task in expired:
                        task.status = "expired"
        except Exception as exc:
            # begin_nested has rolled back. Never expose exception text or recover a stale turn.
            if isinstance(exc, OwnershipLost):
                outcome = "suppressed"
            elif isinstance(exc, GroundingRejected):
                outcome = "blocked"
            else:
                outcome = "failed"
            output = None
            for call in calls:
                if call["result"] == "ok" and call["name"] not in READ:
                    call["result"] = "rolled_back"

    if outcome in recovery and authorized(write=True):
        # A failed customer turn must never end silently. Create one bounded
        # reception handoff outside the failed savepoint, then send one holding reply.
        patient = patient or db.scalars(
            select(Patient).filter_by(workspace_id=workspace_id, id=identity)
        ).one()
        if outcome == "not_supported":
            category = "booking_exception"
            reason = "The requested operation is outside the enabled Agent V3 scope."
        elif outcome == "step_limit":
            category = "agent_uncertain"
            reason = "The agent reached its safe action limit before completing the request."
        elif outcome == "blocked":
            category = "agent_uncertain"
            reason = "The proposed reply did not pass the evidence and safety checks."
        else:
            category = "agent_uncertain"
            reason = "The agent could not complete the request safely."
        create_handoff(
            db,
            workspace_id=workspace_id,
            conversation=c,
            patient=patient,
            reason=reason,
            category=category,
            source="ai",
            commit=False,
            handoff_context={
                "failure_class": outcome,
                "inbound_message_id": str(inbound.id),
            },
        )
        output = _language_text(context.get("language") if context else patient.preferred_language, HOLD, HOLD_EN)

    elif outcome in recovery:
        outcome = "suppressed"
    db.add(
        Run(
            **scope,
            inbound_id=inbound_id,
            model=model.name,
            prompt_version=model.prompt_version,
            calls=calls,
            latency_ms=int((monotonic() - started) * 1000),
            outcome=outcome,
        )
    )
    db.flush()
    if output:
        sink.messages.append(output)
    try:
        db.commit()
    except Exception:
        if output:
            sink.messages.pop()
        raise
    if button is not None and outcome == "ok":
        sink.buttons.append(button)
    return outcome
