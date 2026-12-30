"""TEXT-03: branch resolution from the last attended visit (OD-18, OD-23, BL I5).

G-T24 to G-T28 and H-T25 to H-T28. FakeModel scripts the wording. These tests
prove what the backend supplies and refuses, not how the model interprets a message.
"""

from datetime import timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Call, Reply
from app.agent_v3.tasks import Update
from app.agent_v3.tools.registry import Gate
from app.models.agent_v3_proposal import V3BookingProposal
from app.models.appointment import Appointment
from app.models.branch import Branch
from app.models.patient import Patient
from app.models.service import Service
from app.models.workspace import Workspace
from sqlalchemy import func, select

from tools.agent_v3_eval.integrated.test_w1 import (
    _display_booking_proposal,
    availability,
)
from tools.agent_v3_eval.integrated.test_wp13_behavior import (
    _appointment,
    _other_patient,
)

CONTEXT = Call("get_customer_context", {})


@pytest.fixture
def visitor(booking_chat):
    """A customer without any seeded history, in a clinic with several branches."""
    h = booking_chat
    patient = _other_patient(h, "Visitor")
    h.c.patient_id = patient.id
    h.db.commit()
    h.branches = {
        row.code: row
        for row in h.db.scalars(
            select(Branch).where(Branch.workspace_id == h.c.workspace_id, Branch.is_active)
        )
    }
    assert len(h.branches) > 1
    return h


def visit(h, code, *, days_ago, status="completed", patient_id=None, key=None):
    row = _appointment(
        h, start_at=h.now - timedelta(days=days_ago), status=status, patient_id=patient_id
    )
    row.branch_id = h.branches[code].id
    row.idempotency_key = key
    h.db.commit()
    return row


def gate(h):
    return Gate(
        h.db,
        h.db.get(Workspace, h.c.workspace_id),
        h.c,
        h.db.get(Patient, h.c.patient_id),
        h.now,
    )


def last_branch(h):
    # execute() also validates the published result contract.
    return gate(h).execute(CONTEXT)["data"]["last_attended_branch"]


def expected(h, code):
    branch = h.branches[code]
    return {"branch_ref": ref("branch", branch), "name": branch.name}


def booking_rows(h):
    return tuple(
        h.db.scalar(select(func.count()).select_from(model).where(model.patient_id == h.c.patient_id))
        for model in (Appointment, V3BookingProposal)
    )


def test_unnamed_branch_uses_last_attended_branch_in_the_proposal(visitor):
    h = visitor
    visit(h, "new-cairo", days_ago=60)
    visit(h, "nasr-city", days_ago=10)
    h.base = None

    def in_last_branch(ctx, results):
        h.base = {"branch_ref": results[0]["data"]["last_attended_branch"]["branch_ref"]}
        return availability(h, "20:00")

    assert (
        h.send(
            "عايزة أحجز ليزر الخميس الساعة ٨ بالليل",
            CONTEXT,
            in_last_branch,
            Reply("الموعد متاح في نفس الفرع اللي زرته آخر مرة.", update=Update(source=1)),
        )
        == "ok"
    )
    proposal = _display_booking_proposal(h)
    assert proposal.terms["branch_name"] == h.branches["nasr-city"].name
    assert h.branches["nasr-city"].name in h.sink.messages[-1]


@pytest.mark.parametrize("status", ["completed", "checked_in", "in_progress"])
def test_last_attended_branch_wins_over_preferred_branch(visitor, status):
    h = visitor
    visit(h, "nasr-city", days_ago=10, status=status)
    h.db.get(Patient, h.c.patient_id).preferred_branch_id = h.branches["new-cairo"].id
    h.db.commit()
    assert last_branch(h) == expected(h, "nasr-city")


@pytest.mark.parametrize("status", ["cancelled", "no_show", "rescheduled", "confirmed", "pending"])
def test_newer_booking_without_attendance_is_not_a_visit(visitor, status):
    h = visitor
    visit(h, "nasr-city", days_ago=10)
    visit(h, "new-cairo", days_ago=1, status=status)
    assert last_branch(h) == expected(h, "nasr-city")


def test_no_attendance_asks_for_the_branch_even_with_a_preference(visitor):
    h = visitor
    visit(h, "nasr-city", days_ago=3, status="no_show")
    h.db.get(Patient, h.c.patient_id).preferred_branch_id = h.branches["new-cairo"].id
    h.db.commit()
    before = booking_rows(h)

    def without_branch(ctx, results):
        assert results[0]["data"]["last_attended_branch"] is None
        h.base = {"branch_ref": None}
        return availability(h, "20:00")

    def ask(ctx, results):
        assert results[1]["outcome"] == "needs_clarification"
        assert results[1]["error"]["code"] == "branch_required"
        return Reply("تحب تحجز في أنهي فرع؟")

    assert h.send("عايزة أحجز ليزر الخميس الساعة ٨ بالليل", CONTEXT, without_branch, ask) == "ok"
    assert booking_rows(h) == before


def test_inactive_last_branch_is_not_offered_or_replaced(visitor):
    h = visitor
    visit(h, "new-cairo", days_ago=60)
    visit(h, "nasr-city", days_ago=10)
    h.branches["nasr-city"].is_active = False
    h.db.commit()
    # An older active branch is not a silent substitute. The customer is asked.
    assert last_branch(h) is None


@pytest.mark.parametrize(
    "code",
    [
        "new-cairo",  # no doctor there performs the service
        "nasr-city",  # the service exists, but not on this weekday
    ],
)
def test_unsuitable_last_branch_is_reported_without_moving_to_another(visitor, code):
    h = visitor
    visit(h, code, days_ago=10)
    before = booking_rows(h)
    botox = h.db.scalars(
        select(Service).filter_by(workspace_id=h.c.workspace_id, slug="botox")
    ).one()
    h.item = {"service_ref": ref("service", botox), "doctor_ref": None, "device_ref": None}

    # Control: a different branch really is free at this exact time.
    h.base = {"branch_ref": ref("branch", h.branches["sheikh-zayed"])}
    free = gate(h).execute(availability(h, "18:00"))
    assert free["data"]["exact_slot_available"] is True

    def in_last_branch(ctx, results):
        assert results[0]["data"]["last_attended_branch"] == expected(h, code)
        h.base = {"branch_ref": results[0]["data"]["last_attended_branch"]["branch_ref"]}
        return availability(h, "18:00")

    def ask(ctx, results):
        data = results[1]["data"] or {}
        assert not data.get("exact_slot_available")
        assert data.get("exact_slot") is None
        return Reply("الخدمة مش متاحة في الفرع ده في الميعاد ده. تحب فرع تاني؟")

    assert h.send("عايزة أحجز بوتوكس الخميس الساعة ٦ بالليل", CONTEXT, in_last_branch, ask) == "ok"
    assert booking_rows(h) == before


def test_imported_history_is_not_branch_evidence(visitor):
    # The historical import stores every visit on the clinic's primary branch.
    h = visitor
    visit(h, "nasr-city", days_ago=30)
    visit(h, "new-cairo", days_ago=2, key="historical:appointment:synthetic-1")
    assert last_branch(h) == expected(h, "nasr-city")


def test_only_imported_history_means_unknown(visitor):
    visit(visitor, "new-cairo", days_ago=2, key="historical:appointment:synthetic-2")
    assert last_branch(visitor) is None


def test_other_customer_visits_are_never_used(visitor):
    other = _other_patient(visitor, "Someone else")
    visit(visitor, "nasr-city", days_ago=1, patient_id=other.id)
    assert last_branch(visitor) is None
