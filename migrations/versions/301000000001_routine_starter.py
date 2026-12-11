"""Add starter cadence, scoped activation receipts and first-visit cohorts."""

import sqlalchemy as sa
from alembic import op

revision = "301000000001"
down_revision = "123000000011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("schedules", sa.Column("starter_policy_version", sa.Integer(), nullable=True))
    op.add_column("schedules", sa.Column("starter_first_due_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("routine_activation_receipts", sa.Column("target_playlist_id", sa.String(255), nullable=True))
    for name in ("connection_id", "credential_generation", "control_generation"):
        op.add_column("routine_activation_receipts", sa.Column(name, sa.Integer(), nullable=True))
    op.create_table(
        "routine_starter_visits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("eligible_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("surface", sa.String(12), nullable=False),
        sa.Column("credential_generation", sa.Integer(), nullable=False),
        sa.Column("control_generation", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], name="fk_routine_starter_visits_workspace_id", ondelete="CASCADE",
        ),
    )


def downgrade():
    op.drop_table("routine_starter_visits")
    for name in ("control_generation", "credential_generation", "connection_id", "target_playlist_id"):
        op.drop_column("routine_activation_receipts", name)
    op.drop_column("schedules", "starter_first_due_at")
    op.drop_column("schedules", "starter_policy_version")
