"""Schedule independent checks of retained Spotify grants."""

import sqlalchemy as sa
from alembic import op

revision = "123000000005"
down_revision = "123000000004"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("spotify_connections", sa.Column("grant_probe_at", sa.DateTime(timezone=True)))
    op.create_index("ix_spotify_connections_grant_probe_at", "spotify_connections", ["grant_probe_at"])


def downgrade():
    op.drop_index("ix_spotify_connections_grant_probe_at", table_name="spotify_connections")
    op.drop_column("spotify_connections", "grant_probe_at")
