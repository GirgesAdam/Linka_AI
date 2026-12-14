"""Only validated availability requests may supply W1 booking constraints."""

from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, JSON, DateTime, select
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPrimaryKeyMixin
from app.models.agent_v3_proposal import V3BookingProposal


class Task(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "v3_tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status in ('open','paused','completed','expired')",
            name="task_status",
        ),
        Index(
            "ix_v3_tasks_scope",
            "workspace_id",
            "conversation_id",
            "status",
            "last_activity",
        ),
    )
    workspace_id: Mapped[UUID]
    conversation_id: Mapped[UUID]
    goal: Mapped[str]
    status: Mapped[str]
    entities: Mapped[dict] = mapped_column(JSON)
    constraints: Mapped[dict] = mapped_column(JSON)
    last_activity: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    goal: Literal["booking"] = "booking"
    status: Literal["open", "paused", "completed"] = "open"
    source: int = Field(ge=0)
    task_ref: str | None = None


def load_tasks(db, c, now):
    rows = db.scalars(
        select(Task)
        .where(
            Task.workspace_id == c.workspace_id,
            Task.conversation_id == c.id,
            Task.status.in_(("open", "paused", "expired")),
        )
        .order_by(Task.last_activity.desc())
    ).all()
    expired = [
        row
        for row in rows
        if row.status != "expired" and now - row.last_activity >= timedelta(days=7)
    ]
    return rows, expired


def apply_update(db, c, proposal, active, requests, now):
    name, args, result = requests[proposal.source]
    if name != "find_availability" or result["outcome"] not in {
        "ok",
        "needs_choice",
        "needs_clarification",
        "not_available",
    }:
        raise ValueError("invalid task source")
    if proposal.task_ref is not None:
        task = active[proposal.task_ref]
    else:
        if proposal.status != "open":
            raise ValueError("new task must be open")
        task = Task(workspace_id=c.workspace_id, conversation_id=c.id, goal=proposal.goal)
        db.add(task)
    new_entities = {k: v for k, v in args.items() if k.endswith("_ref") and v is not None}
    new_constraints = {
        k: args[k]
        for k in ("requested_date", "requested_time", "date_range")
        if args[k] is not None
    }
    if (
        task.id is not None
        and (
            task.entities != new_entities
            or task.constraints != new_constraints
            or task.status != proposal.status
        )
    ):
        active_proposals = db.scalars(
            select(V3BookingProposal)
            .where(
                V3BookingProposal.workspace_id == c.workspace_id,
                V3BookingProposal.conversation_id == c.id,
                V3BookingProposal.task_id == task.id,
                V3BookingProposal.status == "ready_for_approval",
            )
            .with_for_update()
        ).all()
        for existing in active_proposals:
            existing.status = "superseded"
            existing.superseded_at = now
    task.status = proposal.status
    task.last_activity = now
    task.entities = new_entities
    task.constraints = new_constraints
