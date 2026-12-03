"""Track withdrawn grant caches independently of the live Spotify connection."""

import sqlalchemy as sa
from alembic import op

revision = "12300000000a"
down_revision = "123000000009"


def upgrade():
    op.add_column("spotify_connections", sa.Column("cache_scope", sa.String(32)))
    op.rename_table("spotify_grant_erasures", "spotify_grant_erasures_old")
    if op.get_bind().dialect.name == "postgresql":
        # Free the original constraint names so upgrades match a fresh database.
        for suffix in ("pkey", "workspace_id_fkey"):
            op.execute(
                "ALTER TABLE spotify_grant_erasures_old RENAME CONSTRAINT "
                f"spotify_grant_erasures_{suffix} TO spotify_grant_erasures_old_{suffix}"
            )
    op.create_table(
        "spotify_grant_erasures",
        sa.Column("workspace_id", sa.Integer(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("generation", sa.Integer(), primary_key=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("local_erased_at", sa.DateTime(timezone=True)),
        sa.Column("erased_at", sa.DateTime(timezone=True)),
        sa.Column("cache_scope", sa.String(32)),
        sa.Column("legacy_cache_account", sa.String(255)),
        sa.Column("cache_cursor", sa.String(20)),
    )
    op.execute("""
        INSERT INTO spotify_grant_erasures (workspace_id, generation, observed_at, erased_at, cache_cursor,
                                           local_erased_at)
        SELECT workspace_id, generation, observed_at, erased_at, cache_cursor, erased_at FROM spotify_grant_erasures_old
    """)
    op.drop_table("spotify_grant_erasures_old")


def downgrade():
    raise NotImplementedError("A downgrade can lose retired grant receipts and re-expose legacy cache data.")
