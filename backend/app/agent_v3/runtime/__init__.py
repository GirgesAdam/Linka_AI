"""Synchronous W2 boundary. Caller provides a dedicated session and persisted inbound."""

from copy import deepcopy
from datetime import timedelta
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
    OpenRouterGateway,
    Reply,
)
from app.agent_v3.records import Run, summarize
from app.agent_v3.reply import (
    SUNDAY_TOO,
    WEEKDAYS,
    ConfirmationButton,
    TestSink,
    TrustedConfirmation,
    handoff_facts,
    handoff_text,
    hold_text,
    render_reply,
    sent_with_handoff,
)
from app.agent_v3.tasks import Update, apply_update, valid_update
from app.agent_v3.tools.registry import (
    CONTRACTS,
    HANDOFF,
    READ,
    Gate,
    OwnershipLost,
    clock_text,
    inbound_fingerprint,
    owns_turn,
    patient_inbounds,
    waiting_booking_note,
)
from app.core.config import settings
from app.models.agent_v3_proposal import V3BookingProposalDisplay
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.services.booking import resolve_timezone
from app.services.handoffs import create_handoff

# A two-service booking with a named doctor takes about eight calls and a reply.
MAX_STEPS = 12
GROUNDING_REJECTION_REASON = (
    "The previous reply included an ungrounded value or a claim without a supporting "
    "current-turn tool result. Retry once using only typed claims and their exact "
    "backend placeholders; do not type digits, dates, times or currency in free text. "
    "If the evidence is missing, call the tool that returns it, or hand off."
)
# The same, when the model writes the numbers itself (BL-A34).
NUMBER_REJECTION_REASON = (
    "The previous reply was not sent: a number in it, or a claim, is not in a tool result of this turn. "
    "Correct it once. Write only numbers that these results hold, each beside the service or the day that it "
    "belongs to. If the evidence is missing, call the tool that returns it, say it without the number, or hand off."
)


# For reception. The tool's own summary is written for the model.
# Reception reads these reasons in the inbox (BL-A22).
_HANDOFF_REASONS = {
    code: ("booking_exception", reason)
    for code, reason in {
        "no_common_doctor": "مفيش دكتور واحد بيعمل كل الخدمات اللي العميل عايزها في زيارة واحدة.",
        "multi_service_cross_category": "العميل عايز في زيارة واحدة خدمات ما ينفعش تتحجز في ميعاد واحد.",
        "multi_service_currency_mismatch": "العميل عايز في زيارة واحدة خدمات أسعارها بعملات مختلفة.",
    }.items()
}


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
        return
    _record_reply_text(
        db, workspace=workspace, conversation=conversation, inbound=inbound, now=now, content=rendered.text
    )


def _said(context, now, zone):
    """What the customer wrote about the current request, the newest last. It lives as long as a task."""
    since = (now - timedelta(hours=settings.agent_v3_task_ttl_hours)).astimezone(zone).strftime("%Y-%m-%dT%H:%M")
    return [m["text"] for m in context["messages"] if m["direction"] == "inbound" and m["sent_at"] >= since]


def _record_reply_text(db, *, workspace, conversation, inbound, now, content):
    """Keep a reply as history, or the next turn shows the customer's words without our answer."""
    _outbound_message(
        db,
        workspace=workspace,
        conversation=conversation,
        inbound=inbound,
        now=now,
        content=content,
        metadata={"source": "agent_v3_test_sink"},
    )


def _verified_lookup(action, requests):
    """The exact lookup of this turn that grounds a plan: its index and resolved arguments.

    The lookup need not be the last call. The instructions ask for a quote between
    it and the plan, and the contract sends the time as the customer said it. The
    slot that the backend resolved is what has to match. plan_booking then checks
    every term again, and only the customer's button books.
    """
    if action.name != "plan_booking":
        return None
    index = next((i for i in range(len(requests) - 1, -1, -1) if requests[i][0] == "find_availability"), None)
    if index is None:
        return None
    _, args, result = requests[index]
    data = result.get("data") or {}
    slot = data.get("exact_slot")
    if result["outcome"] != "ok" or not data.get("exact_slot_available") or not slot:
        return None
    plan = action.arguments
    # Multi-service (WP-MULTI-SERVICE): the lookup grounds one of the requested
    # services. plan_booking rechecks every service together.
    items = [item for item in plan.get("service_items") or [] if item.get("service_ref") == args.get("service_ref")]
    if len(items) != 1:
        return None
    (item,) = items

    def same_choice(key, planned):
        # The plan may keep the looked-up choice, or name the one the lookup returned.
        looked_up = args.get(key)
        return planned == looked_up or (looked_up is None and planned == slot.get(key))

    if (
        args.get("branch_ref") != plan.get("branch_ref")
        or slot["local_date"] != plan.get("requested_date")
        or slot["local_start"] != clock_text(plan.get("requested_time"))
        or not same_choice("device_ref", item.get("device_ref"))
        or not same_choice("doctor_ref", item.get("doctor_preference_ref"))
    ):
        return None
    return index, {**args, "requested_date": slot["local_date"], "requested_time": slot["local_start"]}


def _save_reply_update(db, c, action, active, requests, now):
    """Remember the booking the model points at. Never lose a checked reply over it."""
    if action.update is None or action.proposal_ref is not None:
        # A displayed proposal already belongs to its saved task.
        return True
    if not isinstance(action.update, Update):
        raise ValueError("invalid task update")
    if not valid_update(action.update, active, requests):
        return False
    apply_update(db, c, action.update, active, requests, now)
    return True


# Why a press booked nothing. The customer pressed and must not guess (EX-05, BK-12).
_CHANGED = (
    "الحجز لسه ما اتأكدش، لأن في تفاصيل اتغيّرت من ساعة ما الزر ظهر.",
    "Nothing is booked yet, because some details changed since the button appeared.",
)
_TAKEN = (
    "الحجز ما اتأكدش، لأن الميعاد ده ما بقاش فاضي.",
    "Nothing is booked, because this time is no longer free.",
)
_NOT_BOOKED = {
    "button_retired_by_message": (
        "الحجز لسه ما اتأكدش، لأن الزر بيقف لما توصلنا رسالة بعده.",
        "Nothing is booked yet, because a button stops when we get a message after it.",
    ),
    "proposal_expired": (
        "الحجز لسه ما اتأكدش، لأن الزر ده وقته خلص.",
        "Nothing is booked yet, because the time of this button ran out.",
    ),
    "proposal_task_not_current": (
        "الحجز لسه ما اتأكدش، لأن الزر ده وقته خلص.",
        "Nothing is booked yet, because the time of this button ran out.",
    ),
    "proposal_not_latest": (
        "الحجز ما اتأكدش، لأن الزر ده لتفاصيل قديمة.",
        "Nothing is booked, because this button belongs to older details.",
    ),
    "price_or_duration_changed": _CHANGED,
    "package_coverage_changed": _CHANGED,
    "booking_resource_changed": _CHANGED,
    "slot_unavailable": _TAKEN,
    "slot_taken_concurrently": _TAKEN,
}
# What a new check says when the time itself is gone. Any other refusal keeps the first reason.
_NO_SLOT = {
    "exact_slot_unavailable", "no_availability", "multi_service_slot_unavailable", "named_doctor_unavailable",
}
_NOTHING_BOOKED = ("الحجز لسه ما اتأكدش.", "Nothing is booked yet.")
# TEXT-02: a press is renewed intent, so the same request is checked again and shown with a
# new button. The old one never works again. Any other refusal needs the customer's words.
_SHOW_AGAIN = {
    "button_retired_by_message", "proposal_expired", "price_or_duration_changed", "package_coverage_changed",
}


def _confirmation_action(event, inbound, requests, language, gate):
    if not requests:
        return Call("execute_proposal", {
            "proposal_ref": event.button.proposal_ref,
            "approval_message_ref": ref("message", inbound),
        })
    if requests[0][2]["outcome"] == "ok":
        return Reply("{{booking_confirmed}}", (Claim("booking_confirmed", 0, "{{booking_confirmed}}"),))
    code = (requests[0][2].get("error") or {}).get("code")
    if len(requests) == 1 and code in _SHOW_AGAIN:
        plan = gate.refreshed_plan(event.button.proposal_ref)
        if plan is not None:
            return Call("plan_booking", plan)
    reason = _language_text(language, *_NOT_BOOKED.get(code, _NOTHING_BOOKED))
    if len(requests) > 1:
        if requests[1][2]["outcome"] == "ok":
            again = _language_text(
                language, "دي التفاصيل من جديد، ومعاها زر جديد:", "Here are the details again, with a new button:"
            )
            return Reply(
                f"{reason} {again}\n{{{{proposal}}}}", proposal_ref=requests[1][2]["data"]["proposal"]["proposal_ref"]
            )
        if (requests[1][2].get("error") or {}).get("code") in _NO_SLOT:
            reason = _language_text(language, *_TAKEN)
    question = (
        ("ممكن نشوف مع حضرتك ميعاد تاني؟", "Shall we look for another time?")
        if reason in _TAKEN
        else ("ممكن نراجع مع حضرتك تفاصيل الحجز من جديد؟", "Would you like to review fresh details?")
    )
    return Reply(f"{reason} {_language_text(language, *question)}")


def _unanswered(db, c, inbound):
    """The customer's own words since our last message, for reception."""
    answered = set(
        db.scalars(
            select(Message.in_reply_to_message_id).where(
                Message.workspace_id == c.workspace_id,
                Message.conversation_id == c.id,
                Message.direction == "outbound",
                Message.in_reply_to_message_id.is_not(None),
            )
        )
    )
    rows = db.scalars(
        select(Message)
        .where(
            Message.workspace_id == c.workspace_id,
            Message.conversation_id == c.id,
            Message.created_at <= inbound.created_at,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(10)
    )
    words = []
    for row in rows:
        # A reply can leave after the next message arrived, so its time alone does not tell.
        if row.direction != "inbound" or row.id in answered:
            break
        words.append(" ".join((row.content or "").split()))
    asked = " / ".join(filter(None, reversed(words)))
    return f"رسالة العميل اللي ما اتردش عليها: «{asked[-500:]}»" if asked else None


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
    elif type(model) is OpenRouterGateway:
        model.assert_isolated_eval_environment()
    else:
        raise ValueError("Only FakeModel or the guarded OpenRouterGateway is supported")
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
    handoff_reason = None
    handoff_code = None
    patient = None
    context = None
    waiting = None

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
                waiting = waiting_booking_note(gate.waiting)
                context["unconfirmed_booking"] = gate.unconfirmed_booking()
                context["clinic_name"] = workspace.name
                context["catalog"] = gate.catalog_names()
                local = now.astimezone(resolve_timezone(workspace, None))
                context["now"] = dict(
                    local=local.strftime("%Y-%m-%dT%H:%M"),
                    timezone=str(local.tzinfo),
                    # From today on, each weekday twice. The model once worked a weekday out wrong, and
                    # read «الأربع» as another day while only the English name stood here. The Arabic names
                    # are the ones that customers use. Only Sunday has another one in a reply.
                    days=[
                        f"{WEEKDAYS['en'][day.weekday()]} {WEEKDAYS['ar'][day.weekday()]}"
                        f"{SUNDAY_TOO if day.weekday() == 6 else ''} {day.isoformat()}"
                        for day in (local.date() + timedelta(days=ahead) for ahead in range(14))
                    ],
                )
                saved_lookup = None
                regenerating = False
                for _ in range(MAX_STEPS):
                    check()
                    if confirmation is not None:
                        action = _confirmation_action(
                            confirmation, inbound, requests, patient.preferred_language, gate
                        )
                    else:
                        try:
                            action = model.step(deepcopy(context), deepcopy([r for _, _, r in requests]))
                        except Exception as exc:
                            if regenerating:
                                raise GroundingRejected from exc
                            raise
                    check()
                    if isinstance(action, Reply):
                        problems = []
                        rendered = render_reply(
                            action,
                            requests,
                            db,
                            workspace=workspace,
                            conversation=c,
                            patient=patient,
                            inbound=inbound,
                            now=now,
                            problems=problems,
                            said=_said(context, now, local.tzinfo),
                        )
                        if rendered is None:
                            if confirmation is not None or regenerating or model.form_corrected:
                                raise GroundingRejected
                            # One more try in this turn, unless the gateway used it (BL-A27): a corrected reply, or the call
                            # that supplies the missing evidence or the handoff.
                            regenerating = True
                            calls.append(
                                dict(
                                    name="grounding_regeneration",
                                    result="attempted",
                                    reason=" ".join([
                                        NUMBER_REJECTION_REASON
                                        if settings.agent_v3_model_writes_numbers
                                        else GROUNDING_REJECTION_REASON,
                                        *problems,
                                    ]),
                                )
                            )
                            context["grounding_rejection_reason"] = calls[-1]["reason"]
                            continue
                        check(write=True)
                        if not _save_reply_update(db, c, action, active, requests, now):
                            calls.append(dict(name="task_update", result="ignored"))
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
                    # Persist only a validated exact lookup of this turn that the plan matches.
                    lookup = _verified_lookup(action, requests)
                    if lookup is not None and lookup[0] != saved_lookup:
                        index, resolved = lookup
                        open_refs = [key for key, task in active.items() if task.status == "open"]
                        if len(open_refs) <= 1:
                            check(write=True)
                            update = Update(source=index, task_ref=open_refs[0] if open_refs else None)
                            checked = [*requests]
                            checked[index] = (requests[index][0], resolved, requests[index][2])
                            task = apply_update(db, c, update, active, checked, now)
                            db.flush()
                            active[ref("task", task)] = task
                            saved_lookup = index
                    check()
                    facts = []
                    if action.name == HANDOFF:
                        facts = handoff_facts(
                            action.arguments.get("answers"),
                            requests,
                            db,
                            workspace=workspace,
                            conversation=c,
                            patient=patient,
                            now=now,
                            category=action.arguments.get("category"),
                            shown=gate.waiting.terms if gate.waiting is not None else None,
                        )
                        gate.sent_with_handoff = sent_with_handoff(facts)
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
                        if result["outcome"] == "handoff_required":
                            handoff_code = (result.get("error") or {}).get("code")
                            handoff_reason = _HANDOFF_REASONS.get(
                                handoff_code,
                                ("agent_uncertain", "الإجابة موجودة في سيستم العيادة نفسه، ولينكا ما بتقدرش تقراه."),
                            )
                        break
                    if action.name == HANDOFF:
                        outcome = "handoff"
                        output = handoff_text(
                            context.get("language"),
                            result["data"]["category"],
                            gate.has_upcoming_appointment,
                            unconfirmed_booking=waiting is not None,
                            facts=[text for _kind, text in facts],
                        )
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
            reason = "العميل طلب حاجة المساعد الذكي ما بيعملهاش."
        elif outcome == "step_limit":
            category = "agent_uncertain"
            reason = "المساعد الذكي وصل لآخر عدد خطوات مسموح بيه قبل ما يكمّل طلب العميل."
        elif handoff_reason is not None:
            category, reason = handoff_reason
        elif outcome == "blocked":
            category = "agent_uncertain"
            reason = "المساعد الذكي كتب رد ما عدّاش مراجعة المعلومات، فالرد ما اتبعتش للعميل."
        else:
            category = "agent_uncertain"
            reason = "حصلت مشكلة عند المساعد الذكي، وما قدرش يكمّل طلب العميل."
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
                "summaries": [*filter(None, [_unanswered(db, c, inbound), waiting])],
            },
        )
        output = hold_text(
            context.get("language") if context else patient.preferred_language,
            unconfirmed_booking=waiting is not None,
            code=handoff_code,
        )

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
        if outcome != "ok":  # The handoff or holding text. An ok reply is already recorded.
            _record_reply_text(db, workspace=workspace, conversation=c, inbound=inbound, now=now, content=output)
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
