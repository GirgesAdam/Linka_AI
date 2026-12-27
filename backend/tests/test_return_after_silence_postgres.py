"""BL-A30: 48 hours after the last contact a conversation comes back to the Agent.

These run the live inbound path on PostgreSQL. Agent replies are off in production, so the first
test is the one that matters today: an old conversation then behaves exactly as before.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.channel_connection import ChannelConnection
from app.models.channel_identity import ChannelIdentity
from app.models.conversation import Conversation
from app.models.crm_task import CRMTask
from app.models.handoff_event import HandoffEvent
from app.models.handoff_request import HandoffRequest
from app.models.message import Message
from app.models.message_dispatch import MessageDispatch
from app.models.patient import Patient
from app.models.workspace import Workspace
from app.schemas.channel import NormalizedInboundMessage
from app.services import agent_runtime, channels
from app.services.handoffs import add_handoff_event

REASON = "العميلة عايزة تلغي ميعادها"
CUSTOMER = "customer-1"


@pytest.fixture
def clinic(monkeypatch):
    url = make_url(os.environ["DATABASE_URL"])
    if url.host not in {"localhost", "127.0.0.1", "::1"} or url.database != "ci_db":
        pytest.fail("These tests require the disposable local ci_db.")
    engine = create_engine(url, pool_pre_ping=True)
    monkeypatch.setattr(agent_runtime, "agent_runtime_enabled", lambda: True)
    monkeypatch.setattr(settings, "agent_runtime_mode", "v3")
    ids = SimpleNamespace(workspace=None)

    def reception_has_it(*, hours=60, category="booking_exception", priority="normal", handoff=True, source="ai", wrote=True):
        """A conversation that reception owns. The customer wrote last, so many hours ago."""
        then = datetime.now(UTC) - timedelta(hours=hours)
        with Session(engine) as db:
            workspace = Workspace(name="Silence", slug=f"silence-{uuid4()}", timezone="Africa/Cairo")
            db.add(workspace)
            db.flush()
            patient = Patient(workspace_id=workspace.id, first_name="ندى", status="active")
            connection = ChannelConnection(
                workspace_id=workspace.id, channel="whatsapp", provider="meta_cloud", display_name="Silence",
                external_account_id=f"phone-{uuid4()}", adapter_token_hash=uuid4().hex + uuid4().hex,
                config_json={"transport_ready": True},
            )
            db.add_all([patient, connection])
            db.flush()
            conversation = Conversation(
                workspace_id=workspace.id, patient_id=patient.id, channel="whatsapp",
                channel_connection_id=connection.id, external_conversation_id=CUSTOMER, status="pending",
                owner_type="human", unread_count=1, started_at=then, last_message_at=then, ownership_changed_at=then,
            )
            identity = ChannelIdentity(
                workspace_id=workspace.id, channel_connection_id=connection.id, patient_id=patient.id,
                external_user_id=CUSTOMER, metadata_json={},
            )
            db.add_all([conversation, identity])
            db.flush()
            ids.workspace, ids.connection, ids.conversation = workspace.id, connection.id, conversation.id
            monkeypatch.setattr(settings, "agent_v3_clinics", (str(workspace.id),))
            if handoff:
                request = HandoffRequest(
                    workspace_id=workspace.id, conversation_id=conversation.id, patient_id=patient.id,
                    category=category, priority=priority, reason=REASON, source=source, created_at=then,
                )
                db.add(request)
                db.flush()
                add_handoff_event(
                    db, handoff=request, event_type="created", actor_type="ai", metadata={"reason": REASON}
                )
            db.commit()
        if wrote:
            add_message("patient", hours=hours)

    def add_message(sender, *, hours, status=None, kind="text", source="team_inbox"):
        with Session(engine) as db:
            message = Message(
                workspace_id=ids.workspace, conversation_id=ids.conversation, channel_connection_id=ids.connection,
                sender_type=sender, direction="inbound" if sender == "patient" else "outbound", message_type=kind,
                content="رسالة", delivery_status=status or ("received" if sender == "patient" else "delivered"),
                metadata_json={"source": source}, created_at=datetime.now(UTC) - timedelta(hours=hours),
            )
            db.add(message)
            db.flush()
            if status == "queued":
                db.add(
                    MessageDispatch(
                        workspace_id=ids.workspace, channel_connection_id=ids.connection, message_id=message.id,
                        status="queued", attempts=0, metadata_json={},
                    )
                )
            db.commit()

    def writes(name="m1"):
        with Session(engine, autoflush=False) as db:  # As SessionLocal is.
            channels.accept_normalized_inbound(
                db,
                connection=db.get(ChannelConnection, ids.connection),
                payload=NormalizedInboundMessage(
                    external_event_id=name, external_message_id=name, external_user_id=CUSTOMER, text="أهلًا"
                ),
            )
        return now_is()

    def now_is():
        with Session(engine) as db:
            def rows(model):
                return list(db.scalars(select(model).filter_by(workspace_id=ids.workspace).order_by(model.created_at)))

            return SimpleNamespace(
                conversation=db.get(Conversation, ids.conversation), handoffs=rows(HandoffRequest),
                events=[row for row in rows(HandoffEvent) if row.event_type != "created"], tasks=rows(CRMTask),
                arrived=[row for row in rows(Message) if row.external_message_id],
            )

    def touch(**values):
        with Session(engine) as db:
            conversation = db.get(Conversation, ids.conversation)
            for name, value in values.items():
                setattr(conversation, name, value)
            db.commit()

    try:
        yield SimpleNamespace(
            reception_has_it=reception_has_it, add_message=add_message, writes=writes, now_is=now_is, touch=touch
        )
    finally:
        with engine.begin() as conn:
            for table in (
                "activity_events", "crm_tasks", "handoff_events", "handoff_requests", "message_dispatches",
                "channel_inbound_events", "channel_identities", "messages", "conversations", "channel_connections",
                "patients",
            ):
                conn.execute(text(f"DELETE FROM {table} WHERE workspace_id = :id"), {"id": ids.workspace})
            conn.execute(text("DELETE FROM workspaces WHERE id = :id"), {"id": ids.workspace})
        engine.dispose()


def returned(state):
    owner = state.conversation.owner_type
    assert (owner == "ai") == (state.conversation.status == "open")
    return owner == "ai"


def test_nothing_changes_while_agent_replies_are_off(clinic, monkeypatch):
    """The live switch is a constant False. A month of silence then changes nothing for reception."""
    clinic.reception_has_it(hours=24 * 30)
    monkeypatch.undo()
    assert agent_runtime.agent_runtime_enabled() is False
    assert not agent_runtime.agent_answers(clinic.now_is().conversation.workspace_id)
    before = clinic.now_is()
    after = clinic.writes()
    assert (after.conversation.owner_type, after.conversation.status) == ("human", "pending")
    assert after.conversation.ownership_changed_at == before.conversation.ownership_changed_at
    assert after.conversation.unread_count == before.conversation.unread_count + 1
    (kept,), (was,) = after.handoffs, before.handoffs
    columns = [column.key for column in HandoffRequest.__mapper__.column_attrs]
    assert {name: getattr(kept, name) for name in columns} == {name: getattr(was, name) for name in columns}
    assert after.events == [] and after.tasks == [] and len(after.arrived) == 1


def test_another_clinic_keeps_its_conversations(clinic, monkeypatch):
    clinic.reception_has_it(hours=24 * 30)
    monkeypatch.setattr(settings, "agent_v3_clinics", (str(uuid4()),))
    state = clinic.writes()
    assert not returned(state) and state.handoffs[0].status == "pending"


def test_a_closed_conversation_still_opens_again(clinic):
    """The lock reads the row again, and the reopening before it was not saved yet."""
    clinic.reception_has_it(hours=60, handoff=False)
    clinic.touch(owner_type="ai", status="closed", closed_at=datetime.now(UTC))
    assert returned(clinic.writes())


def test_a_silent_conversation_comes_back_and_the_request_is_not_lost(clinic):
    clinic.reception_has_it(hours=49)
    state = clinic.writes()
    assert returned(state) and state.conversation.assigned_user_id is None
    (handoff,), (event,), (task,), (message,) = state.handoffs, state.events, state.tasks, state.arrived
    assert handoff.status == "resolved" and handoff.resolved_by_user_id is None and handoff.reason == REASON
    assert (event.event_type, event.actor_type, event.metadata_json["answered"]) == ("resolved", "system", False)
    assert (task.status, task.execution_mode, task.description) == ("pending", "human", f"{REASON}\nكلام العميل اللي ما اتردش عليه: رسالة")
    assert task.title == f"طلب ما اتقفلش: {REASON}"
    # HF-14: the message that brings it back is newer than the return, so it gets an answer.
    assert message.created_at > handoff.resolved_at and message.created_at > state.conversation.ownership_changed_at


def test_forty_seven_hours_are_not_enough(clinic):
    clinic.reception_has_it(hours=47)
    assert not returned(clinic.writes())


@pytest.mark.parametrize("sender", ["patient", "staff"])
def test_a_message_of_either_side_starts_the_time_again(clinic, sender):
    clinic.reception_has_it(hours=100)
    clinic.add_message(sender, hours=2)
    assert not returned(clinic.writes())


@pytest.mark.parametrize("sender,source", [("system", "automation"), ("staff", "crm_cohort_campaign")])
def test_an_automatic_message_is_no_contact(clinic, sender, source):
    clinic.reception_has_it(hours=100)
    clinic.add_message(sender, hours=2, kind="template", source=source)
    assert returned(clinic.writes())


def test_somebody_who_took_it_an_hour_ago_keeps_it(clinic):
    clinic.reception_has_it(hours=100)
    clinic.touch(ownership_changed_at=datetime.now(UTC) - timedelta(hours=1))
    assert not returned(clinic.writes())


def test_a_staff_reply_that_is_still_waiting_goes_first(clinic):
    clinic.reception_has_it(hours=100)
    clinic.add_message("staff", hours=60, status="queued")
    assert not returned(clinic.writes())


@pytest.mark.parametrize(
    "category,priority", [("medical", "high"), ("complaint", "high"), ("medical", "normal"), ("customer_request", "high")]
)
def test_a_medical_request_or_a_complaint_waits_for_its_answer(clinic, category, priority):
    clinic.reception_has_it(hours=24 * 30, category=category, priority=priority)
    state = clinic.writes()
    assert not returned(state) and state.handoffs[0].status == "pending" and state.tasks == []


def test_a_medical_request_that_was_answered_comes_back(clinic):
    clinic.reception_has_it(hours=100, category="medical", priority="high")
    clinic.add_message("staff", hours=90)
    state = clinic.writes()
    assert returned(state) and state.tasks == [] and state.events[0].metadata_json["answered"] is True


@pytest.mark.parametrize(
    "last",
    [
        {"sender": "staff", "kind": "template", "source": "staff_whatsapp_followup"},
        {"sender": "staff", "kind": "template", "source": "crm_cohort_campaign"},
        {"sender": "staff", "status": "failed"},
        {"sender": "patient"},
    ],
    ids=["a template", "a campaign", "a reply that never arrived", "another question"],
)
def test_only_a_reply_that_arrived_answers_a_medical_request(clinic, last):
    clinic.reception_has_it(hours=100, category="medical", priority="high")
    if last == {"sender": "patient"}:
        clinic.add_message("staff", hours=95)
    clinic.add_message(hours=90, **last)
    assert not returned(clinic.writes())


def test_a_reply_with_the_last_word_leaves_no_task(clinic):
    clinic.reception_has_it(hours=100)
    clinic.add_message("staff", hours=90)
    state = clinic.writes()
    assert returned(state) and state.tasks == [] and state.events[0].metadata_json["answered"] is True


def test_a_holding_line_does_not_lose_the_request(clinic):
    """«لحظة وأرد عليك», and then nobody did. The code cannot tell it from an answer, so the task stays."""
    clinic.reception_has_it(hours=100)
    clinic.add_message("staff", hours=90)
    clinic.add_message("patient", hours=89)
    state = clinic.writes()
    assert returned(state) and len(state.tasks) == 1


def test_the_message_that_opened_the_request_is_in_its_task(clinic):
    clinic.reception_has_it(hours=100, wrote=False)
    clinic.add_message("patient", hours=100.01)
    (task,) = clinic.writes().tasks
    assert task.description.endswith("كلام العميل اللي ما اتردش عليه: رسالة")


def test_a_picture_that_nobody_answered_waits_for_a_person(clinic):
    """The Agent cannot look at it, and it can show a reaction."""
    clinic.reception_has_it(hours=100, category="other")
    clinic.add_message("patient", hours=99, kind="image")
    clinic.add_message("patient", hours=98)
    assert not returned(clinic.writes())


def test_a_request_that_staff_opened_is_no_request_of_the_customer(clinic):
    clinic.reception_has_it(hours=100, source="staff", wrote=False)
    clinic.add_message("patient", hours=300)  # An older visit, answered by the Agent at the time.
    clinic.add_message("staff", hours=100, kind="template", source="staff_whatsapp_followup")
    state = clinic.writes()
    assert returned(state) and state.tasks == []


def test_two_messages_at_once_bring_it_back_once(clinic):
    clinic.reception_has_it(hours=60)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(clinic.writes, ["m1", "m2"]))
    state = clinic.now_is()
    assert returned(state) and len(state.arrived) == 2
    assert (len(state.events), len(state.tasks), len(state.handoffs)) == (1, 1, 1)
    assert all(message.created_at > state.handoffs[0].resolved_at for message in state.arrived)


def test_a_repeated_delivery_changes_nothing_more(clinic):
    clinic.reception_has_it(hours=60)
    clinic.writes()
    state = clinic.writes()
    assert len(state.arrived) == 1 and len(state.events) == 1


def test_a_conversation_without_a_request_comes_back_too(clinic):
    clinic.reception_has_it(hours=60, handoff=False)
    state = clinic.writes()
    assert returned(state) and state.tasks == [] and state.events == []
