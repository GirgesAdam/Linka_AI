"""TEXT-03: scenarios the backend already refuses or hands to reception.

T29, G-T23, I15-T15 and V3-SCOPE-20. FakeModel scripts the wording. These tests
prove which facts and writes are out of reach, not how the model explains it.
"""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Reply
from app.agent_v3.tools.registry import CONTRACTS
from app.models.appointment import Appointment
from app.models.clinic_inventory import ClinicLaserDevice
from app.models.pulse_billing import PatientPulsePack

from tools.agent_v3_eval.integrated.test_text03_branch import booking_rows, gate
from tools.agent_v3_eval.integrated.test_w1 import (
    HOLD,
    LIST,
    _booking_plan_call,
    _booking_task,
    _display_booking_proposal,
    _new_package,
    financial_rows,
    handoff,
    handoff_count,
)
from tools.agent_v3_eval.integrated.test_wp13_behavior import OK, _appointment


def status_call(*, pulses=False):
    return Call(
        "get_package_status",
        {
            "service_ref": None,
            "include_offers": False,
            "include_refund_quotes": False,
            "include_pulse_details": pulses,
        },
    )


# ------------------------------------------------------------------- T29 Pulse request


@pytest.fixture
def pulse_owner(booking_chat):
    h = booking_chat
    device = ClinicLaserDevice(
        workspace_id=h.c.workspace_id, device_key="pulse-device", name="Candela", is_active=True
    )
    h.db.add(device)
    h.db.flush()
    h.pack = PatientPulsePack(
        workspace_id=h.c.workspace_id,
        patient_id=h.c.patient_id,
        device_key=device.device_key,
        device_name=device.name,
        pulses_purchased=1000,
        sale_price_minor=100000,
        currency="EGP",
        purchased_at=datetime(2026, 1, 1, tzinfo=UTC),
        expires_at=date(2099, 12, 31),  # Read on the real day.
        status="active",
    )
    h.db.add(h.pack)
    h.db.commit()
    return h


def test_pulse_request_books_without_choosing_pulse_billing(pulse_owner):
    h = pulse_owner
    money = financial_rows(h.db)
    _booking_task(h)

    def explain(ctx, results):
        assert results[0]["data"]["pulse_balances"][0]["remaining_pulses"] == 1000
        return Reply("الاستقبال هو اللي بيحدد استخدام النبضات وقت الزيارة. تحبي نكمل الحجز؟")

    assert h.send("احجزيلي على النبضات بتاعتي", status_call(pulses=True), explain) == "ok"
    proposal = _display_booking_proposal(h)
    assert "pulse" not in json.dumps(proposal.terms).lower()
    assert h.click() == "ok"

    h.db.refresh(proposal)
    booked = h.db.get(Appointment, proposal.appointment_id)
    assert booked.billing_context == "standard"
    assert not booked.laser_pulses_used
    assert financial_rows(h.db) == money


@pytest.mark.parametrize("choice", [{"billing_context": "pulse_prepaid"}, {"pulse_pack_ref": "pulse_pack"}])
def test_pulse_billing_cannot_be_passed_to_the_plan(pulse_owner, choice):
    h = pulse_owner
    _booking_task(h)
    before, money = booking_rows(h), financial_rows(h.db)
    plan = _booking_plan_call(h)
    if "pulse_pack_ref" in choice:
        choice = {"pulse_pack_ref": ref("pulse_pack", h.pack)}
    plan.arguments.update(choice)
    assert h.send("استخدمي النبضات", plan, OK) == "failed"
    assert booking_rows(h) == before
    assert financial_rows(h.db) == money


# ------------------------------------------------- G-T23 package payment is not a fact


@pytest.fixture
def unpaid_package(booking_chat):
    """A visit settled by a package whose own price is not collected."""
    h = booking_chat
    h.package = _new_package(h)
    visit = _appointment(h, start_at=h.now - timedelta(days=3), status="completed")
    visit.payment_status = "paid"
    visit.billing_context = "package_prepaid"
    h.db.commit()
    return h


def test_no_tool_states_what_was_paid_for_a_package(unpaid_package):
    h = unpaid_package
    for call in (Call("get_customer_context", {}), LIST, status_call()):
        seen = json.dumps(gate(h).execute(call), ensure_ascii=False).lower()
        for hidden in ("paid", "amount", "due", "500000", "package_prepaid"):
            assert hidden not in seen, (call.name, hidden)
    # The one payment field in the contracts can only say that V3 collected nothing.
    schemas = json.dumps(CONTRACTS)
    assert schemas.count('"payment_status": {') == schemas.count('"payment_status": {"type": "string", "enum": ["not_collected"]')
    assert "amount_paid" not in schemas


def test_package_balance_question_goes_to_reception(unpaid_package):
    h = unpaid_package
    money = financial_rows(h.db)
    assert h.send("أنا كده دفعت تمن الباقة كله؟", status_call(), handoff(), OK) == "handoff"
    assert handoff_count(h) == 1
    assert financial_rows(h.db) == money


def test_package_balance_amount_cannot_be_stated(unpaid_package):
    h = unpaid_package
    amount = Reply("باقي عليكي 5000 جنيه من الباقة.")
    assert h.send("باقي عليا كام؟", status_call(), amount, amount) == "blocked"
    assert h.sink.messages == [HOLD]


# ------------------------------------- I15-T15 and V3-SCOPE-20 rooms and one-off leave


@pytest.mark.parametrize(
    "customer",
    ["عايزة نفس الأوضة الكبيرة بتاعة المرة اللي فاتت", "دكتورة مريم إجازة يوم الخميس؟"],
)
def test_room_and_leave_requests_go_to_reception(booking_chat, customer):
    h = booking_chat
    before, money = booking_rows(h), financial_rows(h.db)
    assert h.send(customer, handoff(), OK) == "handoff"
    assert handoff_count(h) == 1
    assert booking_rows(h) == before
    assert financial_rows(h.db) == money


def test_no_tool_offers_room_or_leave_facts(booking_chat):
    # BL-A11 adds no source for either, so there is nothing to infer from.
    names = set()

    def collect(schema):
        if isinstance(schema, dict):
            names.update(schema.get("properties", {}))
            for value in schema.values():
                collect(value)
        elif isinstance(schema, list):
            for value in schema:
                collect(value)

    collect([[t["input_schema"], t["result_schema"]] for t in CONTRACTS.values()])
    assert not [name for name in names if "room" in name or "leave" in name or "vacation" in name]
    assert set(gate(booking_chat).catalog) == {"service", "branch", "doctor", "device"}
