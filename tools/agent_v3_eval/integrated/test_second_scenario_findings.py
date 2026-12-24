"""Findings of the second set of customer scenarios (Muse run 51606446523).

The backend filters doctors by service (KN-09) and writes the line of each visit, so
these tests measure both completely. How Muse reacts to an instruction is not measured.
"""

import json
from datetime import timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import INSTRUCTIONS, Claim, MuseGateway, Reply
from app.models.doctor import Doctor
from app.models.doctor_service import DoctorService
from app.models.service import Service
from app.models.staff import Staff
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_stated_facts import (
    customer,  # noqa: F401
    english,
    visits,
)
from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_text03_knowledge import (
    doctor,
    items,
    search,
    service,
)
from tools.agent_v3_eval.integrated.test_wp13_behavior import (
    _appointment,
    _confirm,
)

VISITS = Reply("{{appointments}}", (Claim("appointments", 0, "{{appointments}}"),))


# ------------------------------------------------------------ doctors who do a service


def names(h, *args):
    return {row["name"] for row in items(h, *args) if row["kind"] == "doctor"}


def expected(h, *services):
    """The active doctors linked to any of the services, straight from the tables."""
    rows = h.db.execute(
        select(Staff.first_name, Staff.last_name)
        .join(Doctor, Doctor.staff_id == Staff.id)
        .join(DoctorService, DoctorService.doctor_id == Doctor.id)
        .where(
            Doctor.is_active,
            Doctor.booking_enabled,
            DoctorService.is_active,
            DoctorService.service_id.in_([row.id for row in services]),
        )
    )
    return {f"{first} {last}" for first, last in rows}


def test_every_service_finds_exactly_the_doctors_who_do_it(booking_chat):
    h = booking_chat
    rows = h.db.scalars(select(Service).filter_by(workspace_id=h.c.workspace_id, is_active=True)).all()
    assert len(rows) > 10
    for row in rows:
        found = items(h, row.name, "doctors", 10)
        assert {item["name"] for item in found} == expected(h, row), row.name
        assert all(row.name in item["summary"] for item in found)


def test_the_saved_searches_of_the_run_now_answer(booking_chat):
    """S11 asked these two and got nothing, then searched for each doctor until the step limit."""
    h = booking_chat
    saved = [
        {"query": "هيدرافيشل", "topic": "doctors", "limit": 10},
        {"query": "تنظيف بشرة عميق", "topic": "doctors", "limit": 10},
    ]
    for arguments in saved:
        item = {
            "type": "function_call",
            "call_id": "call_1",
            "name": "search_clinic_knowledge",
            "arguments": json.dumps(arguments, ensure_ascii=False),
        }
        call = MuseGateway()._parse_action({"output": [item]}, [])
        result = gate(h).execute(call)
        assert {row["name"] for row in result["data"]["items"]} == {"مريم حسن", "هالة مصطفى"}


def test_a_full_service_name_is_not_mixed_with_a_longer_one(booking_chat):
    h = booking_chat
    underarm = service(h, "laser-hair-removal-underarm")
    longer = service(h, "laser-hair-removal-underarm-bikini")
    line = h.db.scalars(
        select(DoctorService).filter_by(doctor_id=doctor(h, "أحمد").id, service_id=underarm.id)
    ).one()
    line.is_active = False
    h.db.commit()
    assert "أحمد محمود" not in names(h, underarm.name, "doctors", 10)
    assert "أحمد محمود" in names(h, longer.name, "doctors", 10)


def test_a_part_of_a_name_says_which_service_each_doctor_does(booking_chat):
    h = booking_chat
    found = {row["name"]: row["summary"] for row in items(h, "إزالة الشعر", "doctors", 10)}
    assert "هالة مصطفى" not in found
    assert service(h, "laser-hair-removal-underarm").name in found["أحمد محمود"]


def test_a_short_list_says_that_it_is_not_complete(booking_chat):
    h = booking_chat
    result = gate(h).execute(search("هيدرافيشل", "doctors", 1))
    assert result["outcome"] == "ok" and len(result["data"]["items"]) == 1
    assert "2 doctors" in result["customer_visible"]["summary"]
    whole = gate(h).execute(search("هيدرافيشل", "doctors", 5))
    assert "doctors" not in whole["customer_visible"]["summary"]


@pytest.mark.parametrize("field", ["is_active", "booking_enabled"])
def test_a_doctor_who_cannot_be_booked_is_not_named(booking_chat, field):
    h = booking_chat
    setattr(doctor(h, "هالة"), field, False)
    h.db.commit()
    assert names(h, "هيدرافيشل", "doctors", 10) == {"مريم حسن"}


def test_a_doctor_name_and_a_service_search_work_as_before(booking_chat):
    h = booking_chat
    assert names(h, "هالة", "doctors", 5) == {"هالة مصطفى"}
    assert "Dermatology" in items(h, "هالة", "doctors")[0]["summary"]
    # A search for the service itself does not fill up with doctors.
    assert names(h, "هيدرافيشل", "services", 10) == names(h, "هيدرافيشل", None, 10) == set()


def test_an_empty_answer_says_why(booking_chat):
    h = booking_chat
    unknown = gate(h).execute(search("شد بالخيوط", "doctors", 10))
    assert unknown["data"]["items"] == []
    assert "no service has this name" in unknown["customer_visible"]["summary"]
    row = service(h, "hydrafacial")
    for line in h.db.scalars(select(DoctorService).filter_by(service_id=row.id)):
        line.is_active = False
    h.db.commit()
    nobody = gate(h).execute(search(row.name, "doctors", 10))
    assert nobody["data"]["items"] == []
    assert "No doctor takes bookings" in nobody["customer_visible"]["summary"]


def test_the_summary_names_the_searched_service_and_the_other_ones(booking_chat):
    h = booking_chat
    summary = next(row["summary"] for row in items(h, "هيدرافيشل", "doctors", 10) if row["name"] == "هالة مصطفى")
    assert "Does the searched service: هيدرافيشل\n" in summary
    assert "Services: " in summary and "تنظيف بشرة عميق" in summary


# ------------------------------------------------------------ one visit of two confirmed


@pytest.fixture
def two_visits(customer):  # noqa: F811
    h = customer
    first = _appointment(h, start_at=h.now + timedelta(days=1))
    second = _appointment(h, start_at=h.now + timedelta(days=1, hours=2))
    return h, first, second


def said_after_confirming(h, visit, *steps):
    assert h.send("أكدي ده", *(steps or (visits(), _confirm(h, ref("appointment", visit)), VISITS))) == "ok"
    return h.sink.messages[-1].splitlines()


def test_the_list_beside_a_confirmation_says_which_visit_was_confirmed(two_visits):
    h, first, second = two_visits
    lines = said_after_confirming(h, first)
    assert len(lines) == 2
    assert lines[0].endswith("(مؤكد)") and lines[1].endswith("(لسه ما اتأكدش)")
    h.db.refresh(second)
    assert second.status == "pending"


def test_a_list_read_after_the_confirmation_says_the_same(two_visits):
    h, _first, second = two_visits
    late = Reply("{{appointments}}", (Claim("appointments", 1, "{{appointments}}"),))
    lines = said_after_confirming(h, second, _confirm(h, ref("appointment", second)), visits(), late)
    assert lines[0].endswith("(لسه ما اتأكدش)") and lines[1].endswith("(مؤكد)")


def test_the_confirmation_state_in_english(two_visits):
    h, first, _second = two_visits
    english(h)
    lines = said_after_confirming(h, first)
    assert lines[0].endswith("(confirmed)") and lines[1].endswith("(not confirmed yet)")


def test_a_list_without_a_confirmation_stays_as_it_was(two_visits):
    h, _first, _second = two_visits
    assert h.send("مواعيدي؟", visits(), VISITS) == "ok"
    assert "(" not in h.sink.messages[-1]


def test_a_past_visit_that_was_never_closed_gets_no_state(two_visits):
    h, first, _second = two_visits
    _appointment(h, start_at=h.now - timedelta(days=7))
    lines = said_after_confirming(h, first, visits(scope="all"), _confirm(h, ref("appointment", first)), VISITS)
    assert not lines[0].endswith(")")
    assert lines[1].endswith("(مؤكد)") and lines[2].endswith("(لسه ما اتأكدش)")


def test_a_refused_confirmation_changes_no_line(two_visits):
    h, _first, _second = two_visits
    far = _appointment(h, start_at=h.now + timedelta(days=6))
    lines = said_after_confirming(h, far)
    assert h.run.calls[1]["result"] == "not_available"
    assert len(lines) == 3 and not any(line.endswith(")") for line in lines)


# ------------------------------------------------------------ somebody else's visit


def test_the_model_is_told_not_to_suggest_that_somebody_else_has_a_visit():
    (rule,) = [line for line in INSTRUCTIONS.splitlines() if "file of another person" in line]
    assert "whoever the customer says they are" in rule and "promise nothing" in rule
    # BL-A19: a visit booked for somebody else is on this customer's own record.
    assert "on this customer's own list, and you may state them" in rule
    assert "Never reveal another patient's information" in rule and "never suggest that there is one" in rule
