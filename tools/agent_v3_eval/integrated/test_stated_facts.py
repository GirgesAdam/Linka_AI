"""Package offer prices, Pulse balances and appointment dates stated from tool results.

Owner decision, 22 December 2026. The values come from claims that the backend
renders. A number the model types itself is still refused, and what is left to pay
on a package still goes to reception.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import INSTRUCTIONS, Call, Claim, Reply
from app.agent_v3.reply import _PLACEHOLDERS
from app.models.appointment_additional_service import AppointmentAdditionalService
from app.models.clinic_inventory import ClinicLaserDevice
from app.models.pulse_billing import PatientPulsePack
from app.models.service import Service
from app.models.service_package_offer import ServicePackageOffer
from app.models.workspace import Workspace
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_text03_authority import (
    EXTERNAL_APPOINTMENTS,
    assert_handed_off,
    integrate,
    refusal,
)
from tools.agent_v3_eval.integrated.test_w1 import (
    HOLD,
    _new_package,
    financial_rows,
    handoff_count,
)
from tools.agent_v3_eval.integrated.test_wp13_behavior import (
    _appointment,
    _other_patient,
)


def status_call(*, service=None, offers=False, pulses=False):
    return Call(
        "get_package_status",
        {
            "service_ref": service,
            "include_offers": offers,
            "include_refund_quotes": False,
            "include_pulse_details": pulses,
        },
    )


def visits(*, scope="upcoming", limit=10):
    return Call(
        "list_appointments",
        {"scope": scope, "status": None, "from_date": None, "to_date": None, "max_results": limit},
    )


def state(kind, source=0):
    placeholder = "{{" + kind + "}}"
    return Reply(placeholder, (Claim(kind, source, placeholder),))


def said(h, *steps, customer="ممكن التفاصيل؟"):
    assert h.send(customer, *steps) == "ok", h.run.calls
    return h.sink.messages[-1]


def refused(h, call, kind):
    """The claim fails twice, so the customer gets the reception message and no value."""
    assert h.send("ممكن التفاصيل؟", call, state(kind), state(kind)) == "blocked"
    assert h.sink.messages == [HOLD]
    assert handoff_count(h) == 1


@pytest.fixture
def customer(booking_chat):
    """A new customer, so the seeded visits and packages do not mix in."""
    h = booking_chat
    h.patient = _other_patient(h, "Facts")
    h.patient.preferred_language = "ar"
    h.c.patient_id = h.patient.id
    h.db.commit()
    return h


def english(h):
    h.patient.preferred_language = "en"
    h.db.commit()


def service(h, slug="laser-hair-removal"):
    return h.db.scalars(select(Service).filter_by(workspace_id=h.c.workspace_id, slug=slug)).one()


def device(h, name):
    row = ClinicLaserDevice(
        workspace_id=h.c.workspace_id, device_key=f"facts-{name.lower()}", name=name, is_active=True
    )
    h.db.add(row)
    h.db.flush()
    return row


def offer(h, sessions, price_minor, *, slug="laser-hair-removal", on=None, active=True, currency="EGP"):
    h.db.add(
        ServicePackageOffer(
            workspace_id=h.c.workspace_id,
            service_id=service(h, slug).id,
            device_key=on.device_key if on else None,
            device_name=on.name if on else None,
            sessions_count=sessions,
            price_minor=price_minor,
            currency=currency,
            is_active=active,
        )
    )
    h.db.commit()


# The balance of pulses is read on the real day, so these must not run out while the tests are in use.
def pulses(h, on, count, *, patient=None, expires=date(2099, 12, 31)):
    h.db.add(
        PatientPulsePack(
            workspace_id=h.c.workspace_id,
            patient_id=(patient or h.patient).id,
            device_key=on.device_key,
            device_name=on.name,
            pulses_purchased=count,
            sale_price_minor=100000,
            currency="EGP",
            purchased_at=datetime(2026, 1, 1, tzinfo=UTC),
            expires_at=expires,
            status="active",
        )
    )
    h.db.commit()


# ------------------------------------------------------------------- package offer prices


def test_offers_are_listed_with_sessions_and_price(customer):
    h = customer
    name = service(h).name
    offer(h, 11, 1100050)
    offer(h, 5, 700000)
    offer(h, 2, 300000, on=device(h, "Candela"))
    offer(h, 3, 100, active=False)
    money = financial_rows(h.db)
    call = status_call(service=ref("service", service(h)), offers=True)
    assert said(h, call, state("package_offers")) == (
        f"- {name}: ٥ جلسات بسعر ٧٠٠٠ جنيه\n"
        f"- {name}: ١١ جلسة بسعر ١١٠٠٠.٥ جنيه\n"
        f"- {name} (Candela): جلستين بسعر ٣٠٠٠ جنيه"
    )
    assert financial_rows(h.db) == money


def test_one_offer_fits_inside_an_english_sentence(customer):
    h = customer
    english(h)
    offer(h, 1, 150000)
    placeholder = "{{package_offers}}"
    reply = Reply(f"We have {placeholder}.", (Claim("package_offers", 0, placeholder),))
    call = status_call(service=ref("service", service(h)), offers=True)
    assert said(h, call, reply) == f"We have {service(h).name}: 1 session for 1500 EGP."


def test_only_the_asked_service_is_listed(customer):
    h = customer
    offer(h, 5, 700000)
    offer(h, 4, 990000, slug="hydrafacial")
    text = said(h, status_call(service=ref("service", service(h)), offers=True), state("package_offers"))
    assert "٧٠٠٠" in text and "٩٩٠٠" not in text


def test_offers_need_the_offer_read(customer):
    h = customer
    offer(h, 5, 700000)
    refused(h, status_call(service=ref("service", service(h))), "package_offers")


def test_another_clinic_offer_is_never_listed(customer):
    h = customer
    other = h.db.scalars(select(Workspace).filter_by(slug="w1-b")).one()
    foreign = h.db.scalars(select(Service).filter_by(workspace_id=other.id, slug="laser-hair-removal")).one()
    h.db.add(
        ServicePackageOffer(
            workspace_id=other.id, service_id=foreign.id, sessions_count=9, price_minor=990000,
            currency="EGP", is_active=True,
        )
    )
    offer(h, 5, 700000)
    text = said(h, status_call(service=ref("service", service(h)), offers=True), state("package_offers"))
    assert "٧٠٠٠" in text and "٩٩٠٠" not in text


def test_a_long_list_is_refused_and_never_cut(customer):
    h = customer
    for sessions in range(3, 14):
        offer(h, sessions, sessions * 100000)
    refused(h, status_call(service=ref("service", service(h)), offers=True), "package_offers")


def test_what_is_left_to_pay_is_still_not_stated(customer):
    """The offer list is about new packages. The unpaid package stays with reception."""
    h = customer
    _new_package(h)
    h.db.commit()
    offer(h, 5, 700000)
    text = said(h, status_call(service=ref("service", service(h)), offers=True), state("package_offers"))
    assert "٥٠٠٠" not in text and "5000" not in text
    owed = Reply("باقي على حضرتك 5000 جنيه.")
    assert h.send("باقي عليا كام؟", status_call(), owed, owed) == "blocked"
    assert "5000" not in "".join(h.sink.messages)


# ------------------------------------------------------------------------- Pulse balances


def test_pulse_balance_per_device_counts_only_what_is_usable(customer):
    h = customer
    candela, gentle = device(h, "Candela"), device(h, "Gentle")
    pulses(h, candela, 1000)
    pulses(h, candela, 500)
    pulses(h, candela, 777, expires=date(2026, 6, 1))
    pulses(h, gentle, 7)
    pulses(h, gentle, 333, patient=_other_patient(h, "Somebody else"))
    money = financial_rows(h.db)
    assert said(h, status_call(pulses=True), state("pulse_balances")) == "- Candela: ١٥٠٠ نبضة\n- Gentle: ٧ نبضات"
    assert financial_rows(h.db) == money


def test_pulse_balance_in_english(customer):
    h = customer
    english(h)
    pulses(h, device(h, "Candela"), 1000)
    assert said(h, status_call(pulses=True), state("pulse_balances")) == "Candela: 1000 pulses"


def test_no_balance_has_no_number_to_state(customer):
    refused(customer, status_call(pulses=True), "pulse_balances")


def test_pulse_balance_is_not_stated_when_another_system_owns_payments(customer):
    h = customer
    pulses(h, device(h, "Candela"), 1000)
    integrate(h, mode="hybrid")
    refused(h, status_call(pulses=True), "pulse_balances")


# ---------------------------------------------------------------------- appointment dates


def test_own_appointments_show_date_time_branch_and_doctor(customer):
    h = customer
    english(h)
    first = _appointment(h, start_at=datetime(2026, 12, 17, 16, 30, tzinfo=UTC), status="confirmed")
    _appointment(h, start_at=datetime(2026, 12, 20, 8, 0, tzinfo=UTC))
    _appointment(h, start_at=datetime(2026, 12, 18, 9, 0, tzinfo=UTC), patient_id=_other_patient(h).id)
    text = said(h, visits(), state("appointments"))
    lines = text.splitlines()
    # Cairo is two hours ahead of UTC in December.
    assert len(lines) == 2
    assert f": Thursday 17/12/2026 at 18:30, {h.branch.name}, with " in lines[0]
    assert ": Sunday 20/12/2026 at 10:00, " in lines[1]
    assert "18/12/2026" not in text
    h.db.refresh(first)
    assert first.status == "confirmed"


def test_every_service_of_a_visit_is_listed_in_arabic(customer):
    h = customer
    visit = _appointment(h, start_at=datetime(2026, 12, 17, 16, 0, tzinfo=UTC))
    extra = service(h, "hydrafacial")
    h.db.add(
        AppointmentAdditionalService(
            workspace_id=h.c.workspace_id,
            appointment_id=visit.id,
            service_id=extra.id,
            service_name=extra.name,
            unit_price_minor=180000,
            currency="EGP",
        )
    )
    h.db.commit()
    text = said(h, visits(), state("appointments"))
    assert f" + {extra.name}: الخميس ١٧/١٢/٢٠٢٦ الساعة ١٨:٠٠، {h.branch.name}" in text
    assert "\n" not in text


def test_a_cancelled_visit_never_reads_as_coming(customer):
    h = customer
    english(h)
    _appointment(h, start_at=h.now + timedelta(days=2), status="cancelled")
    _appointment(h, start_at=h.now + timedelta(days=3))
    lines = said(h, visits(scope="all"), state("appointments")).splitlines()
    assert lines[0].endswith("(cancelled)")
    assert not lines[1].endswith(")")


def test_a_list_that_reached_its_limit_says_there_may_be_more(customer):
    h = customer
    english(h)
    for days in (2, 3, 4):
        _appointment(h, start_at=h.now + timedelta(days=days))
    assert said(h, visits(limit=2), state("appointments")).endswith("There may be other appointments.")
    assert "other appointments" not in said(h, visits(limit=5), state("appointments"))


def test_context_is_not_a_source_for_dates(customer):
    h = customer
    _appointment(h, start_at=h.now + timedelta(days=2))
    refused(h, Call("get_customer_context", {}), "appointments")


def test_dates_are_not_stated_when_another_system_owns_appointments(customer):
    h = customer
    _appointment(h, start_at=h.now + timedelta(days=2))
    integrate(h, mode="external_api", policy=EXTERNAL_APPOINTMENTS)
    assert refusal(h, visits()) == "appointments_owned_externally"
    assert h.send("ميعادي إمتى؟", visits()) == "blocked"
    assert_handed_off(h)


# ------------------------------------------------------------------ the model is told how


def test_instructions_name_every_claim_with_its_placeholder():
    for kind, placeholder in _PLACEHOLDERS.items():
        if kind != "booking_confirmed":  # Only the backend confirms a booking.
            assert f"{kind} {placeholder}" in INSTRUCTIONS, kind
    assert "booking_confirmed" not in INSTRUCTIONS
    assert "{{proposal}}" in INSTRUCTIONS
