"""Causes found by reading all 22 conversations of run 51364255185.

Each test states the general rule, with cases that are not the ones that failed.
FakeModel scripts the answers, so these tests prove what the backend shows the
model and the customer. They do not prove how Muse uses it.
"""

import json
from datetime import date, timedelta

import pytest
from app.agent_v3.context import MESSAGE_BYTES, build, ref
from app.agent_v3.model_gateway import Claim, Reply
from app.agent_v3.reply import _with_proposal_terms
from app.models.clinic_inventory import ClinicLaserDevice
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
from tools.agent_v3_eval.integrated.test_text03_authority import integrate
from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE_TEMPLATE,
    _booking_plan_call,
    _latest_booking_proposal,
    _new_package,
    _two_devices,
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


def test_a_reply_sent_after_the_next_message_arrived_is_still_shown(chat):
    """Two quick messages: the first turn answers after the second message is in."""
    assert chat.send("بكام؟", chat.quote, Reply(PRICE_TEMPLATE, PRICE)) == "ok"
    reply = chat.db.scalars(select(Message).filter_by(conversation_id=chat.c.id, direction="outbound")).one()
    reply.created_at = chat.now + timedelta(seconds=3)
    chat.db.commit()
    inbound = Message(
        workspace_id=chat.c.workspace_id, conversation_id=chat.c.id, sender_type="patient", direction="inbound",
        delivery_status="received", content="شكراً", created_at=chat.now + timedelta(seconds=2),
    )
    chat.db.add(inbound)
    chat.db.flush()
    context, *_ = build(chat.db, chat.c, inbound, chat.now + timedelta(seconds=4))
    assert history(context) == [("inbound", "بكام؟"), ("outbound", chat.sink.messages[0]), ("inbound", "شكراً")]
    chat.db.delete(inbound)
    chat.db.flush()


def test_an_answer_to_a_later_message_does_not_come_without_its_question(chat):
    """The first message is retried after the second one was answered."""
    assert chat.send("بكام؟", chat.quote, Reply(PRICE_TEMPLATE, PRICE)) == "ok"
    asked = chat.db.scalars(select(Message).filter_by(conversation_id=chat.c.id, direction="inbound")).one()
    asked.created_at = chat.now + timedelta(seconds=2)
    earlier = Message(
        workspace_id=chat.c.workspace_id, conversation_id=chat.c.id, sender_type="patient", direction="inbound",
        delivery_status="received", content="صباح الخير", created_at=chat.now + timedelta(seconds=1),
    )
    reply = chat.db.scalars(select(Message).filter_by(conversation_id=chat.c.id, direction="outbound")).one()
    reply.created_at = chat.now + timedelta(seconds=3)
    chat.db.add(earlier)
    chat.db.commit()
    context, *_ = build(chat.db, chat.c, earlier, chat.now + timedelta(seconds=4))
    assert history(context) == [("inbound", "صباح الخير")]
    chat.db.delete(earlier)
    chat.db.flush()


def test_a_long_history_stays_bounded(chat):
    for number in range(40):
        chat.db.add(Message(
            workspace_id=chat.c.workspace_id, conversation_id=chat.c.id, sender_type="ai", direction="outbound",
            delivery_status="sent", content="رد طويل " * 20, created_at=chat.now - timedelta(minutes=number + 1),
            metadata_json={"source": "agent_v3_test_sink"},
        ))
    chat.db.commit()
    seen = {}

    def look(ctx, results):
        seen.update(messages=ctx["messages"])
        return Reply("أهلا بحضرتك.")

    assert chat.send("أهلا", look) == "ok"
    size = len(json.dumps(seen["messages"], ensure_ascii=False).encode())
    assert len(seen["messages"]) > 5 and size <= MESSAGE_BYTES
    assert seen["messages"][-1]["text"] == "أهلا"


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


def test_a_service_outside_the_proposal_keeps_its_own_price(booking_chat):
    """One message can book one service and ask the price of another."""
    h = booking_chat

    def both(ctx, results):
        shown = show(ctx, results)
        text = "سعر الهيدرافيشل {{price}}.\n{{proposal}}"
        return Reply(text, (Claim("price", 1, "{{price}}"),), proposal_ref=shown.proposal_ref)

    quote = _quote(h, "hydrafacial")
    assert h.send("ليزر الخميس ٨ بالليل، وبكام الهيدرافيشل؟", availability(h, EIGHT_PM), quote, _booking_plan_call(h), both) == "ok"
    assert h.sink.messages[-1].startswith("سعر الهيدرافيشل 1800 جنيه.")


def test_coverage_beside_a_proposal_is_the_coverage_of_the_proposal(booking_chat):
    """A quote without a date cannot know the coverage. The proposal does."""
    h = booking_chat
    items = _items(h, "hydrafacial", "deep-facial-cleansing")
    lookup = with_args(availability(h, TIME), service_ref=items[0]["service_ref"], requested_date=DATE)
    undated = with_args(_quote(h, "hydrafacial"), requested_date=None, requested_time=None)

    def both(ctx, results):
        assert results[1]["data"]["quotes"][0]["package_coverage"] == "unknown"
        shown = show(ctx, results)
        return Reply("{{coverage}}\n{{proposal}}", (Claim("coverage", 1, "{{coverage}}"),), proposal_ref=shown.proposal_ref)

    assert h.send("احجزيلي الاتنين", lookup, undated, _plan(h, items), both) == "ok", h.run.calls
    assert h.sink.messages[-1].startswith("غير مغطاة بباقة سارية\n")


def _settled(quote, **terms):
    line = {"service_ref": "service_a", "device_ref": "device_a", "price_minor": 100, "coverage": "not_covered"}
    row = {"service_ref": "service_a", "device_ref": None, "doctor_ref": None, "price_minor": 200, **quote}
    row.setdefault("package_coverage", "unknown")
    requests = [("quote_services", {}, {"outcome": "ok", "data": {"quotes": [row]}})]
    return _with_proposal_terms(
        requests, {"doctor_ref": "doctor_a", "duration_minutes": 60, **line, **terms}
    )[0][2]["data"]["quotes"][0]


@pytest.mark.parametrize(
    "quote,price",
    [
        ({}, 100),
        ({"device_ref": "device_a", "doctor_ref": "doctor_a"}, 100),
        ({"device_ref": "device_b"}, 200),
        ({"doctor_ref": "doctor_b"}, 200),
        ({"service_ref": "service_b"}, 200),
    ],
    ids=["same", "same_named", "other_device", "other_doctor", "other_service"],
)
def test_only_a_quote_of_the_proposed_visit_takes_its_terms(quote, price):
    """The customer may ask what another device or doctor would cost."""
    assert _settled(quote)["price_minor"] == price


def test_a_covered_proposal_keeps_its_reply(booking_chat):
    """A quote without a date has a price. With the date, the package covers the session."""
    h = booking_chat
    _new_package(h)
    h.db.commit()

    def both(ctx, results):
        shown = show(ctx, results)
        return Reply("{{price}}\n{{proposal}}", (Claim("price", 1, "{{price}}"),), proposal_ref=shown.proposal_ref)

    assert h.send("احجزيلي", availability(h, EIGHT_PM), h.quote, _booking_plan_call(h), both) == "ok", h.run.calls
    assert _latest_booking_proposal(h).terms["coverage"] == "covered"
    assert h.sink.messages[-1].startswith("مغطاة بالباقة\n") and "١٥٠٠" not in h.sink.messages[-1]


def test_a_price_list_names_the_chosen_device(booking_chat):
    """UX-04."""
    h = booking_chat
    candela, _ = _two_devices(h)
    chosen = {"service_ref": h.item["service_ref"], "device_ref": ref("device", candela), "doctor_ref": None}
    quote = with_args(h.quote, items=[chosen, _quote(h, "hydrafacial").arguments["items"][0]])

    assert h.send("بكام الليزر والهيدرافيشل؟", quote, Reply("{{price}}", PRICE)) == "ok", h.run.calls
    laser, other = h.sink.messages[-1].splitlines()
    assert " (Candela): " in laser and "(" not in other.split(":")[0]


# ------------------------------------- the package check is for its owner (BL-A16)


def _owned(h, **changes):
    package = _new_package(h)
    if key := changes.get("laser_device_key"):
        h.db.add(ClinicLaserDevice(workspace_id=h.c.workspace_id, device_key=key, name="Other", is_active=True))
        h.db.flush()
    for name, value in changes.items():
        setattr(package, name, value)
    h.db.commit()
    return package


@pytest.mark.parametrize(
    "package,owner",
    [
        (None, False),
        ({}, True),
        ({"laser_device_key": "another-device"}, True),
        ({"opening_sessions_remaining": 0}, False),
        ({"expires_at": date(2026, 1, 31)}, False),
        ({"status": "cancelled"}, False),
    ],
    ids=["none", "usable", "usable_on_another_device", "used_up", "expired", "cancelled"],
)
def test_a_price_without_a_date_says_if_the_customer_has_a_package(booking_chat, package, owner):
    """P01 and P03: the reply sent a customer without a package to reception to verify one."""
    h = booking_chat
    if package is not None:
        _owned(h, **package)
    result = gate(h).execute(with_args(_quote(h, "laser-hair-removal", "hydrafacial"), requested_date=None, requested_time=None))
    laser, other = result["data"]["quotes"]
    assert laser["customer_has_package"] is owner
    # The package is for the laser service only.
    assert other["customer_has_package"] is False
    # Without a date the backend neither confirms nor denies the coverage.
    assert {laser["package_coverage"], other["package_coverage"]} == {"unknown"}
    assert laser["price_minor"] and other["price_minor"]


@pytest.mark.parametrize("language,note", [("ar", "تغطية الباقة"), ("en", "package eligibility")])
def test_a_price_list_mentions_the_package_check_only_to_its_owner(booking_chat, language, note):
    h = booking_chat
    h.db.get(Patient, h.c.patient_id).preferred_language = language
    quote = with_args(_quote(h, "laser-hair-removal", "hydrafacial"), requested_date=None, requested_time=None)

    assert h.send("بكام الليزر والهيدرافيشل؟", quote, Reply("{{price}}", PRICE)) == "ok"
    assert note not in h.sink.messages[-1]

    _owned(h)
    assert h.send("بكام الليزر والهيدرافيشل؟", quote, Reply("{{price}}", PRICE)) == "ok"
    laser, other = h.sink.messages[-1].splitlines()
    assert note in laser and note not in other


def test_a_customer_who_asks_about_a_package_gets_no_guess(booking_chat):
    """The coverage claim still works without a package. It does not deny the coverage."""
    h = booking_chat
    quote = with_args(_quote(h, "hydrafacial"), requested_date=None, requested_time=None)
    reply = Reply("{{coverage}}", (Claim("coverage", 0, "{{coverage}}"),))
    assert h.send("الهيدرافيشل عليها باقة ليا؟", quote, reply) == "ok"
    assert h.sink.messages[-1] == "تغطية الباقة تحتاج تأكيد الريسبشن"


def test_the_package_answer_can_stand_beside_a_price_list(booking_chat):
    """The backend cannot know that the customer asked. The model then says it in words."""
    h = booking_chat
    quote = with_args(_quote(h, "laser-hair-removal", "hydrafacial"), requested_date=None, requested_time=None)
    reply = Reply("{{price}}\n\nالريسبشن هيتأكد لحضرتك من موضوع الباقة.", PRICE)
    assert h.send("بكام الليزر والهيدرافيشل؟ وعندي باقة عليهم؟", quote, reply) == "ok", h.run.calls
    assert h.sink.messages[-1].endswith("الريسبشن هيتأكد لحضرتك من موضوع الباقة.")


# ------------------------------------------------------------------ all the free times


def test_every_free_window_of_the_day_is_shown(booking_chat):
    """OD-25. P14 found two windows and the customer saw one."""
    h = booking_chat
    found = {}

    def windows(ctx, results):
        found.update(rows=results[0]["data"]["dynamic_windows"], more=results[0]["data"]["next_cursor"])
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
    # A window ends when the last session ends. Without this line it reads as the last start.
    assert "نهاية كل فترة هي آخر وقت تخلص فيه الجلسة." in shown.splitlines()
    # The tool stops after three dates. The rest of the week was not checked, so the reply says so.
    assert found["more"] and shown.splitlines()[-1] == "ونقدر نشوف كمان الأيام اللي بعدها."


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
    assert (request.category, request.reason) == (
        "booking_exception", "No single doctor does every service that the customer wants in one visit.",
    )


def test_reception_hears_when_the_clinic_system_holds_the_answer(booking_chat):
    h = booking_chat
    integrate(h, mode="external_api", adapter="prototype_external", config={"prototype_dataset": {}})
    assert h.send("بكام؟", h.quote) == "blocked"
    request = h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id)).one()
    assert "clinic's own system" in request.reason and "Hand off" not in request.reason


def test_an_unusable_reply_says_so_too(chat):
    chat.send("بكام؟", Reply("السعر 5 جنيه"), Reply("السعر 5 جنيه"))
    chat.handoffs = 1
    assert "فريقنا" in chat.sink.messages[-1]
