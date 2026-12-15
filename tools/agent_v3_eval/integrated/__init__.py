"""Offline runner for the real W1 facade, with a scripted gateway only."""

from datetime import timedelta
from uuid import uuid4

from app.agent_v3.model_gateway import Call, FakeModel
from app.agent_v3.records import Run
from app.agent_v3.reply import TestSink
from app.models.message import Message
from app.services.agent_runtime import run_v3_test_turn
from sqlalchemy import select


class ConversationRunner:
    def __init__(self, db, c, now):
        self.db, self.c, self.now = db, c, now
        self.sink = TestSink()
        self.flags = []

    def send(self, customer, *steps, ambiguous=False):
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
            external_message_id=str(uuid4()),
            created_at=self.now,
        )
        self.db.add(self.inbound)
        self.db.commit()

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
        )
        self.run = self.db.scalars(
            select(Run).filter_by(inbound_id=self.inbound.id)
        ).one()
        assert outcome == "duplicate" or self.run.outcome == outcome
        return outcome
