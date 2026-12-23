"""Causes found by reading all 22 conversations of run 51364255185.

Each test states the general rule, with cases that are not the ones that failed.
FakeModel scripts the answers, so these tests prove what the backend shows the
model and the customer. They do not prove how Muse uses it.
"""

import pytest
from app.agent_v3.model_gateway import Claim, Reply
from app.models.doctor_service import DoctorService
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_customer_wording import (
    EIGHT_PM,
    show,
    with_args,
)
from tools.agent_v3_eval.integrated.test_multi_service import (
    DATE,
    TIME,
    _items,
    _plan,
    _service,
)
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE_TEMPLATE,
    _booking_plan_call,
    _latest_booking_proposal,
    availability,
    handoff,
)

PRICE = (Claim("price", 0, "{{price}}"),)


def history(ctx):
    return [(message["direction"], message["text"]) for message in ctx["messages"]]


# ------------------------------------------------------ the model sees what it already said


def test_the_next_turn_shows_the_conversation_with_our_own_replies_in_order(chat):
    """P02, P17, P19 and P21 repeated their work on "thank you": the reply was not in the context."""
    assert chat.send("بكام؟", chat.quote, Reply(PRICE_TEMPLATE, PRICE)) == "ok"
    assert chat.send("تمام", Reply("تحت أمر حضرتك.")) == "ok"
    seen = []

    def look(ctx, results):
        seen.extend(history(ctx))
        return Reply("أهلا بحضرتك.")

    assert chat.send("شكراً", look) == "ok"
    first, second = chat.sink.messages[:2]
    # Turns can share one timestamp. A reply still follows the message it answers.
    assert seen == [
        ("inbound", "بكام؟"), ("outbound", first),
        ("inbound", "تمام"), ("outbound", second),
        ("inbound", "شكراً"),
    ]


def test_an_earlier_reply_is_never_evidence(chat):
    assert chat.send("بكام؟", chat.quote, Reply(PRICE_TEMPLATE, PRICE)) == "ok"
    old = Reply(PRICE_TEMPLATE, PRICE)
    assert chat.send("ده السعر الحالي؟", old, old) == "blocked"
    chat.handoffs = 1


@pytest.mark.parametrize("way", ["handoff", "recovery"])
def test_a_handoff_message_is_part_of_the_history(chat, way):
    steps = [handoff(None)] if way == "handoff" else [Reply("السعر 5 جنيه")] * 2
    chat.send("عايزة أكلم حد", *steps)
    chat.handoffs = 1
    sent = chat.db.scalars(select(Message.content).filter_by(conversation_id=chat.c.id, direction="outbound")).all()
    assert sent == chat.sink.messages and len(sent) == 1


def test_a_long_booking_keeps_the_first_message_beside_the_proposals(booking_chat):
    h = booking_chat
    first = "عايزة أحجز ليزر الخميس الساعة ٨ بالليل"
    for text in (first, "وريني التفاصيل تاني", "وريني التفاصيل تاني"):
        assert h.send(text, availability(h, EIGHT_PM), _booking_plan_call(h), show) == "ok"
    seen = []

    def look(ctx, results):
        seen.extend(history(ctx))
        return Reply("تحت أمر حضرتك.")

    assert h.send("شكراً", look) == "ok"
    assert seen[0] == ("inbound", first) and len(seen) == 7


# ---------------------------------------------------------- one reply, one verified price


def _quote(h, *slugs, time=TIME):
    items = [
        {"service_ref": item["service_ref"], "device_ref": None, "doctor_ref": None} for item in _items(h, *slugs)
    ]
    return with_args(h.quote, items=items, requested_date=DATE, requested_time=time)


@pytest.mark.parametrize(
    "language,expected",
    [
        ("ar", "- هيدرافيشل: ١٨٠٠ جنيه\n- تنظيف بشرة عميق: ١٢٠٠ جنيه"),
        ("en", "- هيدرافيشل: 1800 EGP\n- تنظيف بشرة عميق: 1200 EGP"),
    ],
)
def test_the_prices_of_several_services_fit_in_one_reply(booking_chat, language, expected):
    """P06 went to reception and P10 quoted twice more: two prices could not be written."""
    h = booking_chat
    h.db.get(Patient, h.c.patient_id).preferred_language = language
    h.db.commit()
    assert h.send("بكام الاتنين؟", _quote(h, "hydrafacial", "deep-facial-cleansing"), Reply("{{price}}", PRICE)) == "ok"
    assert h.sink.messages == [expected]


def test_a_choice_of_devices_is_not_a_list_of_prices(booking_chat):
    """One service on several devices has its own claim, device_options."""
    h = booking_chat

    def twice(ctx, results):
        return Reply("{{price}}", PRICE)

    outcome = h.send("بكام؟", with_args(h.quote, items=[h.item, h.item]), twice, twice)
    assert outcome == "blocked"


def _raise_doctor_prices(h, slug, price_minor):
    service = _service(h, slug)
    for row in h.db.scalars(select(DoctorService).filter_by(workspace_id=h.c.workspace_id, service_id=service.id)):
        row.custom_price_minor = price_minor
    h.db.commit()


@pytest.mark.parametrize("slugs", [("hydrafacial",), ("hydrafacial", "deep-facial-cleansing")], ids=["one", "two"])
def test_a_reply_with_a_proposal_shows_the_price_of_that_proposal_only(booking_chat, slugs):
    """BK-17 and DR-07. P13 showed 1800 above a proposal of 1900: the doctor has another price."""
    h = booking_chat
    _raise_doctor_prices(h, "hydrafacial", 190000)
    items = _items(h, *slugs)
    lookup = with_args(availability(h, TIME), service_ref=items[0]["service_ref"], requested_date=DATE)

    def both(ctx, results):
        assert results[1]["data"]["quotes"][0]["price_minor"] == 180000
        shown = show(ctx, results)
        return Reply("السعر:\n{{price}}\n{{proposal}}", (Claim("price", 1, "{{price}}"),), proposal_ref=shown.proposal_ref)

    assert h.send("احجزيلي", lookup, _quote(h, *slugs), _plan(h, items), both) == "ok", h.run.calls
    (text,) = h.sink.messages
    assert "1800" not in text and "١٨٠٠" not in text
    assert "1900" in text or text.count("١٩٠٠") >= 2
    assert _latest_booking_proposal(h).terms["customer_due_minor"] >= 190000


# ------------------------------------------------------------------ all the free times


def test_every_free_window_of_the_day_is_shown(booking_chat):
    """OD-25. P14 found two windows and the customer saw one."""
    h = booking_chat
    found = {}

    def windows(ctx, results):
        found["rows"] = results[0]["data"]["dynamic_windows"]
        return Reply("المتاح:\n{{window}}", (Claim("availability_window", 0, "{{window}}"),))

    week = with_args(
        availability(h, None), requested_date=None, requested_time=None, date_range={"kind": "from_today", "days": 7}
    )
    assert h.send("إيه المتاح الأسبوع ده؟", week, windows) == "ok"
    shown = h.sink.messages[-1].translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    assert len({row["local_date"] for row in found["rows"]}) > 1
    for row in found["rows"]:
        year, month, day = row["local_date"].split("-")
        (line,) = [line for line in shown.splitlines() if line.startswith(f"{day}/{month}/{year}: ")]
        assert f"{row['start_local']}–{row['end_local']}" in line


# ----------------------------------------------------- the customer hears who will answer


def test_a_request_that_goes_to_reception_says_so(booking_chat):
    """HF-02. P07 said "one moment", and then nobody wrote again."""
    h = booking_chat
    items = _items(h, "laser-hair-removal", "botox")
    lookup = with_args(availability(h, TIME), requested_date=DATE)
    assert h.send("ليزر وبوتوكس مع بعض", lookup, _plan(h, items)) == "blocked"
    assert h.run.calls[-1]["result"] == "handoff_required"
    assert "فريقنا" in h.sink.messages[-1]
    request = h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id)).one()
    assert request.reason.startswith("No single doctor can perform every requested service")


def test_an_unusable_reply_says_so_too(chat):
    chat.send("بكام؟", Reply("السعر 5 جنيه"), Reply("السعر 5 جنيه"))
    chat.handoffs = 1
    assert "فريقنا" in chat.sink.messages[-1]
