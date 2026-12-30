"""What the model sees of a long conversation, and what an old message can never do.

FakeModel scripts the answers. These tests prove what the backend shows the model
and refuses. They do not prove how the model uses a longer history.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from app.agent_v3.context import MESSAGE_BYTES, MESSAGE_LIMIT, ref, sent_bytes
from app.agent_v3.model_gateway import Reply
from app.models.message import Message

from tools.agent_v3_eval.integrated.test_w1 import (
    _appointment_count,
    _booking_task,
    _display_booking_proposal,
    _execute_call,
    _reply_to_execution,
)

OK = Reply("تحت أمر حضرتك.")


def seen_after(chat, text):
    """Send one more message and return the context that the model got."""
    seen = {}

    def look(ctx, results):
        seen.update(ctx)
        return OK

    assert chat.send(text, look) == "ok"
    return seen


def earlier(chat, content, minutes, direction="inbound"):
    chat.db.add(
        Message(
            workspace_id=chat.c.workspace_id,
            conversation_id=chat.c.id,
            sender_type="patient" if direction == "inbound" else "ai",
            direction=direction,
            delivery_status="received" if direction == "inbound" else "sent",
            content=content,
            created_at=chat.now - timedelta(minutes=minutes),
            metadata_json={"source": "agent_v3_test_sink"},
        )
    )


def test_the_first_words_of_a_twenty_message_conversation_are_still_there(chat):
    first = "أنا اسمي نورا وبفضّل فرع مدينة نصر بعد الضهر"
    assert chat.send(first, OK) == "ok"
    for number in range(19):
        assert chat.send(f"سؤال تاني عن الجلسة والمكان والتحضير {number}", OK) == "ok"
    seen = seen_after(chat, "تمام، نكمل الحجز")
    assert (seen["messages"][0]["direction"], seen["messages"][0]["text"]) == ("inbound", first)
    assert len(seen["messages"]) == 41 and seen["earlier_messages_left_out"] is False


def test_what_does_not_fit_is_left_out_whole_and_the_model_is_told(chat):
    long_reply = "تفاصيل طويلة عن الخدمة. " * 40
    for number in range(30):
        earlier(chat, f"{number} {long_reply}", number + 1, "outbound")
    chat.db.commit()
    seen = seen_after(chat, "أهلا")
    *older, current = seen["messages"]
    assert seen["earlier_messages_left_out"] is True and current["text"] == "أهلا"
    assert 1 < len(older) < 30 and all(message["text"].endswith(long_reply) for message in older)
    assert sum(map(sent_bytes, seen["messages"])) <= MESSAGE_BYTES


def test_many_short_messages_are_counted_too(chat):
    for number in range(MESSAGE_LIMIT + 5):
        earlier(chat, "؟", number + 1)
    chat.db.commit()
    seen = seen_after(chat, "أهلا")
    assert seen["earlier_messages_left_out"] is True and len(seen["messages"]) <= MESSAGE_LIMIT + 1


@pytest.mark.parametrize("text", ["\n" * 3_000 + "ا" * 6_000, "ا" * 6_000 + "\"" * 3_000, "كلام " * 3_000])
def test_a_very_long_message_is_cut_marked_and_still_answered(chat, text):
    seen = seen_after(chat, text)
    (current,) = seen["messages"]
    # Nothing older exists, so only this message is marked.
    assert current["cut"] is True and seen["earlier_messages_left_out"] is False
    assert text.startswith(current["text"]) and MESSAGE_BYTES - 10 < sent_bytes(current) <= MESSAGE_BYTES


def test_the_question_that_a_long_answer_belongs_to_is_not_lost(chat):
    earlier(chat, "أقدم رسالة", 9)
    question = "ممكن تفاصيل أكتر عن الحالة؟ " * 120
    earlier(chat, question, 5, "outbound")
    chat.db.commit()
    seen = seen_after(chat, "تفاصيل " * 600)
    asked, answered = seen["messages"]
    assert asked["cut"] is True and question.startswith(asked["text"]) and len(asked["text"]) > 100
    assert "cut" not in answered and seen["earlier_messages_left_out"] is True


def test_the_size_counts_the_text_as_the_request_carries_it():
    item = {"text": 'قالت "أيوه"\n'}
    request = json.dumps({"text": json.dumps(item, ensure_ascii=False)}, ensure_ascii=False)
    assert sent_bytes(item) == len(request.encode()) - len('{"text": }')


def test_every_message_carries_the_local_time_that_the_context_uses(chat):
    """An hour before midnight in UTC is already the next day in Cairo."""
    late = datetime(2026, 11, 13, 23, 30, tzinfo=UTC)
    earlier(chat, "ممكن أسأل؟", (chat.now - late).total_seconds() / 60)
    chat.db.commit()
    seen = seen_after(chat, "رجعت لحضرتك")
    assert [message["sent_at"] for message in seen["messages"]] == ["2026-11-14T01:30", seen["now"]["local"]]


def test_an_agreement_from_last_month_books_nothing(booking_chat):
    chat = booking_chat
    before = _appointment_count(chat)
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    assert chat.send("أيوه احجزيلي", Reply("فاضل التأكيد من الزر.")) == "ok"
    agreement = ref("message", chat.inbound)
    chat.now += timedelta(days=30)
    seen = {}

    def execute(ctx, results):
        seen.update(ctx)
        return _execute_call(chat, proposal, agreement)(ctx, results)

    assert chat.send("صباح الخير", execute, _reply_to_execution) == "ok"
    assert chat.run.calls[-1]["result"] == "conflict" and _appointment_count(chat) == before
    # The old words are shown, but only the current message can be named as a request.
    assert "أيوه احجزيلي" in [message["text"] for message in seen["messages"]]
    assert [message.get("message_ref") for message in seen["messages"] if "message_ref" in message] == [
        ref("message", chat.inbound)
    ]
    assert {task["status"] for task in seen["tasks"]} == {"expired"}
