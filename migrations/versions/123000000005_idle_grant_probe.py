"""Schedule independent checks of retained Spotify grants."""

import sqlalchemy as sa
from alembic import op

revision = "123000000005"
down_revision = "123000000004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("spotify_connections", sa.Column("grant_probe_at", sa.DateTime(timezone=True)))
    retained = sa.text("client_id IS NOT NULL AND encrypted_refresh_token IS NOT NULL")
    op.create_index(
        "ix_spotify_connections_grant_probe_at", "spotify_connections", ["grant_probe_at", "id"],
        postgresql_where=retained, sqlite_where=retained,
    )


def downgrade():
    op.drop_index("ix_spotify_connections_grant_probe_at", table_name="spotify_connections")
    op.drop_column("spotify_connections", "grant_probe_at")
