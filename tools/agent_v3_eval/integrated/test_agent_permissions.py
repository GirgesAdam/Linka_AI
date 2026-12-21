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
