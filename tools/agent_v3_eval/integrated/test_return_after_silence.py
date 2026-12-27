"""BL-A30: what the Agent sees when a conversation comes back by itself.

backend/tests/test_return_after_silence_postgres.py proves when it comes back.
"""

from datetime import timedelta

import pytest
from app.agent_v3.model_gateway import Call
from app.models.crm_task import CRMTask
from app.models.handoff_request import HandoffRequest
from app.services.handoffs import return_after_silence
from sqlalchemy import select

from tools.agent_v3_eval.integrated.test_customer_wording import with_args
from tools.agent_v3_eval.integrated.test_long_history import seen_after
from tools.agent_v3_eval.integrated.test_unconfirmed_booking import (  # noqa: F401
    OK,
    codes,
    rule,
    shown,
)
from tools.agent_v3_eval.integrated.test_w1 import _appointment_count, handoff


@pytest.fixture
def silent(shown):  # noqa: F811
    """Booking details were on the screen, reception got the conversation, and three days passed."""
    h = shown
    asked = with_args(handoff(), category="booking_exception", reason="العميلة عايزة تنقل ميعادها")
    assert h.send("ممكن حد يكلمني؟", asked) == "handoff"
    # The handoff takes the real clock, and this conversation has its own.
    h.c.ownership_changed_at = h.now
    h.db.scalars(select(HandoffRequest).filter_by(conversation_id=h.c.id)).one().created_at = h.now
    h.db.commit()
    h.now += timedelta(days=3)
    assert return_after_silence(h.db, conversation=h.c, now=h.now)
    h.db.commit()
    return h


def test_the_agent_answers_and_knows_that_nobody_finished_it(silent):
    context = seen_after(silent, "أنا رجعت")
    assert context["closed_request"]["finished"] is False
    assert context["closed_request"]["reason"] == "العميلة عايزة تنقل ميعادها"


def test_old_booking_details_do_not_come_back(silent):
    """HF-15: the plan from before is not used again. A button lives a day and a booking request two."""
    h = silent
    context = seen_after(h, "أهلًا")
    assert context["unconfirmed_booking"] is None
    assert not [task for task in context["tasks"] if task["status"] != "expired"]
    assert h.click(h.old) == "ok"
    assert codes(h)[0] == ("execute_proposal", "conflict") and _appointment_count(h) == h.count


def test_the_status_of_an_unfinished_request_is_not_done(silent):
    seen = []

    def look(ctx, results):
        seen.extend(results[0]["data"]["requests"])
        return OK

    asked = Call("get_request_status", {"request_ref": None, "request_kind": "all"})
    assert silent.send("نقلتوا الميعاد؟", asked, look) == "ok"
    # The closed handoff would read as done. Only the task that reception still has is listed.
    (request,) = seen
    assert (request["kind"], request["status"]) == ("support_task", "pending")
    assert "العميلة عايزة تنقل ميعادها" in request["summary"]


def test_the_agent_learns_when_reception_finishes_the_task(silent):
    task = silent.db.scalars(select(CRMTask).filter_by(conversation_id=silent.c.id)).one()
    task.status = "completed"
    silent.db.commit()
    assert seen_after(silent, "اتنقل؟")["closed_request"]["finished"] is True


def test_it_does_not_come_back_twice(silent):
    assert not return_after_silence(silent.db, conversation=silent.c, now=silent.now + timedelta(days=9))


def test_the_model_is_told_what_an_unfinished_request_means():
    line = rule("context.closed_request is the last request that left reception")
    assert "say that it was done only when a tool or a message with from=reception shows it" in line and "only when they still need it" in line
    # The code cannot read a medical question that came while reception had the conversation (CORE-02).
    assert "read the customer's messages that got no reply: a medical question among them goes to reception now" in line
