"""One workspace per Spotify app: a client ID is unique across Spotify connections.

Every Spotify connection is deleted first. Until this revision each one carried
the site's own Spotify app, so any two share a client ID and would break the
constraint. Each workspace then saves its own app and connects again. Only the
connections go: their workspaces and people stay.
"""

from alembic import op
from alembic.util import CommandError

from shuffify.identity_schema import workspace_owner_problem

revision = "a088c6ae8a9a"
down_revision = "430c4a295400"
branch_labels = None
depends_on = None


def upgrade():
    # Some SQLite databases already ran the original Google-subject migration.
    problem = workspace_owner_problem(op.get_bind())
    if problem:
        raise CommandError(problem)
    op.execute("DELETE FROM spotify_connections")
    # Batch mode: SQLite cannot add a constraint with a plain ALTER. On
    # PostgreSQL it emits a plain ALTER TABLE, with no table rebuild.
    with op.batch_alter_table("spotify_connections") as batch_op:
        batch_op.create_unique_constraint("uq_spotify_connections_client_id", ["client_id"])


def downgrade():
    raise NotImplementedError(
        "The deleted Spotify connections can't be restored; restore from a backup taken before this revision."
    )
