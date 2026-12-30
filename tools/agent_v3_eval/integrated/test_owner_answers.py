"""Owner answers of 24 December 2026 (BL-A17 to BL-A21, and BL-A31 in place of BL-A19).

FakeModel scripts the wording. These tests prove what the backend supplies, writes
and refuses. They do not prove how the model uses it.
"""

from datetime import date

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import INSTRUCTIONS, Claim, Reply
from app.models.appointment import Appointment
from app.models.crm_task import CRMTask
from app.models.doctor_service import DoctorService
from app.models.handoff_request import HandoffRequest
from app.models.working_hours import BranchWorkingHour
from app.models.workspace import Workspace
from sqlalchemy import delete, select

from tools.agent_v3_eval.integrated.test_customer_wording import show, with_args
from tools.agent_v3_eval.integrated.test_full_pilot_findings import _quote
from tools.agent_v3_eval.integrated.test_multi_service import (
    DATE,
    TIME,
    _doctor,
    _items,
    _plan,
    _service,
)
from tools.agent_v3_eval.integrated.test_stated_facts import (
    english,
    refused,
    said,
    state,
    status_call,
)
from tools.agent_v3_eval.integrated.test_text03_authority import integrate
from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_text03_knowledge import search
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import rule
from tools.agent_v3_eval.integrated.test_w1 import (
    _new_package,
    availability,
    financial_rows,
    handoff,
)
from tools.agent_v3_eval.integrated.test_wp13_behavior import _other_patient, _support

BRANCH = "فرع مدينة نصر"


@pytest.fixture
def customer(booking_chat):
    """A new customer, so the seeded visits and packages do not mix in."""
    h = booking_chat
    h.patient = _other_patient(h, "Answers")
    h.patient.preferred_language = "ar"
    h.c.patient_id = h.patient.id
    h.db.commit()
    return h


# ------------------------------------------------------------- BL-A17: packages of the customer


def package(h, **changes):
    row = _new_package(h)
    for name, value in changes.items():
        setattr(row, name, value)
    h.db.commit()
    return row


@pytest.mark.parametrize(
    "language,expected",
    [
        ("ar", "باقة ليزر خمس جلسات ({service}): فاضل ٥ جلسات، وصالحة لحد ٣١/١٢/٢٠٢٧"),
        ("en", "باقة ليزر خمس جلسات ({service}): 5 sessions left, valid until 31/12/2027"),
    ],
)
def test_sessions_left_and_last_day_are_stated_without_any_payment(customer, language, expected):
    h = customer
    if language == "en":
        english(h)
    package(h)
    money = financial_rows(h.db)
    text = said(h, status_call(), state("packages"), customer="فاضلي كام جلسة وبتخلص إمتى؟")
    assert text == expected.format(service=_service(h, "laser-hair-removal").name)
    assert financial_rows(h.db) == money


def test_a_finished_package_does_not_hide_the_active_one(customer):
    h = customer
    package(h, name="قديمة", expires_at=date(2026, 6, 1))
    package(h, name="الجديدة", opening_sessions_remaining=2, expires_at=None)
    text = said(h, status_call(), state("packages"))
    assert "قديمة" not in text
    assert text.startswith("الجديدة") and text.endswith("فاضل جلستين، ومن غير تاريخ انتهاء")


@pytest.mark.parametrize(
    "changes,ending",
    [
        ({"expires_at": date(2026, 6, 1)}, "انتهت يوم ٠١/٠٦/٢٠٢٦"),
        ({"opening_sessions_remaining": 0}, "مفيش جلسات متاحة للحجز"),
    ],
    ids=["expired", "exhausted"],
)
def test_a_package_that_cannot_be_used_says_why(customer, changes, ending):
    package(customer, **changes)
    assert said(customer, status_call(), state("packages")).endswith(ending)


def test_no_package_has_nothing_to_state(customer):
    refused(customer, status_call(), "packages")


def test_packages_are_not_stated_when_another_system_owns_payments(customer):
    h = customer
    package(h)
    integrate(h, mode="hybrid")
    refused(h, status_call(), "packages")


# --------------------------------------------------- BL-A17: address, opening hours and duration


def facts(h, query, topic, limit=10):
    result = gate(h).execute(search(query, topic, limit))
    return result, [row["summary"] for row in (result["data"] or {}).get("items", [])]


def test_the_address_and_phone_are_the_saved_ones(booking_chat):
    h = booking_chat
    h.branch.address_line1, h.branch.address_line2, h.branch.city = "12 شارع عباس العقاد", None, "القاهرة"
    h.branch.phone = "+200000210001"
    h.db.commit()
    text = said(h, search(BRANCH, "branches"), state("branch_info"), customer="العنوان فين؟")
    assert text == f"{BRANCH}\nالعنوان: 12 شارع عباس العقاد، القاهرة\nالتليفون: +200000210001"


def test_a_missing_address_is_never_invented(booking_chat):
    h = booking_chat
    h.branch.address_line1 = h.branch.address_line2 = h.branch.city = h.branch.phone = None
    h.db.commit()
    assert facts(h, BRANCH, "branches")[1] == [BRANCH]
    refused(h, search(BRANCH, "branches"), "branch_info")


@pytest.mark.parametrize(
    "language,expected",
    [
        ("ar", ["السبت، الأحد، الاتنين، التلات، الأربع، الخميس: ١٠:٠٠–٢٢:٠٠", "الجمعة: مقفول"]),
        ("en", ["Saturday, Sunday, Monday, Tuesday, Wednesday, Thursday: 10:00–22:00", "Friday: closed"]),
    ],
)
def test_opening_hours_name_the_closed_day(customer, language, expected):
    h = customer
    if language == "en":
        english(h)
    h.db.execute(delete(BranchWorkingHour).filter_by(branch_id=h.branch.id, weekday=4))
    h.db.commit()
    text = said(h, search(BRANCH, "hours"), state("branch_hours"), customer="فاتحين الجمعة؟")
    assert text.splitlines() == [BRANCH, *expected]


def test_a_branch_without_saved_hours_has_none_to_state(booking_chat):
    h = booking_chat
    h.db.execute(delete(BranchWorkingHour).filter_by(branch_id=h.branch.id))
    h.db.commit()
    refused(h, search(BRANCH, "hours"), "branch_hours")


def test_every_branch_is_listed_or_none(booking_chat):
    h = booking_chat
    branches = len(gate(h).catalog["branch"])
    assert branches > 1
    assert len(facts(h, "all", "branches")[1]) == len(facts(h, "all", "hours")[1]) == branches
    h.db.execute(delete(BranchWorkingHour).filter_by(branch_id=h.branch.id))
    h.db.commit()
    text = said(h, search("all", "hours", 10), state("branch_hours"))
    assert f"{BRANCH}: مش متسجل عندنا" in text and len(text.split("\n\n")) == branches
    result, texts = facts(h, "all", "hours", limit=branches - 1)
    assert (result["outcome"], result["error"]["code"], texts) == ("needs_clarification", "branch_required", [])


def test_a_full_name_inside_a_longer_one_means_that_branch(booking_chat):
    h = booking_chat
    other = next(row for row in gate(h).catalog["branch"].values() if row.id != h.branch.id)
    other.name = f"{BRANCH} الجديد"
    h.db.commit()
    result, texts = facts(h, BRANCH, "branches", limit=1)
    assert result["outcome"] == "ok" and texts[0].splitlines()[0] == BRANCH


def test_hours_are_not_a_source_for_an_address(booking_chat):
    refused(booking_chat, search(BRANCH, "hours"), "branch_info")


def _quoted(h, *slugs, doctor=None):
    items = [
        {"service_ref": row["service_ref"], "device_ref": None, "doctor_ref": doctor} for row in _items(h, *slugs)
    ]
    return with_args(h.quote, items=items)


def test_the_session_length_is_stated_beside_the_price(customer):
    h = customer
    reply = Reply(
        "الجلسة {{duration}} وسعرها {{price}}",
        (Claim("duration", 0, "{{duration}}"), Claim("price", 0, "{{price}}")),
    )
    assert said(h, _quoted(h, "hydrafacial"), reply) == "الجلسة ٦٠ دقيقة وسعرها ١٨٠٠ جنيه"
    text = said(h, _quoted(h, "hydrafacial", "deep-facial-cleansing"), state("duration"))
    assert [line.split(":")[0] for line in text.splitlines()] == ["- هيدرافيشل", "- تنظيف بشرة عميق"]


def test_the_length_is_the_one_that_booking_uses(customer):
    """A length saved for a doctor is not read by any booking."""
    h = customer
    hala = _doctor(h, "هالة")
    line = h.db.scalars(
        select(DoctorService).filter_by(doctor_id=hala.id, service_id=_service(h, "hydrafacial").id)
    ).one()
    line.custom_duration_minutes = 75
    h.db.commit()
    doctor = ref("doctor", hala)
    assert said(h, _quoted(h, "hydrafacial", doctor=doctor), state("duration")) == "٦٠ دقيقة"


# ---------------------------------------- BL-A18: a complaint is recorded and the booking goes on


def test_a_complaint_during_a_booking_is_recorded_and_the_booking_goes_on(customer):
    h = customer
    items = _items(h, "hydrafacial")
    lookup = with_args(availability(h, TIME), service_ref=items[0]["service_ref"], requested_date=DATE)
    assert h.send("احجزيلي هيدرافيشل الأربع ١١", lookup, _plan(h, items), show) == "ok"

    def answer(ctx, results):
        shown = show(ctx, results)
        return Reply("سجّلنا شكوى حضرتك، والفريق هيتابعها.\n{{proposal}}", proposal_ref=shown.proposal_ref)

    assert h.send("الدكتورة المرة اللي فاتت عاملتني وحش", _support(h), lookup, _plan(h, items), answer) == "ok"
    task = h.db.scalars(select(CRMTask).filter_by(conversation_id=h.c.id)).one()
    assert (task.priority, task.execution_mode) == ("high", "human")
    assert h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id)).all() == []
    assert h.click() == "ok"
    assert len(_booked(h)) == 1


def test_another_request_keeps_the_normal_priority(booking_chat):
    h = booking_chat
    assert h.send("ممكن فاتورة؟", _support(h, "customer_request"), Reply("سجّلنا طلب حضرتك.")) == "ok"
    assert h.db.scalars(select(CRMTask).filter_by(conversation_id=h.c.id)).one().priority == "normal"


def test_a_complaint_beside_another_request_is_not_lost(booking_chat):
    h = booking_chat
    steps = (_support(h, "customer_request"), _support(h), Reply("سجّلنا الطلب والشكوى."))
    assert h.send("عايزة فاتورة، والدكتورة عاملتني وحش", *steps) == "ok"
    tasks = h.db.scalars(select(CRMTask).filter_by(conversation_id=h.c.id)).all()
    assert sorted(task.priority for task in tasks) == ["high", "normal"]


@pytest.mark.parametrize(
    "category,priority",
    [("medical", "high"), ("complaint", "high"), ("payment", "normal"), ("customer_request", "normal")],
)
def test_the_code_sets_the_priority_of_a_handoff(booking_chat, category, priority):
    """HF-01. Every handoff of the Agent was saved as normal, a medical one too."""
    h = booking_chat
    assert h.send("محتاجة حد", with_args(handoff(), category=category)) == "handoff"
    assert h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id)).one().priority == priority


def _booked(h, slug="hydrafacial"):
    service = _service(h, slug)
    return h.db.scalars(
        select(Appointment)
        .filter_by(patient_id=h.c.patient_id, service_id=service.id)
        .order_by(Appointment.start_at)
    ).all()


# ------------------------------------------- BL-A31: more than one person goes to reception


def test_a_booking_for_two_people_goes_to_reception(customer):
    """It replaces BL-A19. The customer still reads the price, and reception reads who, what and when."""
    h = customer
    reason = "العميلة عايزة ميعادين هيدرافيشل ليها ولأختها منى، الأربع الساعة ١١"
    asked = with_args(
        handoff(), category="booking_exception", reason=reason, summary=reason, answers=[{"kind": "price", "source": 0}]
    )
    assert h.send("بكام الهيدرافيشل؟ واحجزيلي أنا وأختي منى الأربع ١١", _quote(h, "hydrafacial"), asked) == "handoff"
    assert _booked(h) == [] and "١٨٠٠ جنيه" in h.sink.messages[-1]
    request = h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id)).one()
    assert (request.reason, request.priority) == (reason, "normal")


def test_the_model_is_told_who_books_for_more_than_one_person():
    line = rule("more than one person together, hand the whole request")
    assert "booking_exception" in line and "one appointment after the other" in line and "how many people" in line
    # What stays with the Agent: several services for one person (BL-A12), and one other person (BL-A28).
    assert "Several services for one person are not this" in line and "a visit for one other person" in line
    assert "ask for that person's name" in rule("When the visit is for somebody else")


# ------------------------------------------------------- BL-A20 and BL-A21: what the model is told


def test_the_model_knows_the_clinic_name_and_what_to_call_itself(chat):
    name = chat.db.get(Workspace, chat.c.workspace_id).name

    def answer(ctx, results):
        assert ctx["clinic_name"] == name
        return Reply(f"أنا المساعد الذكي لعيادة {ctx['clinic_name']}.")

    assert chat.send("إنتي بوت ولا حد حقيقي؟", answer) == "ok"
    assert "Never say or suggest that you are a person" in INSTRUCTIONS


def test_a_number_in_the_clinic_name_does_not_block_the_answer(booking_chat):
    """Any other number that the model types is still refused."""
    chat = booking_chat
    chat.db.get(Workspace, chat.c.workspace_id).name = "Derma 32"
    chat.db.commit()
    assert chat.send("إنتي بوت؟", Reply("أنا المساعد الذكي لعيادة Derma 32.")) == "ok"
    invented = Reply("Derma 32 فيها 5 فروع")
    assert chat.send("كام فرع؟", invented, invented) == "blocked"


def test_a_price_saved_for_the_doctor_is_not_charged(customer):
    """The proposal and the appointment both hold the price of the service."""
    h = customer
    line = h.db.scalars(
        select(DoctorService).filter_by(
            doctor_id=_doctor(h, "مريم").id, service_id=_service(h, "hydrafacial").id
        )
    ).one()
    line.custom_price_minor = 222200
    h.db.commit()
    items = _items(h, "hydrafacial")
    lookup = with_args(availability(h, TIME), service_ref=items[0]["service_ref"], requested_date=DATE)
    assert h.send("احجزيلي هيدرافيشل الأربع ١١", lookup, _plan(h, items), show) == "ok"
    assert "١٨٠٠ جنيه" in h.sink.messages[-1]
    assert h.click() == "ok"
    (visit,) = _booked(h)
    assert (visit.doctor_id, visit.price_minor) == (line.doctor_id, 180000)


def test_the_model_is_not_told_to_compare_prices_by_doctor():
    assert "by quote_services for their prices" not in INSTRUCTIONS
    assert "does not depend on the doctor" in INSTRUCTIONS
