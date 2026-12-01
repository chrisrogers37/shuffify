"""Require a Google subject for every person.

A person without one can't sign in, since sign-in is Google. Such people are
deleted: their login history first (its foreign key has no ON DELETE), then the
person, whose workspaces, Spotify connections and product rows go by cascade.
On SQLite, where the app doesn't enforce foreign keys, the cascade deletes
nothing, so a development database is rebuilt: delete the SQLite file, then run
``flask create-schema``, which builds only a database with no tables.
"""

import sqlalchemy as sa
from alembic import op

revision = "430c4a295400"
down_revision = "cd5eff54070c"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "DELETE FROM login_history WHERE user_id IN (SELECT id FROM users WHERE google_sub IS NULL)"
    )
    op.execute("DELETE FROM users WHERE google_sub IS NULL")
    # Batch mode: SQLite cannot change a column's nullability with a plain
    # ALTER. On PostgreSQL it emits a plain ALTER TABLE, with no table rebuild.
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column("google_sub", existing_type=sa.String(255), nullable=False)


def downgrade():
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column("google_sub", existing_type=sa.String(255), nullable=True)
