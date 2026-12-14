"""Synchronous W1 boundary. Caller provides a dedicated session and persisted inbound."""

from copy import deepcopy
from time import monotonic

from sqlalchemy import select, text

from app.agent_v3.context import build
from app.agent_v3.model_gateway import PROMPT_VERSION, Call, FakeModel, Gateway, Reply
from app.agent_v3.records import Run, summarize
from app.agent_v3.reply import TestSink, eligible, grounded
from app.agent_v3.tasks import Update, apply_update
from app.agent_v3.tools.registry import CONTRACTS, HANDOFF, Gate
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.services.handoffs import create_handoff

MAX_STEPS = 8
HOLD = "لحظة من فضلك، محتاج أتأكد من التفاصيل."
HOLD_EN = "One moment please; I need the team to verify the details."
HANDOFF_AR = "تمام، هيتواصل مع حضرتك أحد أفراد فريقنا لمتابعة طلبك."
HANDOFF_EN = "A member of our team will follow up with you shortly."


def _language_text(language, arabic, english):
    return english if language == "en" else arabic


def run_turn(db, *, workspace_id, conversation_id, inbound_id, now, model: Gateway, sink: TestSink):
    if type(sink) is not TestSink or type(model) is not FakeModel or now.utcoffset() is None:
        raise ValueError("Isolated fake turns only")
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

    def active_patient():
        return (
            db.scalar(
                select(Patient.id).filter_by(
                    workspace_id=workspace_id, id=identity, status="active"
                )
            )
            is not None
        )

    calls = []
    requests = []
    output = None
    outcome = "suppressed"
    patient = None
    handoff_completed = False

    def lock():
        current = db.scalars(query.with_for_update()).one()
        return (
            eligible(current, epoch, inbound, now)
            and current.patient_id == identity
            and active_patient()
            and not (
                current.agent_processing_token
                and current.agent_processing_lease_expires_at
                and current.agent_processing_lease_expires_at > now
            )
        )

    if eligible(c, epoch, inbound, now) and active_patient():
        try:
            with db.begin_nested():
                context, patient, active, expired = build(db, c, inbound, now)
                gate = Gate(db, workspace, c, patient, now)
                for _ in range(MAX_STEPS):
                    action = model.step(deepcopy(context), deepcopy([r for _, _, r in requests]))
                    if isinstance(action, Reply):
                        if not grounded(action, requests):
                            outcome = "blocked"
                            break
                        if not lock():
                            break
                        if action.update is not None:
                            if not isinstance(action.update, Update):
                                raise ValueError("invalid task")
                            if action.update.source not in action.facts:
                                raise ValueError("task must reference a grounded result")
                            apply_update(db, c, action.update, active, requests, now)
                        outcome = "ok"
                        output = action.text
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
                    if action.name == HANDOFF and not lock():
                        break
                    call_start = monotonic()
                    result = gate.execute(action)
                    calls[-1]["latency_ms"] = int((monotonic() - call_start) * 1000)
                    calls[-1]["evidence"] = summarize(action.name, result)
                    calls[-1]["result"] = result["outcome"]
                    requests.append((action.name, deepcopy(action.arguments), result))
                    if result["outcome"] == "not_supported":
                        outcome = "not_supported"
                        break
                    if action.name == HANDOFF:
                        outcome = "handoff"
                        output = _language_text(context.get("language"), HANDOFF_AR, HANDOFF_EN)
                        handoff_completed = True
                        break
                else:
                    outcome = "step_limit"
                if outcome in {"ok", "handoff"}:
                    for task in expired:
                        task.status = "expired"
        except Exception:
            # The savepoint discards all staged changes. Exception text may contain PII.
            outcome = "failed"
            output = None

    if outcome in {"failed", "blocked", "not_supported", "step_limit"} and lock():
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
        language = context.get("language") if "context" in locals() else patient.preferred_language
        output = _language_text(language, HOLD, HOLD_EN)
        handoff_completed = True

    if output and not handoff_completed and not lock():
        output = None
        outcome = "suppressed"
    db.add(
        Run(
            **scope,
            inbound_id=inbound_id,
            model="fake",
            prompt_version=PROMPT_VERSION,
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
    return outcome
