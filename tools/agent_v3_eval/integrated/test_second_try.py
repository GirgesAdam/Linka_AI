"""BL-A27: an answer of the model whose form is wrong gets one second try, and one only.

The real gateway runs here with scripted provider answers, so the runtime, the tools and the
database are the real ones. Nothing is sent to a provider. These tests do not prove that the
model corrects itself.
"""

from copy import deepcopy

import pytest
from app.agent_v3.model_gateway import REPLY_CALL, OpenRouterGateway
from app.agent_v3.reply import HOLD
from app.models.handoff_request import HandoffRequest
from sqlalchemy import select

from tools.agent_v3_eval.integrated import ConversationRunner
from tools.agent_v3_eval.integrated.spend_guard import SpendGuard
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE,
    PRICE_TEMPLATE,
    availability,
    handoff_count,
)
from tools.agent_v3_eval.tests.test_model_gateway import response, tool_call


def called(call, number, **changes):
    return response(tool_call(call.name, {**call.arguments, **changes}, f"call_{number}"))


def replied(text, *claims):
    reply = {"text": text, "claims": list(claims), "update": None, "proposal_ref": None}
    return response(tool_call(REPLY_CALL, reply, "call_reply"))


PRICED = replied(PRICE_TEMPLATE, {"kind": "price", "source": 0, "placeholder": "{{price}}"})


@pytest.fixture
def ask(chat, monkeypatch):
    """Send a customer's message to the real gateway with these provider answers."""
    monkeypatch.setattr(OpenRouterGateway, "assert_isolated_eval_environment", lambda _self: None)

    def send(*answers):
        waiting, sent = list(answers), []

        def transport(payload):
            sent.append(deepcopy(payload))
            return waiting.pop(0)

        gateway = OpenRouterGateway(SpendGuard("1.00"), transport=transport, max_input_tokens=60_000)
        chat.replay = lambda _model: ConversationRunner.replay(chat, gateway)
        outcome = chat.send("بكام ليزر إزالة الشعر؟")
        return outcome, len(sent), len(waiting)

    return send


def ran(chat):
    return [(call["name"], call["result"]) for call in chat.run.calls]


def test_the_turn_goes_on_after_a_corrected_answer(chat, ask):
    wrong = called(availability(chat, None), 2, requested_date="31/12/2026")
    assert ask(called(chat.quote, 1), wrong, PRICED) == ("ok", 3, 0)
    # The quote ran once, the refused call never ran, and reception heard nothing.
    assert ran(chat) == [("quote_services", "ok")]
    assert chat.sink.messages == [PRICE] and handoff_count(chat) == 0


def test_a_second_wrong_answer_goes_to_reception(chat, ask):
    wrong = called(availability(chat, None), 2, requested_date="31/12/2026")
    assert ask(called(chat.quote, 1), wrong, wrong, PRICED) == ("failed", 3, 1)
    chat.handoffs = 1
    assert ran(chat) == [("quote_services", "ok")] and chat.sink.messages == [HOLD]
    row = chat.db.scalars(select(HandoffRequest).filter_by(conversation_id=chat.c.id)).one()
    assert row.reason == "حصلت مشكلة عند المساعد الذكي، وما قدرش يكمّل طلب العميل."
    assert any("بكام ليزر إزالة الشعر؟" in text for text in row.context_json["summaries"])


@pytest.mark.parametrize("first", ["form", "reply"])
def test_a_wrong_form_and_a_refused_reply_share_one_try(chat, ask, first):
    wrong = called(availability(chat, None), 2, requested_date="31/12/2026")
    ungrounded = replied("السعر 1000 جنيه")
    answers = [wrong, ungrounded] if first == "form" else [ungrounded, wrong]
    assert ask(called(chat.quote, 1), *answers, PRICED) == ("blocked", 3, 1)
    chat.handoffs = 1
    assert chat.sink.messages == [HOLD] and handoff_count(chat) == 1


def test_an_empty_reply_gets_one_more_try_and_then_reception(chat, ask):
    """In run 52684648673 it counted as sent: the customer read nothing and reception heard nothing."""
    assert ask(called(chat.quote, 1), replied(""), PRICED) == ("ok", 3, 0)
    assert chat.sink.messages == [PRICE] and handoff_count(chat) == 0


def test_a_second_empty_reply_goes_to_reception(chat, ask):
    assert ask(replied(""), replied("..."), PRICED) == ("failed", 2, 1)
    chat.handoffs = 1
    assert chat.sink.messages == [HOLD] and handoff_count(chat) == 1


def test_no_room_for_a_second_request_ends_the_turn(chat, ask, monkeypatch):
    monkeypatch.setattr(SpendGuard, "reserve", _once(SpendGuard.reserve))
    assert ask(called(availability(chat, None), 1, requested_date="31/12/2026"), PRICED) == ("failed", 1, 1)
    chat.handoffs = 1
    assert chat.sink.messages == [HOLD]


def _once(reserve):
    used = []

    def guarded(self, **limits):
        if used:
            raise RuntimeError("no room")
        used.append(1)
        return reserve(self, **limits)

    return guarded
