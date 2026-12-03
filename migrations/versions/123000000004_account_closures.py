"""Store the account closure lifecycle and anonymous sign-in fence."""

from alembic import op
import sqlalchemy as sa

revision = "123000000004"
down_revision = "e6c7f3a92d10"


def upgrade():
    op.create_table(
        "account_closures",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("session_epoch", sa.String(32), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True)),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.Column("purge_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "(settled_at IS NULL AND purge_at IS NULL) OR "
            "(requested_at IS NOT NULL AND settled_at >= requested_at AND purge_at > settled_at)",
            name="ck_account_closure_deadline",
        ),
    )
    op.create_index("ix_account_closures_purge_at", "account_closures", ["purge_at"])
    op.create_table(
        "account_erasure_fence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_account_erasure_singleton"),
    )

    op.create_table(
        "spotify_grant_erasures",
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("erased_at", sa.DateTime(timezone=True)),
        sa.Column("cache_cursor", sa.String(20)),
    )


def downgrade():
    op.drop_table("spotify_grant_erasures")
    op.drop_table("account_erasure_fence")
    op.drop_index("ix_account_closures_purge_at", table_name="account_closures")
    op.drop_table("account_closures")
