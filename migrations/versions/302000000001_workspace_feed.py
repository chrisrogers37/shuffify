"""Add the sparse, workspace-owned Activity timeline."""
import sqlalchemy as sa
from alembic import op

revision = "302000000001"
down_revision = "301000000002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "workspace_feed_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_kind", sa.String(24), nullable=False),
        sa.Column("source_id", sa.String(120), nullable=False),
        sa.Column("transition", sa.String(40), nullable=False),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("root_id", sa.Integer),
        sa.Column("state", sa.String(12)),
        sa.Column("local_only", sa.Boolean, nullable=False),
        sa.Column("historical", sa.Boolean, nullable=False),
        sa.Column("activity_id", sa.Integer, sa.ForeignKey("activity_log.id", ondelete="CASCADE")),
        sa.Column("summary_activity_id", sa.Integer, sa.ForeignKey("activity_log.id", ondelete="SET NULL")),
        sa.Column("execution_id", sa.Integer, sa.ForeignKey("job_executions.id", ondelete="CASCADE")),
        sa.UniqueConstraint("workspace_id", "source_kind", "source_id", "transition", name="uq_feed_source_transition"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_feed_workspace_id"),
        sa.ForeignKeyConstraint(["workspace_id", "root_id"], ["workspace_feed_events.workspace_id",
                                "workspace_feed_events.id"], name="fk_feed_own_root", ondelete="CASCADE"),
        sa.CheckConstraint("state IS NULL OR state IN ('open','reviewed','resolved')", name="ck_feed_state"),
        sqlite_autoincrement=True,
    )
    for scope in ("activity_id", "summary_activity_id", "execution_id"):
        op.create_index(f"ix_workspace_feed_events_{scope}", "workspace_feed_events", [scope])
    op.create_index("ix_feed_local_timeline", "workspace_feed_events", ["workspace_id", "root_id", "occurred_at", "id"],
                    postgresql_where=sa.text("local_only IS TRUE"), sqlite_where=sa.text("local_only IS 1"))
    for prefix, fields in (("", []), ("type_", ["type"]), ("state_", ["state"])):
        op.create_index(f"ix_feed_{prefix}timeline", "workspace_feed_events",
                        ["workspace_id", "root_id", *fields, "occurred_at", "id"])


def downgrade():
    op.drop_table("workspace_feed_events")
