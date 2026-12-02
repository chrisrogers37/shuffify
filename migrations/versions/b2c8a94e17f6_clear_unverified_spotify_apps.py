"""Release app IDs saved before Spotify verified a grant for them."""

import sqlalchemy as sa
from alembic import op

revision = "b2c8a94e17f6"
down_revision = "7c24a910db3e"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("spotify_connections") as batch:
        batch.alter_column("client_id", existing_type=sa.String(255), nullable=True)

    # The old save wrote an unchecked ID and cleared the grant. On a
    # replacement it retained the bound account, and a failed connect could
    # subsequently mark that unverified app broken. Preserve that binding,
    # release the unverified ID, and invalidate any earlier PKCE attempt.
    op.execute("""
        UPDATE spotify_connections
        SET client_id = NULL, encrypted_refresh_token = NULL,
            status = 'unchecked', broken_reason = NULL,
            credential_generation = credential_generation + 1,
            status_changed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
        WHERE status = 'unchecked' OR spotify_id IS NULL OR spotify_id = ''
           OR encrypted_refresh_token IS NULL OR encrypted_refresh_token = ''
    """)


def downgrade():
    raise NotImplementedError("Unverified Spotify app IDs were discarded. Restore from a backup to recover them.")
