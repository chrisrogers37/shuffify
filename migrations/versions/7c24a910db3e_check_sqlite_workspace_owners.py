"""Refuse SQLite databases where an earlier user deletion left a workspace behind."""

from alembic import op
from alembic.util import CommandError

from shuffify.identity_schema import workspace_owner_problem

revision = "7c24a910db3e"
down_revision = "a088c6ae8a9a"
branch_labels = None
depends_on = None


def upgrade():
    problem = workspace_owner_problem(op.get_bind())
    if problem:
        raise CommandError(problem)


def downgrade():
    # The upgrade only checks data.
    pass
