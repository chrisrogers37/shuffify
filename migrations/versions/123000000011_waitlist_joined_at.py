"""Record whether a waitlist address was submitted publicly."""

import sqlalchemy as sa
from alembic import op

revision = "123000000011"
down_revision = "123000000010"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("waitlist_entries", sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(sa.text("UPDATE waitlist_entries SET joined_at = created_at"))
    if op.get_bind().dialect.name == "postgresql":
        # The previous API omits this column when accepting public waitlist requests.
        op.alter_column("waitlist_entries", "joined_at", server_default=sa.func.now())


def downgrade():
    op.drop_column("waitlist_entries", "joined_at")
