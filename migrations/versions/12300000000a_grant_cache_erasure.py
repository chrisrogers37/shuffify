"""Track withdrawn grant caches independently of the live Spotify connection."""

import sqlalchemy as sa
from alembic import op

revision = "12300000000a"
down_revision = "123000000009"


def upgrade():
    op.add_column("spotify_connections", sa.Column("cache_scope", sa.String(32)))
    op.create_table(
        "spotify_grant_erasures_new",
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
        INSERT INTO spotify_grant_erasures_new (workspace_id, generation, observed_at, erased_at, cache_cursor,
                                               local_erased_at)
        SELECT workspace_id, generation, observed_at, erased_at, cache_cursor, erased_at FROM spotify_grant_erasures
    """)
    op.drop_table("spotify_grant_erasures")
    op.rename_table("spotify_grant_erasures_new", "spotify_grant_erasures")


def downgrade():
    raise NotImplementedError("A downgrade can lose retired grant receipts and re-expose legacy cache data.")
