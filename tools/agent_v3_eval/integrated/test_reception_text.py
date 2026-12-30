"""BL-A22: what reception reads about a customer is in Arabic and names the records.

The backend takes the references out and writes its own reasons, so these tests measure
that completely. The Arabic of a reason that the model writes is measured only by a live run.
"""

from datetime import timedelta

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import INSTRUCTIONS
from app.agent_v3.runtime import _HANDOFF_REASONS
from app.models.crm_task import CRMTask
from app.models.handoff_request import HandoffRequest
from app.models.service import Service
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_text03_branch import gate
from tools.agent_v3_eval.integrated.test_w1 import handoff
from tools.agent_v3_eval.integrated.test_wp13_behavior import OK, _appointment, _support
from tools.agent_v3_eval.pilot_grading import unclear_for_reception


def reason(h, written):
    assert h.send("عندي سؤال", with_args(handoff(), reason=written)) == "handoff"
    return h.db.scalars(select(HandoffRequest.reason).filter_by(conversation_id=h.c.id)).one()


def task(h, **changes):
    assert h.send("عندي مشكلة", lambda c, r: with_args(_support(h)(c, r), **changes), OK) == "ok"
    return h.db.scalars(select(CRMTask).where(CRMTask.conversation_id == h.c.id)).one()


@pytest.fixture
def face(booking_chat):
    return booking_chat.db.scalars(
        select(Service).filter_by(workspace_id=booking_chat.c.workspace_id, slug="hydrafacial")
    ).one()


def test_a_handoff_names_the_service(booking_chat, face):
    assert reason(booking_chat, f"العميل بيسأل عن {ref('service', face)}") == f"العميل بيسأل عن {face.name}"


def test_a_handoff_that_is_only_a_reference_still_reaches_reception(booking_chat, face):
    assert reason(booking_chat, ref("message", face)) == "العميل محتاج رد من الريسبشن."


def test_the_notes_of_a_handoff_are_saved_with_names(booking_chat, face):
    """BL-A23. They were dropped before, so reception had the reason alone."""
    h, key = booking_chat, ref("service", face)
    call = with_args(
        handoff(key), summary=f"العميل سأل عن {key} وعايز حد يكلمه", missing_information=["اليوم المناسب"]
    )
    assert h.send("عايز أكلم حد", call) == "handoff"
    row = h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id)).one()
    assert row.context_json["summaries"] == [
        f"العميل سأل عن {face.name} وعايز حد يكلمه", "اللي وصل للعميل: رسالة التحويل بس.",
    ]
    assert row.context_json["missing_information"] == ["اليوم المناسب"]
    assert row.context_json["linked_records"] == [face.name]
    assert key not in str(row.context_json)


def test_the_customer_never_gets_the_notes(booking_chat):
    h = booking_chat
    assert h.send("عايز أكلم حد", with_args(handoff(), summary="ملخص للفريق بس")) == "handoff"
    assert "ملخص للفريق بس" not in h.sink.messages[-1]
    status = gate(h).get_request_status(None, "all")
    assert "ملخص للفريق بس" not in str(status)


def test_a_complaint_reads_in_arabic(booking_chat):
    row = task(booking_chat, summary="استنى كتير في الريسبشن", details=None)
    assert (row.title, row.description) == ("شكوى: استنى كتير في الريسبشن", "استنى كتير في الريسبشن")


def test_a_request_about_a_visit_gives_its_day(booking_chat):
    h = booking_chat
    visit = _appointment(h, start_at=h.now + timedelta(days=2))
    h.db.commit()
    row = task(h, topic="other", summary="سؤال عن الزيارة", details=None, related_ref=ref("appointment", visit))
    assert ref("appointment", visit) not in row.description
    assert row.description.splitlines()[-1].startswith("بخصوص: ميعاد يوم ")


def test_the_reasons_that_the_backend_writes_are_clear_too():
    assert unclear_for_reception([text for _, text in _HANDOFF_REASONS.values()], []) == []


def test_the_model_is_told_who_reads_it():
    assert "Reception reads what you write in handoff_to_reception and create_support_request." in INSTRUCTIONS
