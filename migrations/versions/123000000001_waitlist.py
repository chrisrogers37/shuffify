"""Store anonymous waitlist submissions."""

import sqlalchemy as sa
from alembic import op

revision = "123000000001"
down_revision = "e6c7f3a92d10"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "waitlist_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("waitlist_entries")
