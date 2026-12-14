"""Allowlisted trace fields only. Never store model arguments, free text or exceptions."""

from uuid import UUID

from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPrimaryKeyMixin


class Run(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "v3_runs"
    workspace_id: Mapped[UUID]
    conversation_id: Mapped[UUID]
    inbound_id: Mapped[UUID]
    model: Mapped[str]
    prompt_version: Mapped[str]
    calls: Mapped[list] = mapped_column(JSON)
    latency_ms: Mapped[int]
    outcome: Mapped[str]
