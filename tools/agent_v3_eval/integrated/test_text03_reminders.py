"""TEXT-03: replies to reminders and requests after a booking.

I18-T07, I18-T09, I18-T10, I18-T33, I18-T35 and T54 (BL I18.3). FakeModel
scripts the wording. Linking a live WhatsApp reply to its original message
belongs to the deferred live channel, so the link is persisted here directly.
"""

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, Reply
from app.agent_v3.tasks import Task, Update
from app.models.conversation import Conversation
from app.models.message import Message
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE,
    PRICE_TEMPLATE,
    _appointment_count,
    _booking_plan_call,
    _booking_task,
    _display_booking_proposal,
    _latest_booking_proposal,
    availability,
    financial_rows,
)
from tools.agent_v3_eval.integrated.test_wp13_behavior import (
    OK,
    _appointment,
    _confirm,
    _other_patient,
)

CONTEXT = Call("get_customer_context", {})


def remind(h, appointment, *, name="appointment_reminder_6h", status="delivered", minutes_ago=30, **meta):
    """A reminder exactly as the automation engine stores it."""
    row = Message(
        workspace_id=h.c.workspace_id,
        conversation_id=h.c.id,
        sender_type="system",
        direction="outbound",
        message_type="template",
        content="تذكير بموعدك بكرة.",
        delivery_status=status,
        metadata_json={
            "source": "automation_engine",
            "appointment_id": str(appointment.id),
            "whatsapp_template": {"name": name, "language_code": "ar"},
            **meta,
        },
        created_at=h.now - timedelta(minutes=minutes_ago),
    )
    h.db.add(row)
    h.db.commit()
    return row


@pytest.fixture
def reminded(booking_chat):
    h = booking_chat
    patient = _other_patient(h, "Reminded")
    h.c.patient_id = patient.id
    h.db.commit()
    h.appointment = _appointment(h, start_at=h.now + timedelta(days=1))
    h.reminder = remind(h, h.appointment)
    return h


def reply_to(h, message, customer, *steps):
    """Send a customer message that quotes an earlier outbound message."""
    original = h.replay

    def linked(model):
        h.inbound.in_reply_to_message_id = message.id
        h.db.commit()
        return original(model)

    h.replay = linked
    try:
        return h.send(customer, *steps)
    finally:
        h.replay = original


def reminders(h):
    return gate(h).execute(CONTEXT)["data"]["recent_outbound_messages"]


def test_context_lists_sent_reminders_with_their_appointment(reminded):
    h = reminded
    assert reminders(h) == [
        {
            "template_name": "appointment_reminder_6h",
            "sent_at": h.reminder.created_at.isoformat(),
            "linked_ref": ref("appointment", h.appointment),
        }
    ]


@pytest.mark.parametrize("status", ["queued", "failed", "cancelled"])
def test_unsent_reminders_are_not_context(reminded, status):
    h = reminded
    h.reminder.delivery_status = status
    h.db.commit()
    assert reminders(h) == []


def test_reminder_link_never_exposes_another_customer(reminded):
    h = reminded
    other = _other_patient(h, "Someone else")
    foreign = _appointment(h, start_at=h.now + timedelta(days=1, hours=3), patient_id=other.id)
    message = remind(h, foreign, minutes_ago=5)
    assert [row["linked_ref"] for row in reminders(h)] == [None, ref("appointment", h.appointment)]
    assert reply_to(h, message, "تمام", OK) == "ok"
    assert h.model.contexts[0]["reply_to"]["linked_ref"] is None


def test_quoted_reminder_identifies_its_message_and_appointment(reminded):
    h = reminded
    assert reply_to(h, h.reminder, "أكد حضوري", _confirm(h, ref("appointment", h.appointment)), OK) == "ok"
    assert h.model.contexts[0]["reply_to"] == {
        # The same time finds it in context.messages. Only the current message has a reference.
        "sent_at": f"{h.reminder.created_at.astimezone(ZoneInfo('Africa/Cairo')):%Y-%m-%dT%H:%M}",
        "text": "تذكير بموعدك بكرة.",
        "template_name": "appointment_reminder_6h",
        "linked_ref": ref("appointment", h.appointment),
    }
    h.db.refresh(h.appointment)
    assert h.appointment.status == "confirmed"


def test_other_question_on_a_reminder_does_not_confirm_attendance(reminded):
    # I18-T07
    h = reminded
    answer = Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))
    assert reply_to(h, h.reminder, "هو الليزر بكام؟", h.quote, answer) == "ok"
    assert h.sink.messages[-1] == PRICE
    h.db.refresh(h.appointment)
    assert h.appointment.status == "pending"


def test_unquoted_reply_uses_the_only_recent_reminder(reminded):
    # I18-T09
    h = reminded

    def confirm_linked(ctx, results):
        assert ctx["reply_to"] is None
        (reminder,) = results[0]["data"]["recent_outbound_messages"]
        return _confirm(h, reminder["linked_ref"])(ctx, results)

    assert h.send("هاجي إن شاء الله", CONTEXT, confirm_linked, OK) == "ok"
    h.db.refresh(h.appointment)
    assert h.appointment.status == "confirmed"


def test_several_active_reminders_are_ambiguous_without_a_quote(reminded):
    # I18-T09 and I18-T35
    h = reminded
    second = _appointment(h, start_at=h.now + timedelta(days=1, hours=3))
    remind(h, second, minutes_ago=10)

    def ask(ctx, results):
        assert ctx["reply_to"] is None
        links = [row["linked_ref"] for row in results[0]["data"]["recent_outbound_messages"]]
        assert links == [ref("appointment", second), ref("appointment", h.appointment)]
        return Reply("تقصد أنهي موعد فيهم؟")

    assert h.send("تمام", CONTEXT, ask) == "ok"
    for appointment in (h.appointment, second):
        h.db.refresh(appointment)
        assert appointment.status == "pending"

    # Quoting one of them settles it and leaves the other untouched.
    def confirm_quoted(ctx, results):
        return _confirm(h, ctx["reply_to"]["linked_ref"])(ctx, results)

    assert reply_to(h, h.reminder, "ده", confirm_quoted, OK) == "ok"
    h.db.refresh(h.appointment)
    h.db.refresh(second)
    assert (h.appointment.status, second.status) == ("confirmed", "pending")


def test_confirmation_and_new_question_are_both_handled(reminded):
    # I18-T10
    h = reminded
    answer = Reply("تم تأكيد حضورك. الجلسة بـ{{price}}", (Claim("price", 1, "{{price}}"),))
    assert (
        reply_to(
            h, h.reminder, "أكد حضوري، وبكام الليزر؟",
            _confirm(h, ref("appointment", h.appointment)), h.quote, answer,
        )
        == "ok"
    )
    assert [call["result"] for call in h.run.calls] == ["ok", "ok"]
    assert "1500" in h.sink.messages[-1]
    h.db.refresh(h.appointment)
    assert h.appointment.status == "confirmed"


def test_late_reply_to_a_retired_template_is_history_only(reminded):
    # I18-T33: the stored name is enough. No template definition is looked up or sent.
    h = reminded
    old = remind(h, h.appointment, name="retired_reminder_v0", minutes_ago=60 * 24 * 20)
    before = h.db.scalars(select(Message.id).filter_by(conversation_id=h.c.id, message_type="template")).all()
    assert reply_to(h, old, "معلش اتأخرت في الرد", OK) == "ok"
    assert h.model.contexts[0]["reply_to"]["template_name"] == "retired_reminder_v0"
    after = h.db.scalars(select(Message.id).filter_by(conversation_id=h.c.id, message_type="template")).all()
    assert sorted(after) == sorted(before)


def test_quoted_text_is_bounded(reminded):
    h = reminded
    h.reminder.content = "ت" * 5000
    h.db.commit()
    assert reply_to(h, h.reminder, "تمام", OK) == "ok"
    assert len(h.model.contexts[0]["reply_to"]["text"].encode()) <= 512


def test_quoted_message_from_another_conversation_is_ignored(reminded):
    h = reminded
    other = Conversation(
        workspace_id=h.c.workspace_id,
        patient_id=_other_patient(h, "Someone else").id,
        channel="whatsapp",
        started_at=h.now,
        ownership_changed_at=h.now,
    )
    h.db.add(other)
    h.db.flush()
    h.reminder.conversation_id = other.id
    h.db.commit()
    assert reply_to(h, h.reminder, "تمام", OK) == "ok"
    assert h.model.contexts[0]["reply_to"] is None
    assert reminders(h) == []


def test_thanks_then_new_request_after_a_booking(booking_chat):
    # T54
    h = booking_chat
    before, money = _appointment_count(h), financial_rows(h.db)
    first_task = _booking_task(h)
    first = _display_booking_proposal(h)
    assert h.click() == "ok"
    h.db.refresh(first_task)
    assert first_task.status == "completed"

    assert h.send("شكرًا", Reply("العفو.")) == "ok"
    assert h.model.contexts[0]["tasks"] == []
    assert _appointment_count(h) == before + 1

    # The new request opens its own task and gets a real answer.
    assert (
        h.send(
            "عايزة كمان جلسة الخميس الساعة ٥ العصر",
            availability(h, "17:00"),
            Reply("الموعد متاح.", update=Update(source=0)),
        )
        == "ok"
    )
    tasks = h.db.scalars(select(Task).filter_by(conversation_id=h.c.id)).all()
    assert sorted(task.status for task in tasks) == ["completed", "open"]

    plan = _booking_plan_call(h)
    plan.arguments["requested_time"] = "17:00"

    def show(ctx, results):
        assert results[0]["outcome"] == "ok"
        return Reply("{{proposal}}", proposal_ref=ref("proposal", _latest_booking_proposal(h)))

    assert h.send("جهزيلي التفاصيل", plan, show) == "ok"
    assert h.click() == "ok"
    assert _appointment_count(h) == before + 2

    # Pressing the first button again returns the first booking, not a third one.
    assert h.click(h.sink.buttons[0]) == "suppressed"
    assert _appointment_count(h) == before + 2
    h.db.refresh(first)
    assert first.status == "executed"
    assert financial_rows(h.db) == money
