"""Record whether a waitlist address was submitted publicly."""

import sqlalchemy as sa
from alembic import op

revision = "123000000011"
down_revision = "123000000010"
branch_labels = None
depends_on = None


def upgrade():
    # Existing rows and previous API inserts are public joins dated at created_at.
    op.add_column(
        "waitlist_entries",
        sa.Column("created_by_operator", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("waitlist_entries", sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("waitlist_entries", "joined_at")
    op.drop_column("waitlist_entries", "created_by_operator")
