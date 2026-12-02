"""Move product data and the Spotify account from the person to the workspace.

Every table the person owned is owned by a workspace instead, and the Spotify
columns leave `users` (they live on `spotify_connections`). No row is moved:
a database that holds a person or any product row is refused. Rebuild it:
remove the SQLite file, or drop and recreate the PostgreSQL database, then run
`flask create-schema`, which builds only a database with no tables.
"""

import sqlalchemy as sa
from alembic import op
from alembic.util import CommandError

revision = "cd5eff54070c"
down_revision = "2dbd3eab76c1"
branch_labels = None
depends_on = None

# The tables whose owner moves from the person to the workspace, by their
# names before this revision.
REKEYED = (
    "user_settings",
    "workshop_sessions",
    "upstream_sources",
    "schedules",
    "routine_activation_receipts",
    "playlist_snapshots",
    "activity_log",
    "playlist_pairs",
    "raid_playlist_links",
    "playlist_preferences",
    "track_locks",
    "pending_raid_tracks",
    "job_executions",
)

# The tables whose owner column has its own index, named after the column.
DEFAULT_INDEXED = frozenset(REKEYED) - {"routine_activation_receipts", "job_executions"}

# The other indexes on the owner column, rebuilt on the new one, per table:
# (name before, name after, the columns after the owner, options).
OWNER_INDEXES = {
    "workshop_sessions": [("ix_workshop_user_playlist", "ix_workshop_workspace_playlist", ["playlist_id"], {})],
    "upstream_sources": [("ix_upstream_user_target", "ix_upstream_workspace_target", ["target_playlist_id"], {})],
    "schedules": [
        ("ix_schedules_user_target_type", "ix_schedules_workspace_target_type", ["target_playlist_id", "job_type"], {}),
    ],
    "playlist_snapshots": [
        ("ix_snapshot_user_playlist_created", "ix_snapshot_workspace_playlist_created",
         ["playlist_id", "created_at"], {}),
    ],
    "activity_log": [("ix_activity_user_created", "ix_activity_workspace_created", ["created_at"], {})],
    "track_locks": [("ix_track_lock_playlist", "ix_track_lock_playlist", ["spotify_playlist_id"], {})],
    "pending_raid_tracks": [
        ("ix_pending_raid_user_playlist_status", "ix_pending_raid_workspace_playlist_status",
         ["target_playlist_id", "status"], {}),
    ],
    "job_executions": [
        ("uq_job_executions_user_request", "uq_job_executions_workspace_request", ["request_key"], {"unique": True}),
        ("ix_job_executions_owner_turn", "ix_job_executions_owner_turn", ["last_claimed_at"], {
            "postgresql_where": sa.text("last_claimed_at IS NOT NULL"),
            "sqlite_where": sa.text("last_claimed_at IS NOT NULL"),
        }),
    ],
}

# The unique constraints on the owner column, rebuilt on the new one, per
# table: (name before, name after, the columns after the owner).
OWNER_UNIQUES = {
    "routine_activation_receipts": [
        ("uq_routine_receipt_user_key", "uq_routine_receipt_workspace_key", ["request_key"]),
    ],
    "playlist_pairs": [
        ("uq_user_production_playlist", "uq_workspace_production_playlist", ["production_playlist_id"]),
    ],
    "raid_playlist_links": [("uq_raid_link_user_target", "uq_raid_link_workspace_target", ["target_playlist_id"])],
    "playlist_preferences": [
        ("uq_user_spotify_playlist", "uq_workspace_spotify_playlist", ["spotify_playlist_id"]),
    ],
    "track_locks": [
        ("uq_track_lock_user_playlist_track", "uq_track_lock_workspace_playlist_track",
         ["spotify_playlist_id", "track_uri"]),
    ],
    "pending_raid_tracks": [("uq_pending_raid_track", "uq_pending_raid_track", ["target_playlist_id", "track_uri"])],
}

# The checks named after their table, renamed with it, per table:
# (name before, name after, the condition).
RENAMED_CHECKS = {
    "user_settings": [
        ("ck_user_settings_theme", "ck_workspace_settings_theme", "theme IN ('light', 'dark', 'system')"),
        ("ck_user_settings_max_snapshots", "ck_workspace_settings_max_snapshots",
         "max_snapshots_per_playlist >= 1 AND max_snapshots_per_playlist <= 50"),
    ],
}

# The tables renamed by this revision.
RENAMED_TABLES = {"user_settings": "workspace_settings"}

# The Spotify account's columns, which leave the person.
SPOTIFY_COLUMNS = ("spotify_id", "country", "spotify_product", "spotify_uri", "encrypted_refresh_token")

# SQLite keeps the owner's foreign key unnamed; batch mode finds it under the
# name PostgreSQL gave it.
OWNER_KEY_NAMES = {"fk": "%(table_name)s_%(column_0_name)s_fkey"}


def refuse_rows():
    """Refuse a database that holds a person or a product row: this revision moves no row."""
    bind = op.get_bind()
    for table in ("users", *REKEYED):
        if bind.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar():
            raise CommandError(
                f"Refusing to upgrade: {table} has rows, and this revision moves the owner of every product "
                "table from the person to the workspace without moving any row. Rebuild the database: remove "
                "the SQLite file, or drop and recreate the PostgreSQL database, then run `flask create-schema`."
            )


def rekey(table):
    """Rename the owner column to workspace_id and point it at workspaces, with every name that carries it.

    Two batches: SQLite's batch mode can't index a column renamed in the same
    batch.
    """
    new_table = RENAMED_TABLES.get(table, table)
    keyed = table != "job_executions"
    with op.batch_alter_table(table, naming_convention=OWNER_KEY_NAMES if keyed else None) as batch_op:
        if keyed:
            batch_op.drop_constraint(f"{table}_user_id_fkey", type_="foreignkey")
        if table in DEFAULT_INDEXED:
            batch_op.drop_index(f"ix_{table}_user_id")
        for before, _after, _columns, _options in OWNER_INDEXES.get(table, []):
            batch_op.drop_index(before)
        for before, _after, _columns in OWNER_UNIQUES.get(table, []):
            batch_op.drop_constraint(before, type_="unique")
        for before, _after, _condition in RENAMED_CHECKS.get(table, []):
            batch_op.drop_constraint(before, type_="check")
        # Every owner column but the queue's was already NOT NULL.
        batch_op.alter_column(
            "user_id", new_column_name="workspace_id", existing_type=sa.Integer(),
            existing_nullable=not keyed, nullable=False,
        )

    with op.batch_alter_table(table) as batch_op:
        batch_op.create_foreign_key(
            f"fk_{new_table}_workspace_id", "workspaces", ["workspace_id"], ["id"], ondelete="CASCADE",
        )
        if table in DEFAULT_INDEXED:
            batch_op.create_index(f"ix_{new_table}_workspace_id", ["workspace_id"], unique=table == "user_settings")
        for _before, after, columns, options in OWNER_INDEXES.get(table, []):
            batch_op.create_index(after, ["workspace_id", *columns], **options)
        for _before, after, columns in OWNER_UNIQUES.get(table, []):
            batch_op.create_unique_constraint(after, ["workspace_id", *columns])
        for _before, after, condition in RENAMED_CHECKS.get(table, []):
            batch_op.create_check_constraint(after, condition)


def upgrade():
    refuse_rows()

    for table in REKEYED:
        rekey(table)

    postgresql = op.get_bind().dialect.name == "postgresql"
    for before, after in RENAMED_TABLES.items():
        op.rename_table(before, after)
        if postgresql:
            # A table's own objects keep its old name through a rename. The id
            # column's default names its sequence by OID, so it follows.
            op.execute(f"ALTER TABLE {after} RENAME CONSTRAINT {before}_pkey TO {after}_pkey")
            op.execute(f"ALTER SEQUENCE {before}_id_seq RENAME TO {after}_id_seq")

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_index("ix_users_spotify_id")
        for column in SPOTIFY_COLUMNS:
            batch_op.drop_column(column)


def downgrade():
    raise NotImplementedError(
        "Moving product data back to the person is not supported. Rebuild the database at the earlier "
        "revision: remove the SQLite file, or drop and recreate the PostgreSQL database, then run "
        "`flask create-schema` there."
    )
