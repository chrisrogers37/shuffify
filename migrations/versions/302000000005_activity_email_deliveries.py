"""Queue owner Activity mail from newly committed feed projections."""
import sqlalchemy as sa
from alembic import op

revision = "302000000005"
down_revision = "302000000004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("workspace_feed_events", sa.Column("email_pending", sa.Boolean, nullable=False,
                                                      server_default=sa.false()))
    op.add_column("routine_slot_facts", sa.Column("email_enabled", sa.Boolean, nullable=False,
                                                  server_default=sa.false()))
    op.create_index("ix_workspace_feed_email_pending", "workspace_feed_events", ["id"],
                    postgresql_where=sa.text("email_pending IS true"), sqlite_where=sa.text("email_pending IS 1"))
    op.create_table(
        "activity_email_deliveries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.Integer, nullable=False),
        sa.Column("activity_type", sa.String(50), nullable=False),
        sa.Column("recipient_version", sa.Integer, nullable=False),
        sa.Column("preference_version", sa.Integer, nullable=False),
        sa.Column("delivery_key", sa.String(64), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("provider", sa.String(24)),
        sa.Column("provider_receipt", sa.String(128)),
        sa.UniqueConstraint("delivery_key", name="uq_activity_email_delivery_key"),
        sa.UniqueConstraint("workspace_id", "event_id", name="uq_activity_email_event"),
        sa.ForeignKeyConstraint(["workspace_id", "event_id"], ["workspace_feed_events.workspace_id",
                                "workspace_feed_events.id"], name="fk_activity_email_own_event", ondelete="CASCADE"),
        sa.CheckConstraint("state IN ('pending','retryable','unknown','accepted','canceled','refused')",
                           name="ck_activity_email_state"),
    )
    op.create_index("ix_activity_email_work", "activity_email_deliveries", ["state", "available_at", "id"])


def downgrade():
    op.drop_table("activity_email_deliveries")
    op.drop_index("ix_workspace_feed_email_pending", table_name="workspace_feed_events")
    op.drop_column("workspace_feed_events", "email_pending")
    op.drop_column("routine_slot_facts", "email_enabled")
