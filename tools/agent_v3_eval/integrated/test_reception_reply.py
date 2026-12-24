"""What the customer reads when the Agent hands over to reception (run 51591461563).

The runtime writes this text, not the model, so these tests measure it completely.
"""

import pytest
from app.agent_v3.model_gateway import INSTRUCTIONS
from app.agent_v3.reply import HANDOFF_AR
from app.models.appointment import Appointment
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_customer_wording import show, with_args
from tools.agent_v3_eval.integrated.test_multi_service import DATE, TIME, _items, _plan
from tools.agent_v3_eval.integrated.test_stated_facts import (
    EXTERNAL_APPOINTMENTS,
    english,
)
from tools.agent_v3_eval.integrated.test_text03_authority import integrate
from tools.agent_v3_eval.integrated.test_w1 import availability, handoff
from tools.agent_v3_eval.integrated.test_wp13_behavior import _other_patient

MEDICAL_AR = "ده موضوع مهم ومحتاج رد من فريق العيادة نفسه. بلّغناهم دلوقتي، وهيتواصل مع حضرتك أحد أفراد الفريق."
MEDICAL_EN = "This is important and needs an answer from the clinic team itself. We have told them now, and a member of the team will contact you."
STANDS_AR = "أي موعد محجوز لحضرتك زي ما هو."
STANDS_EN = "Any appointment you already have stays as booked."


@pytest.fixture
def customer(booking_chat):
    """A new customer, so the seeded visits do not mix in."""
    h = booking_chat
    h.patient = _other_patient(h, "Reception")
    h.patient.preferred_language = "ar"
    h.c.patient_id = h.patient.id
    h.db.commit()
    return h


def reception(h, category, text="عندي سؤال"):
    assert h.send(text, with_args(handoff(), category=category)) == "handoff"
    return h.sink.messages[-1]


def book(h):
    items = _items(h, "hydrafacial")
    first = with_args(availability(h, TIME), service_ref=items[0]["service_ref"], requested_date=DATE)
    assert h.send("احجزيلي هيدرافيشل الأربع", first, _plan(h, items), show) == "ok"
    assert h.click() == "ok"


@pytest.mark.parametrize("language,expected", [("ar", MEDICAL_AR), ("en", MEDICAL_EN)])
def test_a_medical_concern_does_not_get_the_ordinary_line(customer, language, expected):
    """HF-01, HF-02: it says what was done, and gives no advice and no promised time."""
    if language == "en":
        english(customer)
    assert reception(customer, "medical") == expected


@pytest.mark.parametrize("language,expected", [("ar", STANDS_AR), ("en", STANDS_EN)])
def test_a_change_request_says_that_the_booking_stands(customer, language, expected):
    """BL-A07: reception makes the change, so until then the visit is as booked."""
    book(customer)
    if language == "en":
        english(customer)
    assert reception(customer, "booking_exception").endswith(expected)


def test_no_booking_is_mentioned_to_a_customer_who_has_none(customer):
    assert reception(customer, "booking_exception") == HANDOFF_AR


@pytest.mark.parametrize("category", ["customer_request", "payment", "medical"])
def test_another_request_does_not_bring_up_the_booking(customer, category):
    book(customer)
    assert STANDS_AR not in reception(customer, category)


def test_a_cancelled_visit_is_not_a_current_booking(customer):
    book(customer)
    row = customer.db.scalars(select(Appointment).filter_by(patient_id=customer.c.patient_id)).one()
    row.status = "cancelled"
    customer.db.commit()
    assert reception(customer, "booking_exception") == HANDOFF_AR


def test_a_booking_that_another_system_owns_is_not_vouched_for(customer):
    book(customer)
    integrate(customer, mode="external_api", policy=EXTERNAL_APPOINTMENTS)
    assert reception(customer, "booking_exception") == HANDOFF_AR


def test_the_model_is_told_how_to_answer_a_discount_question():
    """clinic_info drops a line about a discount, so the Agent cannot know that there is none."""
    rule = next(line for line in INSTRUCTIONS.splitlines() if "asks for a discount" in line)
    assert "cannot give or promise a discount" in rule
    assert "Never say that the clinic has none" in rule
    assert "only after the customer asks" in rule
