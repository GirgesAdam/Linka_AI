"""Ownership checks on the disposable W1 PostgreSQL database."""
from datetime import timedelta

import pytest
from app.agent_v3.model_gateway import Reply
from app.services.conversation_ownership import return_to_ai, transfer_to_human

from tools.agent_v3_eval.integrated.test_wp13_behavior import _crm_tasks, _support


@pytest.mark.parametrize("backwards", [False, True])
def test_epoch_survives_round_trip(chat, backwards):
    original = chat.c.ownership_changed_at
    clock = original - timedelta(days=int(backwards))
    transfer_to_human(chat.c, now=clock)
    chat.db.commit()
    chat.db.refresh(chat.c)
    human = chat.c.ownership_changed_at
    return_to_ai(chat.c, now=clock)
    chat.db.commit()
    chat.db.refresh(chat.c)
    assert original < human < chat.c.ownership_changed_at


def test_delayed_support_call_is_silent(booking_chat):
    chat = booking_chat

    def delayed(ctx, results):
        transfer_to_human(chat.c, now=chat.now)
        chat.db.flush()
        return _support(chat)(ctx, results)

    assert chat.send("support", delayed, Reply("Done")) == "suppressed"
    assert len(chat.model.contexts) == 1
    assert not chat.sink.messages
    assert not _crm_tasks(chat)


@pytest.mark.parametrize("mode", ["handback", "missing", "copied"])
def test_inbound_must_prove_current_ownership(chat, mode):
    from app.agent_v3.model_gateway import FakeModel
    from app.models.message import Message

    from tools.agent_v3_eval.integrated import persist_inbound

    chat.inbound = Message(
        workspace_id=chat.c.workspace_id, conversation_id=chat.c.id,
        sender_type="patient", direction="inbound", delivery_status="received",
        content="Yes", created_at=chat.now,
    )
    persist_inbound(chat.db, chat.inbound)
    if mode == "handback":
        transfer_to_human(chat.c, now=chat.now)
        return_to_ai(chat.c, now=chat.now)
    else:
        origin = chat.inbound.metadata_json["v3_origin"]
        chat.inbound.metadata_json = {} if mode == "missing" else {
            "v3_origin": {**origin, "message": str(chat.c.id)}
        }
    chat.db.commit()
    assert chat.replay(FakeModel(Reply("stale"))) == "suppressed"
    assert not chat.model.contexts and not chat.sink.messages
    assert chat.send("new", Reply("fresh")) == "ok"


def test_display_before_handback_cannot_authorize_new_booking(booking_chat):
    from tools.agent_v3_eval.integrated.test_w1 import (
        _appointment_count,
        _booking_task,
        _display_booking_proposal,
        _execute_call,
    )

    chat = booking_chat
    before = _appointment_count(chat)
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    transfer_to_human(chat.c, now=chat.now)
    return_to_ai(chat.c, now=chat.now)
    chat.db.commit()
    assert chat.send("Yes", _execute_call(chat, proposal), Reply("Please reconfirm")) == "ok"
    assert chat.run.calls[-1]["result"] == "conflict"
    chat.db.refresh(proposal)
    assert proposal.status == "ready_for_approval"
    assert _appointment_count(chat) == before
