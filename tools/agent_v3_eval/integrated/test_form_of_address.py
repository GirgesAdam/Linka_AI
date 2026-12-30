"""BL-A26: Linka speaks to a woman unless the customer is a man.

The model decides, from the first name and the customer's own words (CORE-02). These tests prove
what the backend shows the model, that no fixed sentence takes a side, and that reception is not
told a sex that nobody stated. They do not prove how the model uses it.
"""

import pytest
from app.agent_v3.context import customer_name
from app.agent_v3.model_gateway import INSTRUCTIONS
from app.agent_v3.reply import HANDOFF_AR, HOLD, MEDICAL_HANDOFF, _clarification_prompt
from app.models.patient import Patient

from tools.agent_v3_eval.integrated.test_long_history import seen_after
from tools.agent_v3_eval.integrated.test_multi_service import _display, _items, _task
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import (  # noqa: F401
    rule,
    shown,
)


def named(h, name, **fields):
    patient = h.db.get(Patient, h.c.patient_id)
    patient.first_name = name
    for field, value in fields.items():
        setattr(patient, field, value)
    h.db.commit()


@pytest.mark.parametrize(
    "first,last,shown_name",
    [
        ("كريم", None, "كريم"),
        ("كريم", "فؤاد", "كريم"),
        ("Karim Fouad Hassan", None, "Karim Fouad"),
        ("نور الدين محمد", None, "نور الدين"),
        ("المهندس كريم", None, "المهندس كريم"),
        ("Dr. Ahmed", None, "Dr. Ahmed"),
        ("د.", "أحمد محمود", "د. أحمد"),
        ("El", "Sayed Ali", "El Sayed"),
        ("7assan", None, "7assan"),
        ("🌸 Sara 🌸", None, "Sara"),
        ("Sara 01001234567", None, "Sara"),
        ("+20 100 123 4567", None, None),
        ("201001234567", None, None),
        ("عميل whatsapp", None, None),
        ("عميل", "مستورد", None),
        ("💛", None, None),
        ("", None, None),
        ("x" * 200, None, "x" * 40),
    ],
)
def test_the_start_of_a_name_and_nothing_else_is_shown(first, last, shown_name):
    assert customer_name(Patient(first_name=first, last_name=last)) == shown_name


def test_the_first_message_already_carries_the_name(booking_chat):
    named(booking_chat, "مصطفى", last_name="نبيل")
    seen = seen_after(booking_chat, "السلام عليكم")
    assert seen["customer_name"] == "مصطفى" and "نبيل" not in str(seen)


def test_the_saved_gender_never_reaches_the_model(booking_chat):
    """The historical import writes one value for everybody, so it proves nothing."""
    named(booking_chat, "نور", gender="female")
    seen = seen_after(booking_chat, "أهلا")
    assert seen["customer_name"] == "نور" and "gender" not in str(seen) and "female" not in str(seen)


def test_the_instructions_follow_the_owners_rule():
    line = rule("Address the customer as")
    for part in (
        "as to a woman", "«تحبي", "context.customer_name", "only men have", "own words", "win over the name",
        "missing", "the one who writes", "through the whole conversation", "context.earlier_messages_left_out",
    ):
        assert part in line, part
    assert "without forms that assume" not in INSTRUCTIONS


def test_the_customer_may_be_called_by_the_first_name_only():
    """BL-A32. The two words that the model sees can hold the father's name."""
    line = rule("Address the customer as")
    assert "call the customer by the first name" in line and "Never add the father's or the family's name" in line
    assert "Use no name when it is missing, holds a digit or is not a person's name" in line


def test_reception_is_not_told_a_sex_that_nobody_stated():
    line = rule("Reception reads what you write")
    assert "own words show a woman" in line and "otherwise «العميل»" in line and "is no proof" in line


FOR_A_MAN = ("اضغط", "تقصد", "اختار ", "ابعت", "اكتب")
FOR_A_WOMAN = ("اضغطي", "تقصدي", "اختاري", "ابعتي", "اكتبي")


def test_the_button_line_fits_everyone(shown):  # noqa: F811
    text = shown.sink.messages[-1]
    assert text.endswith("الحجز بيتأكد بس بالضغط على زر «تأكيد الحجز».")
    assert not any(word in text for word in FOR_A_MAN + FOR_A_WOMAN)


def test_the_button_line_of_several_services_fits_everyone(booking_chat):
    h = booking_chat
    _task(h)
    _display(h, _items(h, "laser-hair-removal", "laser-hair-removal-underarm"))
    assert h.sink.messages[-1].endswith("الحجز بيتأكد بس بالضغط على زر «تأكيد الحجز».")


@pytest.mark.parametrize("times", [("08:00", "20:00"), ()])
def test_the_question_about_the_hour_fits_everyone(times):
    text = _clarification_prompt(times)
    assert text.startswith("حضرتك قصدك ") and not any(word in text for word in FOR_A_MAN + FOR_A_WOMAN)


@pytest.mark.parametrize("text", [HOLD, HANDOFF_AR, MEDICAL_HANDOFF[0]])
def test_the_reception_messages_fit_everyone(text):
    """«معاك» is written «معاكي» to a woman, so these say حضرتك."""
    assert "معاك" not in text and "حضرتك" in text
