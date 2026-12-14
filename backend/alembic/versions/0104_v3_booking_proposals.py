"""Immutable V3 booking proposals and display evidence."""

import sqlalchemy as sa

from alembic import op

revision = "0104_v3_booking_proposals"
down_revision = "0103_v3_turns"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "v3_booking_proposals",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("workspace_id", sa.Uuid, nullable=False),
        sa.Column("conversation_id", sa.Uuid, nullable=False),
        sa.Column("patient_id", sa.Uuid, nullable=False),
        sa.Column("task_id", sa.Uuid, nullable=True),
        sa.Column("proposal_type", sa.String(24), nullable=False, server_default="booking"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ready_for_approval"),
        sa.Column("terms", sa.JSON, nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_message_id", sa.Uuid, nullable=True),
        sa.Column("appointment_id", sa.Uuid, nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmation_message_id", sa.Uuid, nullable=True),
        sa.UniqueConstraint("workspace_id", "id", name="uq_v3_booking_proposals_workspace_id_id"),
        sa.CheckConstraint("proposal_type = 'booking'", name="ck_v3_booking_proposals_type"),
        sa.CheckConstraint(
            "status IN ('ready_for_approval','superseded','expired','conflict','executed')",
            name="ck_v3_booking_proposals_status",
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_v3_booking_proposals_expiry"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposals_conversation",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "patient_id"],
            ["patients.workspace_id", "patients.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposals_patient",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "appointment_id"],
            ["appointments.workspace_id", "appointments.id"],
            ondelete="RESTRICT",
            name="fk_v3_booking_proposals_appointment",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["v3_tasks.id"],
            ondelete="SET NULL",
            name="fk_v3_booking_proposals_task",
        ),
        sa.ForeignKeyConstraint(
            ["approval_message_id"],
            ["messages.id"],
            ondelete="SET NULL",
            name="fk_v3_booking_proposals_approval_message",
        ),
        sa.ForeignKeyConstraint(
            ["confirmation_message_id"],
            ["messages.id"],
            ondelete="SET NULL",
            name="fk_v3_booking_proposals_confirmation_message",
        ),
    )
    op.create_index(
        "ix_v3_booking_proposals_task_status",
        "v3_booking_proposals",
        ["workspace_id", "conversation_id", "task_id", "status", "created_at"],
    )
    op.create_index(
        "ix_v3_booking_proposals_expiry",
        "v3_booking_proposals",
        ["workspace_id", "expires_at", "status"],
    )
    op.execute("ALTER TABLE v3_booking_proposals ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON v3_booking_proposals FROM anon, authenticated")

    op.create_table(
        "v3_booking_proposal_displays",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("workspace_id", sa.Uuid, nullable=False),
        sa.Column("conversation_id", sa.Uuid, nullable=False),
        sa.Column("proposal_id", sa.Uuid, nullable=False),
        sa.Column("message_id", sa.Uuid, nullable=False),
        sa.Column("proposal_fingerprint", sa.String(64), nullable=False),
        sa.Column("displayed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "workspace_id", "id", name="uq_v3_booking_proposal_displays_workspace_id_id"
        ),
        sa.UniqueConstraint(
            "workspace_id", "proposal_id", name="uq_v3_booking_proposal_displays_proposal"
        ),
        sa.UniqueConstraint("message_id", name="uq_v3_booking_proposal_displays_message"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposal_displays_conversation",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "proposal_id"],
            ["v3_booking_proposals.workspace_id", "v3_booking_proposals.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposal_displays_proposal",
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            ondelete="CASCADE",
            name="fk_v3_booking_proposal_displays_message",
        ),
    )
    op.create_index(
        "ix_v3_booking_proposal_displays_scope",
        "v3_booking_proposal_displays",
        ["workspace_id", "conversation_id", "displayed_at"],
    )
    op.execute("ALTER TABLE v3_booking_proposal_displays ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON v3_booking_proposal_displays FROM anon, authenticated")


def downgrade():
    op.drop_table("v3_booking_proposal_displays")
    op.drop_table("v3_booking_proposals")
