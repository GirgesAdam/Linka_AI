"""TEXT-03: external clinic authority (E-T12, E-T13, E-T14; BL IN-01, IN-02, IN-06, IN-08).

V3 reads and writes Linka's own tables. It must not do that for a clinic whose
source is elsewhere, and must fail visibly when the source cannot be resolved.
"""

from datetime import timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Claim, Reply
from app.agent_v3.reply import HOLD, NOT_BOOKED_YET
from app.models.clinic_integration import ClinicIntegration
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_w1 import (
    PRICE,
    PRICE_TEMPLATE,
    _appointment_count,
    _booking_task,
    _display_booking_proposal,
    _latest_booking_proposal,
    _new_package,
    availability,
    financial_rows,
    handoff_count,
)
from tools.agent_v3_eval.integrated.test_wp13_behavior import _appointment, _confirm

EXTERNAL_APPOINTMENTS = {"appointments": {"owner": "external"}}
PRICE_REPLY = Reply(PRICE_TEMPLATE, (Claim("price", 0, "{{price}}"),))


def integrate(h, *, mode, adapter="tia_database", status="active", config=None, policy=None):
    row = h.db.scalar(select(ClinicIntegration).filter_by(workspace_id=h.c.workspace_id))
    if row is None:
        row = ClinicIntegration(workspace_id=h.c.workspace_id)
        h.db.add(row)
    row.mode, row.adapter_key, row.status = mode, adapter, status
    row.config_json, row.authority_policy_json = config or {}, policy or {}
    h.db.commit()


def assert_handed_off(h, text=HOLD):
    assert handoff_count(h) == 1
    assert h.sink.messages[-1] == text
    assert h.run.calls[-1]["result"] == "handoff_required"


def refusal(h, call):
    """Error code of a direct backend call. The runtime stops before the model sees it."""
    result = gate(h).execute(call)
    assert result["outcome"] == "handoff_required"
    assert result["data"] is None
    return result["error"]["code"]


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        ({"mode": "external_api", "policy": EXTERNAL_APPOINTMENTS}, "appointments_owned_externally"),
        (
            {"mode": "external_api", "adapter": "prototype_external", "config": {"prototype_dataset": {}}},
            "clinic_source_not_local",
        ),
    ],
)
def test_read_only_source_never_gets_a_local_booking(booking_chat, setup, code):
    h = booking_chat
    integrate(h, **setup)
    before = _appointment_count(h)
    call = availability(h, "20:00")
    assert refusal(h, call) == code
    assert h.send("عايزة أحجز ليزر الخميس الساعة ٨ بالليل", call) == "blocked"
    assert_handed_off(h)
    assert _appointment_count(h) == before


def test_catalog_answers_continue_when_only_appointments_are_external(booking_chat):
    h = booking_chat
    integrate(h, mode="external_api", policy=EXTERNAL_APPOINTMENTS)
    assert h.send("بكام الليزر؟", h.quote, PRICE_REPLY) == "ok"
    assert h.sink.messages[-1] == PRICE


def test_authority_change_after_display_blocks_the_confirmed_booking(booking_chat):
    h = booking_chat
    _booking_task(h)
    proposal = _display_booking_proposal(h)
    integrate(h, mode="hybrid", policy=EXTERNAL_APPOINTMENTS)
    before, money = _appointment_count(h), financial_rows(h.db)
    assert h.click() == "blocked"
    assert_handed_off(h, f"{HOLD} {NOT_BOOKED_YET[0]}")
    h.db.refresh(proposal)
    assert proposal.appointment_id is None
    assert _appointment_count(h) == before
    assert financial_rows(h.db) == money


def test_attendance_is_not_confirmed_locally_for_an_external_owner(booking_chat):
    h = booking_chat
    appointment = _appointment(h, start_at=h.now + timedelta(days=1))
    integrate(h, mode="external_api", policy=EXTERNAL_APPOINTMENTS)
    assert h.send("أكد حضوري", _confirm(h, ref("appointment", appointment))) == "blocked"
    assert_handed_off(h)
    h.db.refresh(appointment)
    assert appointment.status == "pending"


@pytest.mark.parametrize(
    "setup",
    [
        {"mode": "tia_native", "status": "paused"},
        {"mode": "external_api", "status": "setup_required"},
        {"mode": "external_api", "adapter": "not_installed"},
        {"mode": "hybrid", "adapter": "postgres_readonly"},  # no approved configuration or secret
    ],
)
def test_unknown_or_inactive_source_fails_without_a_local_fallback(booking_chat, setup):
    h = booking_chat
    integrate(h, **setup)
    assert refusal(h, h.quote) == "clinic_source_unavailable"
    assert h.send("بكام الليزر؟", h.quote) == "blocked"
    assert_handed_off(h)


def test_malformed_authority_policy_fails_closed(booking_chat):
    h = booking_chat
    integrate(h, mode="hybrid", policy={"appointments": {"owner": "somebody"}})
    call = availability(h, "20:00")
    assert refusal(h, call) == "clinic_authority_invalid"
    assert h.send("عايزة أحجز ليزر الخميس الساعة ٨ بالليل", call) == "blocked"
    assert_handed_off(h)


def test_hybrid_books_locally_and_leaves_external_payments_alone(booking_chat):
    h = booking_chat
    # Hybrid default: Linka owns appointments, the external system owns payments.
    integrate(h, mode="hybrid")
    before, money = _appointment_count(h), financial_rows(h.db)
    _booking_task(h)
    _display_booking_proposal(h)
    assert h.click() == "ok"
    assert _latest_booking_proposal(h).status == "executed"
    assert _appointment_count(h) == before + 1
    assert financial_rows(h.db) == money


def test_refund_estimate_needs_reception_when_payments_are_external(booking_chat):
    h = booking_chat
    _new_package(h)
    h.db.commit()
    call = Call(
        "get_package_status",
        {"service_ref": None, "include_offers": False, "include_refund_quotes": True, "include_pulse_details": False},
    )

    (quote,) = gate(h).execute(call)["data"]["refund_quotes"]
    assert quote["quote_status"] == "available"
    integrate(h, mode="hybrid")
    (quote,) = gate(h).execute(call)["data"]["refund_quotes"]
    assert quote["quote_status"] == "requires_human_review"
    assert quote["estimated_refund_minor"] is None
