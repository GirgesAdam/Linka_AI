from hashlib import sha256

from sqlalchemy import select

from app.agent_v3.tasks import load_tasks
from app.models.appointment import Appointment
from app.models.message import Message
from app.models.patient import Patient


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


# Room for our own replies too. One displayed proposal in Arabic takes about 1,000 bytes.
MESSAGE_BYTES = 6144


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
    # UTF-8 bytes bound byte-level tokens conservatively, including Arabic text.
    scope = (
        Message.workspace_id == c.workspace_id,
        Message.conversation_id == c.id,
        Message.created_at <= inbound.created_at,
    )
    rows = db.scalars(
        select(Message)
        .where(
            *scope,
            Message.direction.in_(("inbound", "outbound")),
            Message.delivery_status.in_(("received", "sent", "delivered", "read")),
            Message.id != inbound.id,
        )
        # Newest first. With equal timestamps a reply is newer than the message it answers.
        .order_by(Message.created_at.desc(), Message.direction.desc(), Message.id.desc())
        .limit(32)
    )
    messages = []
    awaiting = []
    for m in [inbound, *rows]:
        content = (m.content or "").encode()[: max(0, budget - 12)]
        if budget <= 12:
            break
        budget -= len(content) + 12
        item = dict(direction=m.direction, text=content.decode(errors="ignore"), message_ref=ref("message", m), created_at=m.created_at.isoformat())
        messages.append(item)
        if (
            m.direction == "outbound"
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
            tasks=goals,
            awaiting=awaiting,
            reply_to=_reply_to(db, c, inbound),
        ),
        patient,
        active,
        expired,
    )
