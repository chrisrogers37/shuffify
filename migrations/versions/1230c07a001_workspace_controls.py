"""Persist workspace controls and the generation of accepted operations."""

import sqlalchemy as sa
from alembic import op

revision = "1230c07a001"
down_revision = "123000000002"


def upgrade():
    op.create_table(
        "workspace_controls",
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('active', 'paused', 'disconnected', 'withdrawn')",
            name="ck_workspace_controls_state",
        ),
    )
    for table in ("job_executions", "spotify_connections"):
        op.add_column(table, sa.Column("control_generation", sa.Integer(), nullable=False, server_default=sa.text("0")))


def downgrade():
    for table in ("job_executions", "spotify_connections"):
        op.drop_column(table, "control_generation")
    op.drop_table("workspace_controls")
