"""Require a grant for every saved Spotify app ID."""

from alembic import op

revision = "e6c7f3a92d10"
down_revision = "b2c8a94e17f6"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "ck_spotify_connections_app_has_grant"
HAS_GRANT = (
    "status IN ('ok', 'broken') AND spotify_id IS NOT NULL AND spotify_id <> '' "
    "AND encrypted_refresh_token IS NOT NULL AND encrypted_refresh_token <> ''"
)


def upgrade():
    # Older API instances could still write unchecked app IDs after b2c8a94e17f6.
    # Lock before cleaning again so no writer can insert one before the check
    # takes effect. On SQLite, the UPDATE acquires the write lock for the
    # transaction that also rebuilds the table.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("LOCK TABLE spotify_connections IN ACCESS EXCLUSIVE MODE")
    op.execute(f"""
        UPDATE spotify_connections
        SET client_id = NULL, encrypted_refresh_token = NULL,
            status = 'unchecked', broken_reason = NULL,
            credential_generation = credential_generation + 1,
            status_changed_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
        WHERE client_id IS NOT NULL AND NOT ({HAS_GRANT})
    """)
    with op.batch_alter_table("spotify_connections") as batch:
        batch.create_check_constraint(CONSTRAINT_NAME, f"client_id IS NULL OR ({HAS_GRANT})")


def downgrade():
    with op.batch_alter_table("spotify_connections") as batch:
        batch.drop_constraint(CONSTRAINT_NAME, type_="check")
