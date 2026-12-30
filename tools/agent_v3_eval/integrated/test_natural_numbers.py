"""BL-A34: the model writes numbers in its own sentences, and code checks each one.

FakeModel scripts the replies. So these tests prove which numbers the backend lets through and
which it stops, and not how the model will write.
"""

import hashlib

import pytest
from app.agent_v3.model_gateway import (
    INSTRUCTIONS,
    NUMBERS_INSTRUCTIONS,
    NUMBERS_PROMPT_VERSION,
    PROMPT_VERSION,
    OpenRouterGateway,
    Reply,
    current_prompt,
)
from app.core.config import settings

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_multi_service import _service
from tools.agent_v3_eval.integrated.test_second_round_fixes import claims, two_quotes
from tools.agent_v3_eval.integrated.test_stated_facts import (  # noqa: F401
    customer,
    offer,
    status_call,
)
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import OK
from tools.agent_v3_eval.integrated.test_w1 import (
    _booking_plan_call,
    _new_package,
    availability,
)

THURSDAY_AT_EIGHT = "20:00"


@pytest.fixture(autouse=True)
def written_by_the_model(monkeypatch):
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", True)


def sent(h, text, *calls, asked="ممكن أعرف؟", outcome="ok"):
    """What the customer reads when the model writes this text twice after these calls."""
    assert h.send(asked, *calls, Reply(text), Reply(text)) == outcome
    return h.sink.messages[-1]


def refused(h, text, *calls, asked="ممكن أعرف؟"):
    assert h.send(asked, *calls, Reply(text), Reply(text)) == "blocked"
    return True


# ------------------------------------------------------------- one service


def test_a_price_and_a_length_stand_inside_the_sentence(booking_chat):
    h = booking_chat
    text = "ليزر إزالة الشعر بـ 1500 جنيه، والجلسة بتاخد 45 دقيقة. تحبي نحجز؟"
    assert sent(h, text, h.quote) == "ليزر إزالة الشعر بـ ١٥٠٠ جنيه، والجلسة بتاخد ٤٥ دقيقة. تحبي نحجز؟"
    assert "grounding_regeneration" not in [call["name"] for call in h.run.calls]


@pytest.mark.parametrize(
    "text",
    [
        "الجلسة بـ 1400 جنيه",
        "الجلسة بـ 15000 جنيه",  # A multiple of the right price.
        "الجلسة بـ 150000 جنيه",  # price_minor as it stands.
        "الجلسة بـ 1500 دولار",
        "الجلسة بـ 1500 جنيه بدل 2000 جنيه",
        "الجلسة بـ 1500 جنيه وعليها خصم 10%",
        "الجلسة بألف وخمسمية جنيه",
        "الجلسة بتاخد 30 دقيقة",
        "البوتوكس بـ 1500 جنيه",  # A right price beside another service.
        "الدكتورة عندها خبرة 9 سنين",
    ],
)
def test_a_number_that_this_turn_did_not_find_is_refused(booking_chat, text):
    assert refused(booking_chat, text, booking_chat.quote)


def test_the_second_try_reads_which_number_was_wrong(booking_chat):
    h = booking_chat

    def corrected(ctx, results):
        assert "«1400 جنيه»" in ctx["grounding_rejection_reason"]
        assert "typed claims" not in ctx["grounding_rejection_reason"]
        return Reply("الجلسة بـ 1500 جنيه")

    assert h.send("بكام؟", h.quote, Reply("الجلسة بـ 1400 جنيه"), corrected) == "ok"
    assert h.sink.messages[-1] == "الجلسة بـ ١٥٠٠ جنيه"


def test_the_price_of_an_earlier_turn_is_no_evidence(booking_chat):
    h = booking_chat
    sent(h, "الجلسة بـ 1500 جنيه", h.quote)
    assert refused(h, "زي ما قلنا، الجلسة بـ 1500 جنيه")


@pytest.mark.parametrize("asked,text", [
    ("شفت إعلان بـ 1999، لسه شغال؟", "أيوه، العرض بـ 1999 جنيه شغال"),
    ("في خصم 20%؟", "أيوه، في خصم 20%"),
    ("الجلسة 30 دقيقة صح؟", "أيوه، 30 دقيقة"),
    ("فاضلي 5 جلسات صح؟", "أيوه، فاضل 5 جلسات"),
])
def test_what_the_customer_named_is_not_confirmed_by_repeating_it(booking_chat, asked, text):
    assert refused(booking_chat, text, booking_chat.quote, asked=asked)


def test_a_covered_service_shows_no_price(booking_chat):
    """BL-A03. The day is known, so the package covers it and the quote holds no price."""
    h = booking_chat
    _new_package(h)
    h.db.commit()
    dated = with_args(h.quote, requested_date="2026-12-17", requested_time="20:00")
    assert refused(h, "الجلسة بـ 1500 جنيه", availability(h, THURSDAY_AT_EIGHT), dated)


def test_the_price_of_a_package_owner_comes_with_its_note(booking_chat):
    """BL-A16. Without a day nobody knows whether the package covers a session, so in a list {{price}} says who will check."""
    h = booking_chat
    _new_package(h)
    h.db.commit()
    price = _service(h, "hydrafacial").price_minor // 100
    both = with_args(h.quote, items=[h.quote.arguments["items"][0], two_quotes(h)[0].arguments["items"][0]])
    noted = Reply("الأسعار:\n{{price}}", claims("price", 0))
    typed = Reply(f"ليزر إزالة الشعر بـ 1500 جنيه، والهيدرافيشل بـ {price} جنيه")
    assert h.send("بكام؟", both, typed, noted) == "ok"
    assert "الريسبشن" in h.sink.messages[-1] and "١٥٠٠" in h.sink.messages[-1]
    sent(h, "الجلسة بـ 1500 جنيه", h.quote)


def test_the_model_reads_the_amount_and_divides_nothing(booking_chat):
    h = booking_chat

    def look(ctx, results):
        (fact,) = results[0]["customer_visible"]["facts"]
        assert (fact["label"], fact["value"]) == (_service(h, "laser-hair-removal").name, "1500 جنيه")
        return OK

    assert h.send("بكام؟", h.quote, look) == "ok"


# ------------------------------------------------------------- several services


def amounts(h):
    return [_service(h, slug).price_minor // 100 for slug in ("hydrafacial", "deep-facial-cleansing")]


def test_each_price_stands_beside_its_own_service(booking_chat):
    h = booking_chat
    one, two = amounts(h)
    assert one != two
    sent(h, f"الهيدرافيشل بـ {one} جنيه، وتنظيف البشرة العميق بـ {two} جنيه.", *two_quotes(h))
    assert refused(h, f"الهيدرافيشل بـ {two} جنيه، وتنظيف البشرة العميق بـ {one} جنيه.", *two_quotes(h))


def test_a_price_with_no_name_is_refused_when_there_are_two(booking_chat):
    h = booking_chat
    assert refused(h, f"الجلسة بـ {amounts(h)[0]} جنيه", *two_quotes(h))


def together(h):
    return with_args(h.quote, items=[call.arguments["items"][0] for call in two_quotes(h)])


def test_a_sum_is_the_sum_of_one_quote(booking_chat):
    h = booking_chat
    total = sum(amounts(h))
    sent(h, f"الهيدرافيشل وتنظيف البشرة مع بعض {total} جنيه", together(h))
    sent(h, f"الاتنين مع بعض {total} جنيه", together(h))
    # Two quotes were read apart, so nobody said that they are one visit.
    assert refused(h, f"الاتنين مع بعض {total} جنيه", *two_quotes(h))


@pytest.mark.parametrize("names,off", [("الهيدرافيشل وتنظيف البشرة مع بعض", -100), ("الهيدرافيشل", 0)])
def test_another_sum_or_the_sum_beside_one_of_them_is_refused(booking_chat, names, off):
    h = booking_chat
    assert refused(h, f"{names} {sum(amounts(h)) + off} جنيه", together(h))


def test_the_list_of_prices_is_still_written_by_code(booking_chat):
    h = booking_chat
    reply = Reply("الأسعار:\n{{price}}\nتحبي أنهي واحدة؟", claims("price", 0, 1))
    assert h.send("بكام الاتنين؟", *two_quotes(h), reply) == "ok"
    assert h.sink.messages[-1].count("جنيه") == 2


# ------------------------------------------------------------- days and hours


@pytest.mark.parametrize("text", [
    "فاضي الخميس 17/12 الساعة 8 بالليل. تحبي نحجزه؟",
    "فاضي يوم الخميس 17 ديسمبر الساعة 8",
    "الخميس 17/12/2026 الساعة 20:00 فاضي",
])
def test_a_free_time_is_said_as_people_say_it(booking_chat, text):
    h = booking_chat
    assert "١٧" in sent(h, text, availability(h, THURSDAY_AT_EIGHT))


@pytest.mark.parametrize("text", [
    "فاضي الجمعة 17/12 الساعة 8 بالليل",
    "فاضي الخميس 24/12 الساعة 8 بالليل",
    "فاضي الخميس 17/12 الساعة 8 الصبح",
    "فاضي الخميس 17/12 الساعة 9 بالليل",
    "فاضي الخميس 17/12 الساعة تسعة بالليل",
])
def test_another_day_or_hour_is_refused(booking_chat, text):
    assert refused(booking_chat, text, availability(booking_chat, THURSDAY_AT_EIGHT))


def test_an_hour_inside_the_free_window_of_that_day_holds(booking_chat):
    h = booking_chat
    seen = {}

    def answer(ctx, results):
        window = results[0]["data"]["dynamic_windows"][0]
        seen["start"] = window["start_local"]
        return Reply(f"الخميس فاضي من {window['start_local']}\n{{{{window}}}}", claims("window", 0))

    assert h.send("الخميس؟", availability(h, None), answer) == "ok"
    assert refused(h, "الخميس فاضي الساعة 4 الفجر", availability(h, None))


def test_the_hour_that_the_customer_asked_for_can_be_repeated(booking_chat):
    h = booking_chat
    assert sent(h, "تمام، بعد الساعة 6 في أنهي فرع؟", asked="3ayza a7gez el khamis ba3d 6") == "تمام، بعد الساعة ٦ في أنهي فرع؟"
    assert refused(h, "تمام، بعد الساعة 7 في أنهي فرع؟", asked="أي فرع")


# ------------------------------------------------------------- packages


def test_an_offer_is_said_with_its_sessions(customer):  # noqa: F811
    offer(customer, 5, 700000)
    text = "الباقة 5 جلسات بـ 7000 جنيه"
    assert sent(customer, text, status_call(offers=True)) == "الباقة ٥ جلسات بـ ٧٠٠٠ جنيه"


@pytest.mark.parametrize("text", [
    "الجلسة بـ 7000 جنيه",  # Without its sessions it reads as the price of one.
    "الباقة 6 جلسات بـ 7000 جنيه",
    "الباقة 5 جلسات بـ 6000 جنيه",
])
def test_an_offer_with_another_number_is_refused(customer, text):  # noqa: F811
    offer(customer, 5, 700000)
    assert refused(customer, text, status_call(offers=True))


@pytest.mark.parametrize("left,holds", [(5, True), (4, False)])
def test_sessions_left_are_those_of_the_package(booking_chat, left, holds):
    h = booking_chat
    _new_package(h)
    h.db.commit()
    text = f"فاضل لك في باقة الليزر {left} جلسات"
    assert sent(h, text, status_call()) if holds else refused(h, text, status_call())


# ------------------------------------------------------------- beside the booking details


def test_a_number_beside_the_booking_details(booking_chat):
    h = booking_chat

    def answer(text):
        return lambda ctx, results: Reply(
            f"{text}\n{{{{proposal}}}}", proposal_ref=results[1]["data"]["proposal"]["proposal_ref"]
        )

    steps = [availability(h, THURSDAY_AT_EIGHT), _booking_plan_call(h)]
    assert h.send("احجزيلي", *steps, answer("تمام، الجلسة بـ 1500 جنيه ودي التفاصيل:")) == "ok"
    assert h.sink.messages[-1].startswith("تمام، الجلسة بـ ١٥٠٠ جنيه ودي التفاصيل:\nتفاصيل الحجز المقترح:")
    assert h.sink.buttons


# ------------------------------------------------------------- the way back


def test_the_switch_brings_the_old_way_back_whole(booking_chat, monkeypatch):
    h = booking_chat
    monkeypatch.setattr(settings, "agent_v3_model_writes_numbers", False)

    def look(ctx, results):
        assert results[0]["customer_visible"]["facts"] == []
        return Reply("الجلسة بـ 1500 جنيه")

    def corrected(ctx, results):
        assert "typed claims" in ctx["grounding_rejection_reason"]
        assert ctx["grounding_rejection_reason"].endswith("The text holds a digit or a currency outside a placeholder.")
        return Reply("الجلسة بـ {{price}}", claims("price", 0))

    assert h.send("بكام؟", h.quote, look, corrected) == "ok"
    assert h.sink.messages[-1] == "الجلسة بـ ١٥٠٠ جنيه"
    assert current_prompt() == (PROMPT_VERSION, INSTRUCTIONS)
    assert OpenRouterGateway().prompt_version == PROMPT_VERSION


def test_the_old_instructions_did_not_change():
    assert PROMPT_VERSION == "v3.24-one-place-for-each-rule"
    assert hashlib.sha256(INSTRUCTIONS.encode()).hexdigest() == (
        "5ac46e343a567a7ac7bb6932a7ef3d439aebe2e394dc1254124c66add1603acd"
    )


def test_the_new_instructions_ask_for_no_placeholder_that_a_sentence_replaced():
    assert current_prompt() == (NUMBERS_PROMPT_VERSION, NUMBERS_INSTRUCTIONS)
    assert OpenRouterGateway().prompt_version == NUMBERS_PROMPT_VERSION
    for gone in ("{{date}}", "{{time}}", "{{duration}}", "Never write a price"):
        assert gone not in NUMBERS_INSTRUCTIONS
    for kept in ("{{price}}", "{{total}}", "{{window}}", "{{proposal}}", "never an amount"):
        assert kept in NUMBERS_INSTRUCTIONS


def test_a_former_placeholder_still_works(booking_chat):
    h = booking_chat
    reply = Reply("الجلسة بـ {{price}} وبتاخد {{duration}}", claims("price", 0) + claims("duration", 0))
    assert h.send("بكام؟", h.quote, reply) == "ok"


def test_an_hour_of_one_service_is_not_free_for_another(booking_chat):
    h = booking_chat
    laser = availability(h, THURSDAY_AT_EIGHT)
    other = with_args(laser, service_ref=two_quotes(h)[0].arguments["items"][0]["service_ref"], requested_date="2026-12-24")
    sent(h, "ليزر إزالة الشعر فاضي الخميس 17/12 الساعة 8 بالليل", laser, other)
    assert refused(h, "الهيدرافيشل فاضي الخميس 17/12 الساعة 8 بالليل", laser, other)
