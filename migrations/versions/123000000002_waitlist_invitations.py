"""Add waitlist invitations and their transactional email outbox."""

import sqlalchemy as sa
from alembic import op

revision = "123000000002"
down_revision = "123000000001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "waitlist_invitations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("entry_id", sa.Integer(), sa.ForeignKey("waitlist_entries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("consumed_user_id", sa.Integer(), sa.ForeignKey("users.id")),
    )
    op.create_index("ix_waitlist_invitations_entry_id", "waitlist_invitations", ["entry_id"])
    op.create_index("ix_waitlist_invitations_consumed_user_id", "waitlist_invitations", ["consumed_user_id"])
    op.create_table(
        "invitation_email_outbox",
        sa.Column(
            "invitation_id",
            sa.String(32),
            sa.ForeignKey("waitlist_invitations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'uncertain', 'cancelled')",
            name="ck_invitation_email_outbox_status",
        ),
    )
    op.create_index(
        "ix_invitation_email_outbox_status_updated_at", "invitation_email_outbox", ["status", "updated_at"]
    )

    op.create_table(
        "waitlist_operator_email_outbox",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("entry_id", sa.Integer(), sa.ForeignKey("waitlist_entries.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("recipient", sa.String(254), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'uncertain', 'cancelled')",
            name="ck_waitlist_operator_email_outbox_status",
        ),
    )
    op.create_index(
        "ix_waitlist_operator_email_outbox_status_updated_at",
        "waitlist_operator_email_outbox",
        ["status", "updated_at"],
    )


def downgrade():
    op.drop_table("waitlist_operator_email_outbox")
    op.drop_table("invitation_email_outbox")
    op.drop_table("waitlist_invitations")
