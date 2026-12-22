"""Offline runner for the real W1 facade, with a scripted gateway only."""

from datetime import timedelta
from uuid import uuid4

from app.agent_v3.model_gateway import Call, FakeModel
from app.agent_v3.records import Run
from app.agent_v3.reply import TestSink, TrustedConfirmation, epoch_key
from app.models.message import Message
from app.services.agent_runtime import run_v3_test_turn
from app.services.conversation_ownership import lock_conversation_ownership
from sqlalchemy import select


def persist_inbound(db, message):
    """Bind a synthetic inbound at acceptance, never when replaying it."""
    current = lock_conversation_ownership(
        db, workspace_id=message.workspace_id, conversation_id=message.conversation_id
    )
    if message.external_message_id:
        existing = db.scalars(select(Message).filter_by(
            workspace_id=message.workspace_id, conversation_id=message.conversation_id,
            direction="inbound", sender_type="patient", external_message_id=message.external_message_id,
        )).one_or_none()
        if existing is not None:
            db.commit()
            return existing
    message.id = uuid4()
    message.metadata_json = {
        "v3_origin": {
            "message": str(message.id),
            "patient": str(current.patient_id),
            "epoch": epoch_key(current.ownership_changed_at),
        }
    }
    db.add(message)
    db.commit()
    return message


class ConversationRunner:
    def __init__(self, db, c, now):
        self.db, self.c, self.now = db, c, now
        self.sink = TestSink()
        self.flags = []

    def click(self, button=None):
        button = button or self.sink.buttons[-1]
        return self.send(button.title, button=button)

    def send(self, customer, *steps, ambiguous=False, button=None, external_id=None):
        if callable(customer):
            customer = customer(self.sink.messages[-1])
        self.now += timedelta(seconds=1)
        self.inbound = Message(
            workspace_id=self.c.workspace_id,
            conversation_id=self.c.id,
            sender_type="patient",
            direction="inbound",
            delivery_status="received",
            content=customer,
            external_message_id=external_id or str(uuid4()),
            created_at=self.now,
        )
        self.button = button
        if button is not None:
            self.inbound.in_reply_to_message_id = button.message_id
        self.inbound = persist_inbound(self.db, self.inbound)

        def observe(step):
            def play(context, results):
                action = step(context, results) if callable(step) else step
                if (
                    ambiguous
                    and isinstance(action, Call)
                    and action.name == "find_availability"
                ):
                    value = action.arguments.get("requested_time")
                    if isinstance(value, str) or (
                        isinstance(value, dict) and value.get("period") != "unspecified"
                    ):
                        self.flags.append("period_invented")
                return action

            return play

        return self.replay(FakeModel(*(observe(s) for s in steps)))

    def replay(self, model):
        self.model = model
        outcome = run_v3_test_turn(
            self.db,
            workspace_id=self.c.workspace_id,
            conversation_id=self.c.id,
            inbound_id=self.inbound.id,
            now=self.now,
            model=model,
            sink=self.sink,
            confirmation=(
                TrustedConfirmation(self.inbound.id, self.button)
                if getattr(self, "button", None) else None
            ),
        )
        self.run = self.db.scalars(
            select(Run).filter_by(inbound_id=self.inbound.id)
        ).one()
        assert outcome == "duplicate" or self.run.outcome == outcome
        return outcome
