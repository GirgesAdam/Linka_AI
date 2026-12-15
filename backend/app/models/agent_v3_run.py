from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKeyConstraint, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPrimaryKeyMixin


class Run(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "v3_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["inbound_id"],
            ["messages.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "workspace_id",
            "conversation_id",
            "inbound_id",
            name="uq_v3_turn",
        ),
    )

    workspace_id: Mapped[UUID]
    conversation_id: Mapped[UUID]
    inbound_id: Mapped[UUID]
    model: Mapped[str]
    prompt_version: Mapped[str]
    calls: Mapped[list] = mapped_column(JSON)
    latency_ms: Mapped[int]
    outcome: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
