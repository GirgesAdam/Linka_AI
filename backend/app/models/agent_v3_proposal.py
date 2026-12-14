from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, UUIDPrimaryKeyMixin


class V3BookingProposal(UUIDPrimaryKeyMixin, Base):
    """Immutable, customer-specific booking terms plus lifecycle evidence."""

    __tablename__ = "v3_booking_proposals"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_v3_booking_proposals_workspace_id_id"),
        CheckConstraint(
            "proposal_type = 'booking'",
            name="v3_booking_proposal_type",
        ),
        CheckConstraint(
            "status IN ('ready_for_approval','superseded','expired','conflict','executed')",
            name="v3_booking_proposal_status",
        ),
        CheckConstraint("expires_at > created_at", name="v3_booking_proposal_expiry"),
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposals_conversation",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "patient_id"],
            ["patients.workspace_id", "patients.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposals_patient",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "appointment_id"],
            ["appointments.workspace_id", "appointments.id"],
            ondelete="RESTRICT",
            name="fk_v3_booking_proposals_appointment",
        ),
        Index(
            "ix_v3_booking_proposals_task_status",
            "workspace_id",
            "conversation_id",
            "task_id",
            "status",
            "created_at",
        ),
        Index(
            "ix_v3_booking_proposals_expiry",
            "workspace_id",
            "expires_at",
            "status",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(nullable=False)
    patient_id: Mapped[UUID] = mapped_column(nullable=False)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("v3_tasks.id", ondelete="SET NULL"), nullable=True)
    proposal_type: Mapped[str] = mapped_column(String(24), nullable=False, default="booking")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ready_for_approval")
    terms: Mapped[dict] = mapped_column(JSON, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    appointment_id: Mapped[UUID | None] = mapped_column(nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmation_message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )


class V3BookingProposalDisplay(UUIDPrimaryKeyMixin, Base):
    """Immutable evidence that one exact proposal fingerprint was displayed."""

    __tablename__ = "v3_booking_proposal_displays"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "id",
            name="uq_v3_booking_proposal_displays_workspace_id_id",
        ),
        UniqueConstraint(
            "workspace_id",
            "proposal_id",
            name="uq_v3_booking_proposal_displays_proposal",
        ),
        UniqueConstraint("message_id", name="uq_v3_booking_proposal_displays_message"),
        ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposal_displays_conversation",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "proposal_id"],
            ["v3_booking_proposals.workspace_id", "v3_booking_proposals.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposal_displays_proposal",
        ),
        ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposal_displays_message",
        ),
        Index(
            "ix_v3_booking_proposal_displays_scope",
            "workspace_id",
            "conversation_id",
            "displayed_at",
        ),
    )

    workspace_id: Mapped[UUID] = mapped_column(nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(nullable=False)
    proposal_id: Mapped[UUID] = mapped_column(nullable=False)
    message_id: Mapped[UUID] = mapped_column(nullable=False)
    proposal_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    displayed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
