"""What live run 52969963347 showed, with cases that are not its conversations.

A scripted provider writes the answers. So these tests prove what the backend reads, sends and
refuses, and not how the model will write.
"""

import pytest
from app.agent_v3.reply import HOLD
from app.core.config import settings

from tools.agent_v3_eval.integrated.test_second_try import (  # noqa: F401
    PRICED,
    ask,
    called,
    ran,
    replied,
)
from tools.agent_v3_eval.integrated.test_text03_knowledge import (  # noqa: F401
    BOTOX,
    knowing,
    search,
)
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE,
    PRICE_TEMPLATE,
    availability,
    handoff_count,
)
from tools.agent_v3_eval.tests.test_model_gateway import response

PRICE_CLAIM = {"kind": "price", "source": 0, "placeholder": "{{price}}"}
SAID_IN_PLAIN_TEXT = "الجلسة بـ 1500 جنيه."
ASCII_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
CUT = response(content=None, tool_calls=None, finish="length")


@pytest.fixture
def numbers_by_the_model(monkeypatch):
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", True)


def sent(h):
    return h.sink.messages[-1].translate(ASCII_DIGITS)


# ------------------------------------------------------------- a line break written as letters


@pytest.mark.parametrize("form", ["the reply call", "plain text"])
def test_the_customer_reads_a_line_break_and_not_its_letters(chat, ask, form):  # noqa: F811
    text = rf"{PRICE_TEMPLATE}\n\nتحبي أحجزلك؟"
    answer = replied(text, PRICE_CLAIM) if form == "the reply call" else response(content=text)
    assert ask(called(chat.quote, 1), answer) == ("ok", 2, 0)
    assert chat.sink.messages == [f"{PRICE}\n\nتحبي أحجزلك؟"]


def test_the_clinics_own_text_keeps_its_backslash(knowing, ask):  # noqa: F811
    h = knowing
    h.write(rf"{BOTOX}:{chr(10)}ملف العيادة C:\news\before")
    claim = {"kind": "clinic_info", "source": 0, "placeholder": "{{clinic_info}}"}
    assert ask(called(search(f"تعليمات قبل {BOTOX}"), 1), replied(r"أهلاً\n{{clinic_info}}", claim)) == ("ok", 2, 0)
    assert h.sink.messages[-1] == "أهلاً\nملف العيادة C:\\news\\before"


# ------------------------------------------------------------- a right number in plain text


@pytest.mark.usefixtures("numbers_by_the_model")
def test_a_right_price_in_plain_text_reaches_the_customer(chat, ask):  # noqa: F811
    assert ask(called(chat.quote, 1), response(content=SAID_IN_PLAIN_TEXT)) == ("ok", 2, 0)
    assert sent(chat) == SAID_IN_PLAIN_TEXT and ran(chat) == [("quote_services", "ok")]


@pytest.mark.usefixtures("numbers_by_the_model")
@pytest.mark.parametrize(
    "more",
    [
        "وكانت بـ 1900 جنيه.",
        "والبوتوكس بـ 1500 جنيه.",
        "تحبي الساعة 5؟",
        "تحبي الخميس 31/12؟",
        "الخميس 17/12 فاضي.",
    ],
    ids=["another price", "another service", "an hour", "a day out of reach", "a free day that nobody looked up"],
)
def test_one_right_number_never_carries_a_wrong_one(chat, ask, more):  # noqa: F811
    """Each number is checked as in any reply, and the one second try is still there."""
    assert ask(called(chat.quote, 1), response(content=f"{SAID_IN_PLAIN_TEXT} {more}"), PRICED) == ("ok", 3, 0)
    assert chat.sink.messages == [PRICE]


@pytest.mark.usefixtures("numbers_by_the_model")
def test_a_coming_day_may_be_named_beside_the_price(chat, ask):  # noqa: F811
    """context.now lists it. The reply says nothing about its free times."""
    text = f"{SAID_IN_PLAIN_TEXT} تحبي نكمّل الحجز للخميس 17/12؟"
    assert ask(called(chat.quote, 1), response(content=text)) == ("ok", 2, 0)
    assert sent(chat) == text


def test_plain_text_with_a_number_is_asked_for_again_while_code_writes_them(chat, ask, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", False)
    assert ask(called(chat.quote, 1), response(content=SAID_IN_PLAIN_TEXT), PRICED) == ("ok", 3, 0)
    assert chat.sink.messages == [PRICE]


# ------------------------------------------------------------- an answer cut at the limit


def wrong_form(h):
    return called(availability(h, None), 2, requested_date="31/12/2026")


@pytest.mark.parametrize("order", ["cut first", "form first"])
def test_a_cut_answer_does_not_take_the_try_of_a_wrong_form(chat, ask, order):  # noqa: F811
    bad = [CUT, wrong_form(chat)] if order == "cut first" else [wrong_form(chat), CUT]
    assert ask(called(chat.quote, 1), *bad, PRICED) == ("ok", 4, 0)
    assert chat.sink.messages == [PRICE] and handoff_count(chat) == 0


def test_a_cut_answer_does_not_take_the_try_of_a_refused_reply(chat, ask):  # noqa: F811
    assert ask(called(chat.quote, 1), CUT, replied("السعر 1000 جنيه"), PRICED) == ("ok", 4, 0)
    assert chat.sink.messages == [PRICE]


@pytest.mark.parametrize("last", ["cut", "form", "reply"])
def test_after_both_tries_the_customer_goes_to_reception(chat, ask, last):  # noqa: F811
    third = {"cut": CUT, "form": wrong_form(chat), "reply": replied("السعر 1000 جنيه")}[last]
    outcome, requests, left = ask(called(chat.quote, 1), CUT, wrong_form(chat), third, PRICED)
    assert (outcome, requests, left) == ("blocked" if last == "reply" else "failed", 4, 1)
    chat.handoffs = 1
    assert chat.sink.messages == [HOLD] and handoff_count(chat) == 1
