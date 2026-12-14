"""Allowlisted trace fields only. Never store model arguments, free text or exceptions."""

from uuid import UUID

from sqlalchemy import ForeignKeyConstraint, JSON, UniqueConstraint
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


def summarize(name, result):
    """Store only calculated values and counts, never arbitrary model or customer text."""
    data = result["data"] or {}
    if name == "find_availability":
        return dict(
            resolution=data.get("resolution", {}).get("status"),
            exact=data.get("exact_slot_available"),
            windows=len(data.get("dynamic_windows", [])),
            choices=len(data.get("device_options", [])),
        )
    if name == "quote_services":
        return dict(prices_minor=[q["price_minor"] for q in data.get("quotes", [])])
    if name == "handoff_to_reception":
        return dict(status=data.get("status"))
    return {key: len(value) for key, value in data.items() if isinstance(value, list)}
