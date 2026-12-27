import json
from bisect import bisect_right
from hashlib import sha256

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased

from app.agent_v3.tasks import load_tasks
from app.models.appointment import Appointment
from app.models.handoff_event import HandoffEvent
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.services.booking import resolve_timezone


def ref(kind, row):
    return kind + "_" + sha256(row.id.bytes).hexdigest()[:16]


def outbound_link(message, appointment_refs):
    """Template name and appointment stored with a sent message (BL I18.3).

    Both are history. The name is never looked up as a current template, and an
    appointment is linked only when it belongs to this customer.
    """
    metadata = message.metadata_json or {}
    template = metadata.get("whatsapp_template")
    name = template.get("name") if isinstance(template, dict) else None
    return dict(
        template_name=str(name)[:120] if name else None,
        linked_ref=appointment_refs.get(str(metadata.get("appointment_id"))),
    )


# How a contact without a name is labelled (services/channels.py, services/historical_import.py).
_NO_NAME = "عميل"


def customer_name(patient):
    """How the customer's name starts, for the form of address (BL-A26). None when none is saved.

    Two words, because the first one alone can be a title («المهندس كريم») or half a name
    («نور الدين»). A word without letters is left out: a contact without a name is saved
    under a phone number. Digits inside a word stay, because Franco writes 7assan. Whose name
    it is belongs to the model (CORE-02).
    """
    if (patient.first_name or "").split()[:1] == [_NO_NAME]:
        return None

    def words(value):
        return [word[:40] for word in (value or "").split() if any(sign.isalpha() for sign in word)][:2]

    name = words(patient.first_name)
    # «د.» or "El" alone: the import cut the name after it.
    if not any(sum(sign.isalnum() for sign in word) > 2 for word in name):
        name = (name + words(patient.last_name))[:2]
    return " ".join(name) or None


def _zone(db, c):
    return resolve_timezone(db.get(Workspace, c.workspace_id), None)


def _local(message, zone):
    return message.created_at.astimezone(zone).strftime("%Y-%m-%dT%H:%M")


def _author(message):
    """Reception's own message says so. A campaign is saved under a staff member and is not one."""
    written = message.sender_type == "staff" and (message.metadata_json or {}).get("source") != "crm_cohort_campaign"
    return {"from": "reception"} if written else {}


def _reply_to(db, c, inbound):
    """The outbound message this customer message quotes, when the channel says so."""
    if inbound.in_reply_to_message_id is None:
        return None
    quoted = db.scalar(
        select(Message).where(
            Message.id == inbound.in_reply_to_message_id,
            Message.workspace_id == c.workspace_id,
            Message.conversation_id == c.id,
            Message.direction == "outbound",
        )
    )
    if quoted is None:
        return None
    owned = db.execute(
        select(Appointment.id).where(
            Appointment.workspace_id == c.workspace_id, Appointment.patient_id == c.patient_id
        )
    )
    return dict(
        sent_at=_local(quoted, _zone(db, c)),
        text=(quoted.content or "").encode()[:512].decode(errors="ignore"),
        **_author(quoted),
        **outbound_link(quoted, {str(row.id): ref("appointment", row) for row in owned}),
    )


def _closed_request(db, c, inbound, zone):
    """The last request that was closed before this message (HF-13, BL-A30), or None.

    Without it the model reads its own old handoff line as open and hands the same thing over
    again. It gets the words of the Agent's own handoff. What staff wrote is private: the
    note when they closed it, a request of their own, and a reason that they added to this one.
    """
    closed = db.scalars(
        select(HandoffRequest)
        .where(
            HandoffRequest.workspace_id == c.workspace_id,
            HandoffRequest.conversation_id == c.id,
            HandoffRequest.status == "resolved",
            HandoffRequest.resolved_at <= inbound.created_at,
        )
        .order_by(HandoffRequest.resolved_at.desc(), HandoffRequest.id.desc())
        .limit(1)
    ).first()
    if closed is None:
        return None
    opened = db.scalar(
        select(HandoffEvent.metadata_json).where(
            HandoffEvent.workspace_id == c.workspace_id,
            HandoffEvent.handoff_request_id == closed.id,
            HandoffEvent.event_type == "created",
            HandoffEvent.actor_type == "ai",
        )
    )
    returned = (closed.context_json or {}).get("returned_after_silence")
    reason = (opened or {}).get("reason")
    if not reason and not returned:
        return None  # Without what it was about, "finished" could be read as any request.
    return dict(
        category=closed.category,
        reason=reason[:500] if reason else None,
        closed_at=closed.resolved_at.astimezone(zone).strftime("%Y-%m-%dT%H:%M"),
        # BL-A30: nobody closed it. The conversation came back by itself after a long silence.
        finished=not returned,
        answered=not returned or returned["answered"],
    )


# The whole message list, our own replies included, as it is sent: JSON text inside a JSON
# request. A conversation of about 20 answered messages fits. Older ones are left out
# whole, and the model is told.
MESSAGE_BYTES = 12_288
MESSAGE_LIMIT = 64
_SMALLEST_CUT = 512


def sent_bytes(item):
    # UTF-8 bytes bound byte-level tokens conservatively, including Arabic text.
    return len(json.dumps(json.dumps(item, ensure_ascii=False), ensure_ascii=False).encode())


def _start_of(item, budget):
    """The longest start of a message that fits, marked as cut."""
    fits = bisect_right(
        range(len(item["text"])), budget, key=lambda length: sent_bytes({**item, "text": item["text"][:length], "cut": True})
    )
    return {**item, "text": item["text"][: max(0, fits - 1)], "cut": True}


def build(db, c, inbound, now, budget=MESSAGE_BYTES):
    patient = db.scalars(
        select(Patient).where(Patient.id == c.patient_id, Patient.workspace_id == c.workspace_id)
    ).one()
    tasks, expired = load_tasks(db, c, now)
    active = {ref("task", t): t for t in tasks if t.status != "expired" and t not in expired}
    goals = [
        dict(
            task_ref=k, goal=t.goal, status=t.status, entities=t.entities, constraints=t.constraints
        )
        for k, t in active.items()
    ]
    goals.extend(
        [dict(goal=t.goal, status="expired") for t in tasks if t not in active.values()][:3]
    )
    scope = (
        Message.workspace_id == c.workspace_id,
        Message.conversation_id == c.id,
        Message.created_at <= inbound.created_at,
    )
    # Our reply to an earlier message may be sent after this message arrived.
    asked = aliased(Message)
    sent = (
        Message.workspace_id == c.workspace_id,
        Message.conversation_id == c.id,
        Message.direction == "outbound",
        Message.created_at <= now,
        Message.in_reply_to_message_id.in_(
            select(asked.id).where(
                asked.workspace_id == c.workspace_id,
                asked.conversation_id == c.id,
                asked.created_at <= inbound.created_at,
            )
        ),
    )
    rows = db.scalars(
        select(Message)
        .where(
            or_(and_(*scope), and_(*sent)),
            Message.direction.in_(("inbound", "outbound")),
            Message.delivery_status.in_(("received", "sent", "delivered", "read")),
            Message.id != inbound.id,
        )
        # Newest first. With equal timestamps a reply is newer than the message it answers.
        .order_by(Message.created_at.desc(), Message.direction.desc(), Message.id.desc())
        .limit(MESSAGE_LIMIT + 1)
    ).all()
    zone = _zone(db, c)
    messages = []
    awaiting = []
    left_out = len(rows) > MESSAGE_LIMIT
    for m in [inbound, *rows[:MESSAGE_LIMIT]]:
        # The clinic's own clock, as in context.now. Some conversations last for months.
        item = dict(direction=m.direction, text=m.content or "", sent_at=_local(m, zone))
        if m is inbound:
            # A tool call may name this message as the request, and no older one.
            item["message_ref"] = ref("message", m)
        item.update(_author(m))
        if sent_bytes(item) > budget:
            # The message being answered, and what it answers, are never lost whole.
            if len(messages) > 1 or budget < _SMALLEST_CUT:
                left_out = True
                break
            item = _start_of(item, budget)
        budget -= sent_bytes(item)
        messages.append(item)
        if (
            m.direction == "outbound"
            and m.created_at <= inbound.created_at
            and m.metadata_json.get("awaiting_reply")
            and not db.scalar(
                select(Message.id)
                .where(
                    *scope,
                    Message.direction == "inbound",
                    Message.in_reply_to_message_id == m.id,
                    Message.id != inbound.id,
                )
                .limit(1)
            )
        ):
            awaiting.append(item)
    return (
        dict(
            customer=ref("patient", patient),
            customer_name=customer_name(patient),
            language=patient.preferred_language,
            messages=messages[::-1],
            earlier_messages_left_out=left_out,
            tasks=goals,
            awaiting=awaiting,
            reply_to=_reply_to(db, c, inbound),
            closed_request=_closed_request(db, c, inbound, zone),
        ),
        patient,
        active,
        expired,
    )
