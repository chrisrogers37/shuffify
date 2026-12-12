"""Let each copy of a duplicated track hold its own pin."""

import sqlalchemy as sa
from alembic import op

revision = "121000000001"
down_revision = "301000000002"
branch_labels = None
depends_on = None

OLD = "uq_track_lock_workspace_playlist_track"
NEW = "uq_track_lock_workspace_playlist_track_slot"


def upgrade():
    # SQLite recreates this table. Preserve IDs and make future IDs non-reusable.
    with op.batch_alter_table(
        "track_locks", table_kwargs={"sqlite_autoincrement": True}
    ) as locks:
        # Which copy of a duplicated URI a pin holds: that row's Spotify added_at.
        # Null for pins made before this existed (and rows with no known added_at).
        locks.add_column(
            sa.Column("occurrence_added_at", sa.DateTime(timezone=True), nullable=True)
        )
        locks.drop_constraint(OLD, type_="unique")
        locks.create_unique_constraint(
            NEW, ["workspace_id", "spotify_playlist_id", "track_uri", "position"]
        )


def downgrade():
    # Keep one pin per URI (the oldest pin, lowest id) so the narrower constraint holds.
    op.execute(
        "DELETE FROM track_locks WHERE id NOT IN ("
        "SELECT MIN(id) FROM track_locks "
        "GROUP BY workspace_id, spotify_playlist_id, track_uri)"
    )
    with op.batch_alter_table("track_locks") as locks:
        locks.drop_constraint(NEW, type_="unique")
        locks.create_unique_constraint(
            OLD, ["workspace_id", "spotify_playlist_id", "track_uri"]
        )
        locks.drop_column("occurrence_added_at")
