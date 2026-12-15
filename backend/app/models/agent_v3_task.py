from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKeyConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPrimaryKeyMixin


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
