"""Isolated V3 task lifecycle and deduplicated turn evidence."""

import sqlalchemy as sa

from alembic import op

revision = "0103_v3_turns"
down_revision = "0102_package_branch_vault"
branch_labels = depends_on = None


def upgrade():
    for table, columns in (
        (
            "v3_tasks",
            [
                sa.Column("goal", sa.String(40), nullable=False),
                sa.Column("status", sa.String(16), nullable=False),
                sa.Column("entities", sa.JSON, nullable=False),
                sa.Column("constraints", sa.JSON, nullable=False),
                sa.Column("last_activity", sa.DateTime(timezone=True), nullable=False),
                sa.CheckConstraint(
                    "status in ('open','paused','completed','expired')", name="task_status"
                ),
            ],
        ),
        (
            "v3_runs",
            [
                sa.Column(
                    "inbound_id",
                    sa.Uuid,
                    sa.ForeignKey("messages.id", ondelete="CASCADE"),
                    nullable=False,
                ),
                sa.Column("model", sa.String(60), nullable=False),
                sa.Column("prompt_version", sa.String(32), nullable=False),
                sa.Column("calls", sa.JSON, nullable=False),
                sa.Column("latency_ms", sa.Integer, nullable=False),
                sa.Column("outcome", sa.String(32), nullable=False),
                sa.Column(
                    "created_at",
                    sa.DateTime(timezone=True),
                    server_default=sa.func.now(),
                    nullable=False,
                ),
                sa.UniqueConstraint(
                    "workspace_id", "conversation_id", "inbound_id", name="uq_v3_turn"
                ),
            ],
        ),
    ):
        op.create_table(
            table,
            sa.Column("id", sa.Uuid, primary_key=True),
            sa.Column("workspace_id", sa.Uuid, nullable=False),
            sa.Column("conversation_id", sa.Uuid, nullable=False),
            sa.ForeignKeyConstraint(
                ["workspace_id", "conversation_id"],
                ["conversations.workspace_id", "conversations.id"],
                ondelete="CASCADE",
            ),
            *columns,
        )
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON {table} FROM anon, authenticated")
    op.create_index(
        "ix_v3_tasks_scope",
        "v3_tasks",
        ["workspace_id", "conversation_id", "status", "last_activity"],
    )


def downgrade():
    op.drop_table("v3_runs")
    op.drop_table("v3_tasks")
