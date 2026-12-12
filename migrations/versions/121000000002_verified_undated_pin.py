"""Preserve the Spotify revision that verified an undated pin."""

import sqlalchemy as sa
from alembic import op

revision = "121000000002"
down_revision = "121000000001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("track_locks", sa.Column("occurrence_snapshot_id", sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table("track_locks", table_kwargs={"sqlite_autoincrement": True}) as locks:
        locks.drop_column("occurrence_snapshot_id")
