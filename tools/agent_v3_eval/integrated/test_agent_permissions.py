"""Ownership checks on the disposable W1 PostgreSQL database."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from queue import Queue
from time import monotonic

import pytest
from app.agent_v3.context import ref
from app.agent_v3.model_gateway import Reply
from app.agent_v3.tools.registry import Gate, OwnershipLost
from app.models.activity_event import ActivityEvent
from app.models.agent_v3_proposal import V3BookingProposal
from app.models.appointment import Appointment
from app.models.conversation import Conversation
from app.models.crm_task import CRMTask
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.services.conversation_ownership import (
    lock_conversation_ownership,
    return_to_ai,
    transfer_to_human,
)
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from tools.agent_v3_eval.integrated import ConversationRunner
from tools.agent_v3_eval.integrated.test_w1 import (
    LIST,
    _appointment_count,
    _booking_plan_call,
    _booking_task,
    _display_booking_proposal,
    _execute_call,
    handoff,
)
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


@pytest.mark.parametrize("mode", ["handback", "missing", "copied", "delayed"])
def test_inbound_must_prove_current_ownership(chat, mode):
    from app.agent_v3.model_gateway import FakeModel

    from tools.agent_v3_eval.integrated import persist_inbound

    chat.inbound = Message(
        workspace_id=chat.c.workspace_id,
        conversation_id=chat.c.id,
        sender_type="patient",
        direction="inbound",
        delivery_status="received",
        content="Yes",
        created_at=chat.now,
    )
    persist_inbound(chat.db, chat.inbound)
    if mode == "delayed":
        chat.inbound.created_at = chat.c.ownership_changed_at - timedelta(seconds=1)
    elif mode == "handback":
        transfer_to_human(chat.c, now=chat.now)
        return_to_ai(chat.c, now=chat.now)
    else:
        origin = chat.inbound.metadata_json["v3_origin"]
        chat.inbound.metadata_json = (
            {} if mode == "missing" else {"v3_origin": {**origin, "message": str(chat.c.id)}}
        )
    chat.db.commit()
    assert chat.replay(FakeModel(Reply("stale"))) == "suppressed"
    assert not chat.model.contexts and not chat.sink.messages
    assert chat.send("new", Reply("fresh")) == "ok"


def test_display_before_handback_cannot_authorize_new_booking(booking_chat):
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


@pytest.fixture
def committed_chat(booking_chat):
    # The ordinary chat fixture wraps its commits in an invisible outer transaction.
    engine = booking_chat.db.get_bind().engine
    with Session(engine, expire_on_commit=False) as db:
        c = Conversation(
            workspace_id=booking_chat.c.workspace_id,
            # The outer fixture holds a foreign-key KEY SHARE on its own patient.
            patient_id=db.scalar(
                select(Appointment.patient_id)
                .where(
                    Appointment.workspace_id == booking_chat.c.workspace_id,
                    Appointment.patient_id != booking_chat.c.patient_id,
                )
                .limit(1)
            ),
            channel="whatsapp",
            started_at=booking_chat.now,
            ownership_changed_at=booking_chat.now,
        )
        db.add(c)
        db.commit()
        cid = c.id
        runner = ConversationRunner(db, c, booking_chat.now)
        runner.base, runner.item = booking_chat.base, booking_chat.item
        try:
            yield runner
        finally:
            db.rollback()
            tasks = select(CRMTask.id).where(CRMTask.conversation_id == cid)
            db.execute(delete(ActivityEvent).where(ActivityEvent.entity_id.in_(tasks)))
            db.execute(delete(CRMTask).where(CRMTask.conversation_id == cid))
            db.execute(delete(Conversation).where(Conversation.id == cid))
            db.commit()


def _take_over(db, cid, *, hand_back=False):
    current = db.scalar(
        select(Conversation).where(Conversation.id == cid).with_for_update(nowait=True)
    )
    transfer_to_human(current)
    db.commit()
    if hand_back:
        db.refresh(current, with_for_update=True)
        return_to_ai(current)
        db.commit()


@pytest.mark.parametrize(
    "point", ["model", "read", "dispatch", "regeneration", "timeout", "handback"]
)
def test_reception_wins_before_mutation(committed_chat, monkeypatch, point):
    chat = committed_chat
    engine, cid = chat.db.get_bind(), chat.c.id
    taken = []

    def take():
        with Session(engine) as staff:
            _take_over(staff, cid, hand_back=point == "handback")
            taken.append(True)

    def late(ctx, results):
        take()
        if point == "timeout":
            raise TimeoutError
        return Reply("stale")

    steps = [late]
    if point in {"dispatch", "read"}:
        execute = Gate.execute

        def race(gate, call):
            if point == "dispatch":
                take()
            result = execute(gate, call)
            if point == "read":
                take()
            return result

        monkeypatch.setattr(Gate, "execute", race)
        steps = [LIST if point == "read" else _support(chat), Reply("stale")]
    elif point == "regeneration":
        steps = [Reply("500"), late]
    assert chat.send("help", *steps) == "suppressed"
    assert taken == [True] and not chat.sink.messages
    assert len(chat.model.contexts) == (2 if point == "regeneration" else 1)
    with Session(engine) as verify:
        assert verify.get(Conversation, cid).owner_type == (
            "ai" if point == "handback" else "human"
        )
        assert not verify.scalar(
            select(Message.id).filter_by(conversation_id=cid, direction="outbound")
        )
        assert not verify.scalar(select(HandoffRequest.id).filter_by(conversation_id=cid))
        assert not verify.scalar(select(CRMTask.id).filter_by(conversation_id=cid))


def _wait_for_blocker(observer, waiting, blocker):
    deadline = monotonic() + 10  # Test watchdog only. The lock graph decides ordering.
    while monotonic() < deadline:
        if blocker in observer.scalar(text("SELECT pg_blocking_pids(:pid)"), {"pid": waiting}):
            return
    pytest.fail("Expected conversation lock wait was never observed")


@pytest.mark.parametrize(
    "operation", ["consent", "attendance", "plan", "execute", "support", "handoff"]
)
def test_direct_write_waits_on_conversation_first(committed_chat, operation):
    chat = committed_chat
    _booking_task(chat)
    proposal = _display_booking_proposal(chat)
    engine, cid, patient_id = chat.db.get_bind(), chat.c.id, chat.c.patient_id
    wid, mid, proposal_id = chat.c.workspace_id, chat.inbound.id, proposal.id
    appointment = chat.db.scalar(
        select(Appointment).filter_by(workspace_id=wid, patient_id=patient_id)
    )
    appointment_id = appointment.id
    old_status = appointment.status
    old_consent = chat.db.get(Patient, patient_id).marketing_consent
    message_ref = ref("message", chat.inbound)
    actions = {
        "consent": (
            "record_contact_preference",
            {
                "preference": "marketing_consent",
                "value": not old_consent,
                "customer_request_message_ref": message_ref,
            },
        ),
        "attendance": (
            "confirm_attendance",
            {
                "appointment_ref": ref("appointment", appointment),
                "customer_request_message_ref": message_ref,
            },
        ),
        "plan": ("plan_booking", _booking_plan_call(chat).arguments),
        "execute": (
            "execute_proposal",
            {"proposal_ref": ref("proposal", proposal), "approval_message_ref": message_ref},
        ),
        "support": ("create_support_request", _support(chat)(None, None).arguments),
        "handoff": ("handoff_to_reception", handoff().arguments),
    }
    name, arguments = actions[operation]
    chat.db.commit()

    pids = Queue()

    def attempt():
        with Session(engine) as agent:
            agent.execute(text("SET LOCAL lock_timeout = '4s'"))
            pids.put(agent.scalar(text("SELECT pg_backend_pid()")))
            gate = Gate(
                agent,
                agent.get(Workspace, wid),
                agent.get(Conversation, cid),
                agent.get(Patient, patient_id),
                chat.now,
                agent.get(Message, mid),
            )
            with pytest.raises(OwnershipLost):
                getattr(gate, name)(**arguments)
            agent.commit()  # Even a caller that commits after refusal cannot persist a mutation.

    with ThreadPoolExecutor(max_workers=1) as pool, Session(engine) as staff:
        current = lock_conversation_ownership(staff, workspace_id=wid, conversation_id=cid)
        staff_pid = staff.scalar(text("SELECT pg_backend_pid()"))
        transfer_to_human(current)
        staff.flush()
        future = pool.submit(attempt)
        with Session(engine) as observer:
            _wait_for_blocker(observer, pids.get(timeout=10), staff_pid)
            for model, key in [
                (Patient, patient_id),
                (Appointment, appointment_id),
                (V3BookingProposal, proposal_id),
            ]:
                assert observer.get(model, key, with_for_update={"nowait": True})
        staff.commit()
        future.result()
    with Session(engine) as verify:
        assert verify.get(Conversation, cid).owner_type == "human"
        assert verify.get(Patient, patient_id).marketing_consent == old_consent
        assert verify.get(Appointment, appointment_id).status == old_status
        assert verify.get(V3BookingProposal, proposal_id).status == "ready_for_approval"
        assert not verify.scalar(select(CRMTask.id).filter_by(conversation_id=cid))
        assert not verify.scalar(select(HandoffRequest.id).filter_by(conversation_id=cid))


@pytest.mark.parametrize("fail", [False, True])
def test_reception_waits_for_atomic_write(committed_chat, monkeypatch, fail):

    from app.agent_v3.tools import registry
    from sqlalchemy import event

    chat = committed_chat
    engine, cid, wid = chat.db.get_bind(), chat.c.id, chat.c.workspace_id
    timestamps, pids = {}, Queue()

    @event.listens_for(chat.db, "after_commit")
    def committed(session):
        if not session.in_nested_transaction() and "locked" in timestamps:
            timestamps.setdefault("release", monotonic())

    @event.listens_for(chat.db, "after_rollback")
    def rolled_back(session):
        if "locked" in timestamps:
            timestamps.setdefault("release", monotonic())

    def measure(*args, **kwargs):
        row = lock_conversation_ownership(*args, **kwargs)
        timestamps.setdefault("locked", monotonic())
        return row

    monkeypatch.setattr(registry, "lock_conversation_ownership", measure)

    def receive():
        with Session(engine) as staff:
            pids.put(staff.scalar(text("SELECT pg_backend_pid()")))
            timestamps["request"] = monotonic()
            current = lock_conversation_ownership(staff, workspace_id=wid, conversation_id=cid)
            timestamps["acquired"] = monotonic()
            transfer_to_human(current)
            staff.commit()

    with ThreadPoolExecutor(max_workers=1) as pool:
        futures = []

        def after_write(ctx, results):
            assert results[0]["outcome"] == "ok"
            agent_pid = chat.db.scalar(text("SELECT pg_backend_pid()"))
            futures.append(pool.submit(receive))
            with Session(engine) as observer:
                _wait_for_blocker(observer, pids.get(timeout=10), agent_pid)
                assert not observer.scalar(select(CRMTask.id).filter_by(conversation_id=cid))
            timestamps["blocked"] = monotonic()
            if fail:
                raise TimeoutError
            return Reply("Done")

        outcome = chat.send("help", _support(chat), after_write)
        futures[0].result()
    assert (
        timestamps["locked"]
        <= timestamps["request"]
        <= timestamps["blocked"]
        <= timestamps["acquired"]
    )
    held = 1000 * (timestamps["release"] - timestamps["locked"])
    wait = 1000 * (timestamps["acquired"] - timestamps["request"])
    print(f"fail={fail} lock held ~{held:.2f} ms, reception wait {wait:.2f} ms")
    assert outcome == ("suppressed" if fail else "ok")
    assert chat.sink.messages == ([] if fail else ["Done"])
    with Session(engine) as verify:
        assert verify.get(Conversation, cid).owner_type == "human"
        assert len(verify.scalars(select(CRMTask).filter_by(conversation_id=cid)).all()) == int(
            not fail
        )
        assert not verify.scalar(select(HandoffRequest.id).filter_by(conversation_id=cid))


def test_commit_failure_removes_sink_output(committed_chat, monkeypatch):
    from app.agent_v3.model_gateway import FakeModel

    from tools.agent_v3_eval.integrated import persist_inbound

    chat = committed_chat
    chat.inbound = Message(
        workspace_id=chat.c.workspace_id,
        conversation_id=chat.c.id,
        sender_type="patient",
        direction="inbound",
        delivery_status="received",
        content="help",
        created_at=chat.now,
    )
    persist_inbound(chat.db, chat.inbound)

    def fail_commit():
        raise RuntimeError("commit failed")

    with monkeypatch.context() as patch:
        patch.setattr(chat.db, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="commit failed"):
            chat.replay(FakeModel(_support(chat), Reply("Done")))
    chat.db.rollback()
    assert not chat.sink.messages and not _crm_tasks(chat)


def test_takeover_during_reply_render_prevents_task_and_message(committed_chat, monkeypatch):
    from app.agent_v3 import runtime
    from app.agent_v3.tasks import Task, Update

    from tools.agent_v3_eval.integrated.test_w1 import availability

    chat = committed_chat
    original = runtime.render_reply
    cid = chat.c.id

    def render(*args, **kwargs):
        reply = original(*args, **kwargs)
        with Session(chat.db.get_bind()) as staff:
            _take_over(staff, cid)
        return reply

    monkeypatch.setattr(runtime, "render_reply", render)
    assert (
        chat.send("Book", availability(chat, "20:00"), Reply("OK", update=Update(source=0)))
        == "suppressed"
    )
    assert not chat.sink.messages
    with Session(chat.db.get_bind()) as verify:
        assert verify.get(Conversation, cid).owner_type == "human"
        assert not verify.scalar(select(Task.id).filter_by(conversation_id=cid))
        assert not verify.scalar(
            select(Message.id).filter_by(conversation_id=cid, direction="outbound")
        )
