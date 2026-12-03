"""Preserve an unverifiable withdrawal outcome after erasing Spotify evidence."""

import sqlalchemy as sa
from alembic import op

revision = "123000000010"
down_revision = "12300000000a"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "spotify_grant_erasures", sa.Column("outcome_unknown", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade():
    op.drop_column("spotify_grant_erasures", "outcome_unknown")
