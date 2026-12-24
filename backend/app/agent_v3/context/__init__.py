import json
from hashlib import sha256

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased

from app.agent_v3.tasks import load_tasks
from app.models.appointment import Appointment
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
        message_ref=ref("message", quoted),
        text=(quoted.content or "").encode()[:512].decode(errors="ignore"),
        **outbound_link(quoted, {str(row.id): ref("appointment", row) for row in owned}),
    )


# The whole message list, our own replies included, as it is sent: JSON text inside a JSON
# request. A conversation of about 20 answered messages fits. Older ones are left out
# whole, and the model is told.
MESSAGE_BYTES = 12_288
MESSAGE_LIMIT = 64


def sent_bytes(item):
    # UTF-8 bytes bound byte-level tokens conservatively, including Arabic text.
    return len(json.dumps(json.dumps(item, ensure_ascii=False), ensure_ascii=False).encode())


def _start_of(item, budget):
    """The start of a message that is too long by itself. Line breaks and quotes take more room."""
    keys = sent_bytes({**item, "text": "…"})
    text = item["text"].encode()
    room = len(text) * (budget - keys) // (sent_bytes(item) - keys) - len("…".encode())
    return text[:room].decode(errors="ignore") + "…"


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
    zone = resolve_timezone(db.get(Workspace, c.workspace_id), None)
    messages = []
    awaiting = []
    left_out = len(rows) > MESSAGE_LIMIT
    for m in [inbound, *rows[:MESSAGE_LIMIT]]:
        # The clinic's own clock, as in context.now. Some conversations last for months.
        sent_at = m.created_at.astimezone(zone).strftime("%Y-%m-%dT%H:%M")
        item = dict(direction=m.direction, text=m.content or "", sent_at=sent_at)
        if m is inbound:
            # A tool call may name this message as the request, and no older one.
            item["message_ref"] = ref("message", m)
        if sent_bytes(item) > budget:
            left_out = True
            if messages:
                break
            item["text"] = _start_of(item, budget)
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
            language=patient.preferred_language,
            messages=messages[::-1],
            earlier_messages_left_out=left_out,
            tasks=goals,
            awaiting=awaiting,
            reply_to=_reply_to(db, c, inbound),
        ),
        patient,
        active,
        expired,
    )
