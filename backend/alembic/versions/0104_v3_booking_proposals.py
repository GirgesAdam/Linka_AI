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
    op.get_bind().exec_driver_sql(
        """
        CREATE FUNCTION protect_v3_booking_proposal_terms() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
               OR NEW.conversation_id IS DISTINCT FROM OLD.conversation_id
               OR NEW.patient_id IS DISTINCT FROM OLD.patient_id
               OR NEW.proposal_type IS DISTINCT FROM OLD.proposal_type
               OR NEW.terms::jsonb IS DISTINCT FROM OLD.terms::jsonb
               OR NEW.fingerprint IS DISTINCT FROM OLD.fingerprint
               OR NEW.created_at IS DISTINCT FROM OLD.created_at
               OR NEW.expires_at IS DISTINCT FROM OLD.expires_at
            THEN
                RAISE EXCEPTION 'V3 booking proposal terms are immutable'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER v3_booking_proposals_immutable_terms
        BEFORE UPDATE ON v3_booking_proposals
        FOR EACH ROW EXECUTE FUNCTION protect_v3_booking_proposal_terms()
        """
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
    op.get_bind().exec_driver_sql(
        """
        CREATE FUNCTION protect_v3_booking_proposal_display() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'V3 booking proposal display evidence is immutable'
                USING ERRCODE = '23514';
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER v3_booking_proposal_displays_immutable
        BEFORE UPDATE ON v3_booking_proposal_displays
        FOR EACH ROW EXECUTE FUNCTION protect_v3_booking_proposal_display()
        """
    )
    op.execute("ALTER TABLE v3_booking_proposal_displays ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON v3_booking_proposal_displays FROM anon, authenticated")


def downgrade():
    op.execute(
        "DROP TRIGGER IF EXISTS v3_booking_proposal_displays_immutable ON v3_booking_proposal_displays"
    )
    op.execute("DROP FUNCTION IF EXISTS protect_v3_booking_proposal_display()")
    op.execute(
        "DROP TRIGGER IF EXISTS v3_booking_proposals_immutable_terms ON v3_booking_proposals"
    )
    op.execute("DROP FUNCTION IF EXISTS protect_v3_booking_proposal_terms()")
    op.drop_table("v3_booking_proposal_displays")
    op.drop_table("v3_booking_proposals")
