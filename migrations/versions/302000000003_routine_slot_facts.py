"""Record sparse scheduled evidence for owner incident projection."""

import sqlalchemy as sa
from alembic import op

revision = "302000000003"
down_revision = "302000000002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "routine_slot_facts",
        sa.Column("id", sa.Integer, sa.ForeignKey("job_executions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("schedule_id", sa.Integer, nullable=False),
        sa.Column("due", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_due", sa.DateTime(timezone=True)),
        sa.Column("cadence", sa.String(64)),
        sa.Column("accepted", sa.Boolean, nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(64)),
        sa.Column("blocker", sa.Integer),
        sa.Column("recovery_execution_id", sa.Integer),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("historical", sa.Boolean, nullable=False),
        sa.Column("pending", sa.Boolean, nullable=False),
    )
    op.create_index("ix_routine_slot_due", "routine_slot_facts", ["workspace_id", "schedule_id", "due"])
    op.create_index("ix_routine_slot_next", "routine_slot_facts", ["workspace_id", "schedule_id", "next_due"])
    op.create_index("ix_routine_slot_pending", "routine_slot_facts", ["id"],
                    postgresql_where=sa.text("pending IS TRUE"), sqlite_where=sa.text("pending IS 1"))


def downgrade():
    op.drop_table("routine_slot_facts")
