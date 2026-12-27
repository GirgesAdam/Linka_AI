"""BL-A26: Linka speaks to a woman unless the customer is a man.

The model decides, from the first name and the customer's own words (CORE-02). These tests prove
what the backend shows the model, that no fixed sentence takes a side, and that reception is not
told a sex that nobody stated. They do not prove how Muse uses it.
"""

import pytest
from app.agent_v3.context import first_name
from app.agent_v3.model_gateway import INSTRUCTIONS
from app.agent_v3.reply import _clarification_prompt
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
    "saved,shown_name",
    [
        ("كريم", "كريم"),
        ("Karim Fouad", "Karim"),
        ("  نور  ", "نور"),
        ("🌸 Sara 🌸", "Sara"),
        ("د. أحمد", "أحمد"),
        ("Abdo2", "Abdo2"),
        ("+20 100 123 4567", None),
        ("201001234567", None),
        ("عميل whatsapp", None),
        ("💛", None),
        ("", None),
        ("x" * 200, "x" * 40),
    ],
)
def test_only_a_name_is_shown_as_the_first_name(saved, shown_name):
    assert first_name(Patient(first_name=saved)) == shown_name


def test_the_first_message_already_carries_the_first_name(booking_chat):
    named(booking_chat, "مصطفى", last_name="نبيل")
    seen = seen_after(booking_chat, "السلام عليكم")
    assert seen["first_name"] == "مصطفى" and "نبيل" not in str(seen)


def test_the_saved_gender_never_reaches_the_model(booking_chat):
    """The historical import writes one value for everybody, so it proves nothing."""
    named(booking_chat, "نور", gender="female")
    seen = seen_after(booking_chat, "أهلا")
    assert seen["first_name"] == "نور" and "gender" not in str(seen) and "female" not in str(seen)


def test_the_instructions_follow_the_owners_rule():
    line = rule("Address the customer as")
    for part in (
        "as to a woman", "«تحبي", "context.first_name", "only men have", "own words", "win over the name",
        "missing", "the one who writes", "through the whole conversation",
    ):
        assert part in line, part
    assert "without forms that assume" not in INSTRUCTIONS


def test_reception_is_not_told_a_sex_that_nobody_stated():
    line = rule("Reception reads what you write")
    assert "own words show a woman" in line and "otherwise «العميل»" in line and "is no proof" in line


FOR_A_MAN = ("اضغط", "تقصد", "اختار ", "ابعت", "اكتب")
FOR_A_WOMAN = ("اضغطي", "تقصدي", "اختاري", "ابعتي", "اكتبي")


def test_the_button_line_fits_everyone(shown):  # noqa: F811
    text = shown.sink.messages[-1]
    assert text.endswith("الحجز بيتأكد من زر «تأكيد الحجز».")
    assert not any(word in text for word in FOR_A_MAN + FOR_A_WOMAN)


def test_the_button_line_of_several_services_fits_everyone(booking_chat):
    h = booking_chat
    _task(h)
    _display(h, _items(h, "laser-hair-removal", "laser-hair-removal-underarm"))
    assert h.sink.messages[-1].endswith("الحجز بيتأكد من زر «تأكيد الحجز».")


@pytest.mark.parametrize("times", [("08:00", "20:00"), ()])
def test_the_question_about_the_hour_fits_everyone(times):
    text = _clarification_prompt(times)
    assert text.startswith("حضرتك قصدك ") and not any(word in text for word in FOR_A_MAN + FOR_A_WOMAN)
