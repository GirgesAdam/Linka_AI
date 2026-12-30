"""What live run 52744182252 showed, with cases that are not its conversations.

FakeModel and a scripted provider write the answers. So these tests prove what the backend reads,
finds and refuses, and not how the model will write.
"""

import json

import pytest
from app.agent_v3.model_gateway import Call, Reply
from app.agent_v3.reply import HOLD

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_second_round_fixes import (
    claims,
    day,
    refusal_reason,
)
from tools.agent_v3_eval.integrated.test_second_try import (  # noqa: F401
    PRICED,
    ask,
    called,
    ran,
)
from tools.agent_v3_eval.integrated.test_stated_facts import (  # noqa: F401
    customer,
    status_call,
)
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE,
    PRICE_TEMPLATE,
    _booking_plan_call,
    availability,
    handoff_count,
)
from tools.agent_v3_eval.tests.test_model_gateway import response

READ_CUSTOMER = Call("get_customer_context", {})
AT_EIGHT = "20:00"


def shown(results):
    return results[-1]["data"]["proposal"]["proposal_ref"]


# ------------------------------------------------------------- a claim that names the wrong result


def test_a_claim_is_read_from_the_one_result_that_can_hold_it(booking_chat):
    """The model counted wrong. Only one result of the turn is a quote, so the price is not in doubt."""
    h = booking_chat
    assert h.send("بكام؟", READ_CUSTOMER, h.quote, Reply(PRICE_TEMPLATE, claims("price", 0))) == "ok"
    assert h.sink.messages == [PRICE]
    assert "grounding_regeneration" not in [call["name"] for call in h.run.calls]


def test_free_times_are_found_the_same_way(booking_chat):
    h = booking_chat
    found = Reply("المتاح:\n{{window}}", claims("window", 0))
    assert h.send("الخميس فاضي؟", READ_CUSTOMER, day(h, "2026-12-17"), found) == "ok"
    assert "الخميس" in h.sink.messages[-1]


def test_two_results_that_could_hold_it_are_never_chosen_between(booking_chat):
    h = booking_chat
    reason = refusal_reason(h, READ_CUSTOMER, h.quote, h.quote, Reply(PRICE_TEMPLATE, claims("price", 0)))
    assert "Claim price has no value in result 0" in reason


def test_a_result_with_facts_of_its_own_was_named_on_purpose(booking_chat):
    """The model may have meant what that result holds, so its claim is not moved to another one."""
    h = booking_chat
    times = with_args(availability(h, None), requested_date="2026-12-17")
    reason = refusal_reason(h, times, h.quote, Reply(PRICE_TEMPLATE, claims("price", 0)))
    assert "in result 0 (find_availability" in reason


def test_the_price_of_a_session_never_stands_for_the_price_of_a_package(customer):  # noqa: F811
    h = customer
    steps = [READ_CUSTOMER, status_call(), h.quote]
    reason = refusal_reason(h, *steps, Reply("الباقة بـ {{price}}", claims("price", 0)))
    assert "in result 0 (get_customer_context" in reason


def test_a_free_time_never_stands_for_the_booked_visit(booking_chat):
    h = booking_chat
    visit = Reply("ميعادك {{date}} الساعة {{time}}", (*claims("date", 0), *claims("time", 0)))
    assert "Claim date has no value in result 0" in refusal_reason(h, READ_CUSTOMER, availability(h, AT_EIGHT), visit)


def test_a_result_that_a_claim_already_names_is_not_shown_twice(booking_chat):
    h = booking_chat
    twice = Reply("المتاح:\n{{window}}", claims("window", 0, 1))
    assert "in result 0" in refusal_reason(h, READ_CUSTOMER, day(h, "2026-12-17"), twice)


def test_a_right_tool_without_the_value_is_still_refused(booking_chat):
    """The other result does not hold it either, and nothing is made up."""
    h = booking_chat
    exact = Reply("المتاح:\n{{window}}", claims("window", 0))
    assert "one exact time" in refusal_reason(h, READ_CUSTOMER, availability(h, AT_EIGHT), exact)


# ------------------------------------------------------------- a booking without its details


@pytest.mark.parametrize("text", ["تمام، دي تفاصيل الحجز:", "تمام.\nراجعي التفاصيل واضغطي على الزر لو مناسبة."])
def test_the_booking_details_are_added_when_the_model_forgot_their_place(booking_chat, text):
    h = booking_chat
    steps = [availability(h, AT_EIGHT), _booking_plan_call(h)]
    assert h.send("احجزيلي", *steps, lambda _ctx, results: Reply(text, proposal_ref=shown(results))) == "ok"
    assert h.sink.messages[-1].startswith(f"{text}\n\nتفاصيل الحجز المقترح:")
    assert len(h.sink.buttons) == 1


def test_details_of_a_plan_that_is_not_of_this_turn_are_never_added(booking_chat):
    h = booking_chat
    reply = Reply("تمام، دي تفاصيل الحجز:", proposal_ref="proposal_0123456789abcdef")
    assert "needs a plan_booking of this turn" in refusal_reason(h, availability(h, AT_EIGHT), reply)


def test_details_that_stand_twice_are_still_refused(booking_chat):
    h = booking_chat
    twice = lambda _ctx, results: Reply("{{proposal}}\n{{proposal}}", proposal_ref=shown(results))
    assert "once in the text" in refusal_reason(h, availability(h, AT_EIGHT), _booking_plan_call(h), twice)


# ------------------------------------------------------------- a reply that came as plain text


def test_a_reply_in_plain_text_is_checked_and_sent_without_a_second_request(chat, ask):  # noqa: F811
    assert ask(called(chat.quote, 1), response(content=PRICE_TEMPLATE)) == ("ok", 2, 0)
    assert chat.sink.messages == [PRICE] and ran(chat) == [("quote_services", "ok")]


def test_a_number_in_plain_text_is_checked_as_in_any_reply(chat, ask):  # noqa: F811
    """It still has the one second try, because nothing used it."""
    wrong = response(content="الجلسة بـ 1400 جنيه، والأسعار:\n{{price}}")
    assert ask(called(chat.quote, 1), wrong, PRICED) == ("ok", 3, 0)
    assert chat.sink.messages == [PRICE]


def test_a_booking_in_plain_text_shows_its_button(booking_chat, ask):  # noqa: F811
    h = booking_chat
    answers = [called(availability(h, AT_EIGHT), 1), called(_booking_plan_call(h), 2)]
    assert ask(*answers, response(content="تمام، دي التفاصيل:\n{{proposal}}")) == ("ok", 3, 0)
    assert h.sink.messages[-1].startswith("تمام، دي التفاصيل:\nتفاصيل الحجز المقترح:") and h.sink.buttons


def test_plain_text_after_free_times_is_asked_for_again(booking_chat, ask):  # noqa: F811
    """It cannot say which booking stays open, and that would be lost without a word."""
    h = booking_chat
    times = called(day(h, "2026-12-17"), 1)
    assert ask(times, response(content="المتاح:\n{{window}}"), response(content="المتاح:\n{{window}}")) == ("failed", 3, 0)
    h.handoffs = 1
    assert h.sink.messages == [HOLD] and handoff_count(h) == 1


def test_a_cut_answer_is_asked_for_again_without_thinking(chat, ask):  # noqa: F811
    """The rest of the turn stays that way, because a second cut answer has no try left."""
    cut = response(content=None, tool_calls=None, finish="length")
    assert ask(called(chat.quote, 1), cut, PRICED) == ("ok", 3, 0)
    assert chat.sink.messages == [PRICE] and json.dumps(ran(chat)) == '[["quote_services", "ok"]]'
