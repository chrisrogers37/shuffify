"""Preserve the Spotify revision that verified an ambiguous playlist entry."""

import sqlalchemy as sa
from alembic import op

revision = "121000000002"
down_revision = "121000000001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("track_locks", sa.Column("occurrence_snapshot_id", sa.Text(), nullable=True))


def downgrade():
    # Keep deleted pin IDs retired in SQLite's AUTOINCREMENT sequence.
    op.drop_column("track_locks", "occurrence_snapshot_id")
