"""Add opt-in Activity email and recipient verification."""
import sqlalchemy as sa
from alembic import op

revision = "302000000004"
down_revision = "302000000003"
branch_labels = None
depends_on = None


def upgrade():
    # Older accounts may retain verified profile details across a sign-in without
    # email claims. Wait for a fresh claim before using those details for mail.
    op.add_column("users", sa.Column("activity_email_claim_current", sa.Boolean,
                                     nullable=False, server_default=sa.false()))
    op.create_table(
        "activity_email_recipients",
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("alternate", sa.String(254)),
        sa.Column("pending", sa.String(254)),
        sa.Column("challenge_digest", sa.String(64)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("issuance_started_at", sa.DateTime(timezone=True)),
        sa.Column("issuance_count", sa.Integer, nullable=False),
    )
    op.create_table(
        "activity_email_preferences",
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("activity_type", sa.String(50), primary_key=True),
        sa.Column("enabled", sa.Boolean, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("activity_email_preferences")
    op.drop_table("activity_email_recipients")
    # Native DROP COLUMN keeps SQLite from rebuilding users and cascading into workspaces.
    op.drop_column("users", "activity_email_claim_current")
