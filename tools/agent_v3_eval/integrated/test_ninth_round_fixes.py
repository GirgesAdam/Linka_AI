"""What live run 52987306175 showed, with cases that are not its conversations.

A scripted provider or FakeModel writes the answers. So these tests prove what the backend shows the
model, reads, sends and refuses, and not how the model will understand it.
"""

from datetime import date

import pytest
from app.agent_v3.model_gateway import Reply
from app.agent_v3.reply import WEEKDAYS
from app.core.config import settings

from tools.agent_v3_eval.integrated.test_fifth_round_fixes import (
    THURSDAY,
    clock,
    from_to,
    looked,
)
from tools.agent_v3_eval.integrated.test_second_round_fixes import claims, day
from tools.agent_v3_eval.integrated.test_second_try import (  # noqa: F401
    PRICED,
    ask,
    called,
)
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import OK
from tools.agent_v3_eval.integrated.test_w1 import PRICE
from tools.agent_v3_eval.tests.test_model_gateway import response

SHOWN = Reply("المتاح:\n{{window}}", claims("window", 0))

# ------------------------------------------------------------- the weekday in the customer's language


def test_each_coming_day_has_the_name_that_the_clinic_uses_beside_the_english_one(chat):
    """A customer writes «الأربع», and an English list left the step from one name to the other to the model."""

    def look(ctx, results):
        for shown in ctx["now"]["days"]:
            english, arabic, *also, day_of = shown.split()
            weekday = date.fromisoformat(day_of).weekday()
            assert (english, arabic) == (WEEKDAYS["en"][weekday], WEEKDAYS["ar"][weekday])
            assert also == (["(الحد)"] if english == "Sunday" else [])
        return OK

    assert chat.send("صباح الخير", look) == "ok"


def test_a_customer_still_reads_one_name_for_sunday(booking_chat):
    """The second name is only for the model. Lists and booking details keep the name that they had."""
    h = booking_chat
    assert h.send("فاضية الحد؟", day(h, "2026-12-20"), SHOWN) == "ok"
    message = h.sink.messages[-1]
    assert "الأحد" in message and "الحد" not in message.replace("الأحد", "")
    assert h.send("طيب", Reply("تحبي نشوف يوم الأحد (الحد)؟")) == "ok"  # Copied from the list.
    assert h.sink.messages[-1] == "تحبي نشوف يوم الأحد؟"


# ------------------------------------------------------------- a range that ends before it starts


def backwards(start, end):
    return {"kind": "between", "start": start, "end": end}


@pytest.mark.parametrize(
    "asked",
    [backwards(clock(6), clock(8, "am")), backwards(clock(8), clock(6))],
    ids=["the wrong half of the day", "the two hours turned round"],
)
def test_a_range_that_ends_before_it_starts_was_never_looked_up(booking_chat, asked):
    """Nothing was searched, so it is no answer about free times."""
    h = booking_chat
    (result,) = looked(h, day(h, THURSDAY, asked))
    assert (result["outcome"], result["error"]["code"]) == ("needs_clarification", "range_ends_before_it_starts")
    assert result["data"]["dynamic_windows"] == []


def test_it_never_hides_the_times_that_the_right_range_found(booking_chat):
    """The reply named the first lookup, and the customer read that nothing is free."""
    h = booking_chat
    wrong, right = day(h, THURSDAY, backwards(clock(6), clock(8, "am"))), day(h, THURSDAY, from_to(6, 8))
    second = Reply(SHOWN.text, claims("window", 1))
    assert h.send("فاضية من ٦ لـ ٨", wrong, right, SHOWN, second) == "ok"
    assert "مفيش مواعيد" not in h.sink.messages[-1] and "١٨:٠٠" in h.sink.messages[-1]


@pytest.mark.parametrize("start", [10, 12], ids=["from the morning", "from noon"])
def test_a_range_until_midnight_holds_the_rest_of_the_day(booking_chat, start):
    """The model wrote 12 AM for noon, and nothing seemed free. Read as it stands, it is true and only wide."""
    h = booking_chat
    period = "am" if start < 12 else "pm"
    until_midnight, after = looked(
        h,
        day(h, THURSDAY, backwards(clock(start, period), clock(12, "am"))),
        day(h, THURSDAY, {"kind": "after", "anchor": clock(start, period)}),
    )
    assert until_midnight["outcome"] == "ok"
    assert until_midnight["data"]["dynamic_windows"] == after["data"]["dynamic_windows"] != []


def test_the_customer_can_be_asked_which_hours(booking_chat):
    h = booking_chat
    question = Reply("{{clarification}}", claims("clarification", 0))
    assert h.send("فاضية من ٨ لـ ٦", day(h, THURSDAY, backwards(clock(8), clock(6))), question) == "ok"
    assert h.sink.messages == ["حضرتك قصدك أنهي وقت بالضبط؟"]


def test_a_true_nothing_free_stays_true_beside_other_free_times(booking_chat):
    """The branch is closed from one to three at night. That is an answer, whatever another lookup found."""
    h = booking_chat
    night, evening = day(h, THURSDAY, from_to(1, 3, "am")), day(h, THURSDAY, from_to(6, 8))
    assert h.send("ينفع من ١ لـ ٣ بالليل؟", night, evening, SHOWN) == "ok"
    assert h.sink.messages[-1].endswith("مفيش مواعيد فاضية في الوقت المطلوب")


# ------------------------------------------------------------- a day called «still free»


def test_a_day_is_not_called_still_free_without_a_lookup(chat, ask, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", True)
    text = "الجلسة بـ 1500 جنيه. الخميس 17/12 لسه متاح."
    assert ask(called(chat.quote, 1), response(content=text), PRICED) == ("ok", 3, 0)
    assert chat.sink.messages == [PRICE]
