"""Require a Google subject for every person.

On PostgreSQL, delete people without a Google subject and their login history.
Foreign keys cascade the deletion to their workspaces and product data. SQLite
development databases with such users must be rebuilt in a new file.
"""

import sqlalchemy as sa
from alembic import op
from alembic.util import CommandError

from shuffify.identity_schema import SQLITE_REBUILD, google_subject_problem, workspace_owner_problem

revision = "430c4a295400"
down_revision = "cd5eff54070c"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        problem = workspace_owner_problem(connection) or google_subject_problem(connection)
        if problem:
            raise CommandError(problem)
    else:
        op.execute(
            "DELETE FROM login_history WHERE user_id IN (SELECT id FROM users WHERE google_sub IS NULL)"
        )
        op.execute("DELETE FROM users WHERE google_sub IS NULL")
    set_subject_nullable(False)


def downgrade():
    set_subject_nullable(True)


def set_subject_nullable(nullable):
    connection = op.get_bind()
    # Batch ALTER drops the old users table. With foreign keys enabled that
    # would cascade to valid workspaces, or fail on existing login history.
    if connection.dialect.name == "sqlite" and connection.exec_driver_sql("PRAGMA foreign_keys").scalar():
        if connection.exec_driver_sql(
            "SELECT EXISTS (SELECT 1 FROM workspaces) OR EXISTS (SELECT 1 FROM login_history)"
        ).scalar():
            raise CommandError(f"SQLite cannot safely rebuild the referenced users table. {SQLITE_REBUILD}")
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column("google_sub", existing_type=sa.String(255), nullable=nullable)
