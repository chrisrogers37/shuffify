"""Index durable starter evidence on existing executions."""

import sqlalchemy as sa
from alembic import op

revision = "301000000002"
down_revision = "301000000001"
branch_labels = None
depends_on = None

VERIFIED = sa.text(
    "starter_incarnation IS NOT NULL AND scheduled_for IS NOT NULL AND completed_at IS NOT NULL "
    "AND status = 'success' AND starter_outcome_version = 1 "
    "AND starter_outcome = 'verified' AND starter_changed_positions > 0"
)
STAMPED = sa.text("starter_incarnation IS NOT NULL")


def _bound_postgresql_ddl():
    if op.get_context().dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '1s'")
        op.execute("SET LOCAL statement_timeout = '3s'")


def upgrade():
    _bound_postgresql_ddl()
    op.add_column("job_executions", sa.Column("starter_incarnation", sa.String(80), nullable=True))
    op.add_column("job_executions", sa.Column("starter_outcome_version", sa.Integer(), nullable=True))
    op.add_column("job_executions", sa.Column("starter_outcome", sa.String(24), nullable=True))
    op.add_column("job_executions", sa.Column("starter_changed_positions", sa.Integer(), nullable=True))
    op.create_index(
        "ix_job_executions_starter_first", "job_executions",
        ["workspace_id", "starter_incarnation", sa.text("coalesce(completed_at, started_at)"), "id"],
        postgresql_where=VERIFIED, sqlite_where=VERIFIED,
    )
    op.create_index(
        "ix_job_executions_starter_cohort", "job_executions", ["workspace_id", "completed_at", "id"],
        postgresql_where=VERIFIED, sqlite_where=VERIFIED,
    )
    op.create_index(
        "ix_job_executions_starter_latest", "job_executions",
        ["workspace_id", "starter_incarnation", sa.text("coalesce(scheduled_for, started_at)"), "id"],
        postgresql_where=STAMPED, sqlite_where=STAMPED,
    )
    op.create_index("ix_routine_starter_visits_eligible", "routine_starter_visits", ["eligible_at", "id"])


def downgrade():
    _bound_postgresql_ddl()
    op.drop_index("ix_routine_starter_visits_eligible", table_name="routine_starter_visits")
    for suffix in ("latest", "cohort", "first"):
        op.drop_index(f"ix_job_executions_starter_{suffix}", table_name="job_executions")
    for column in ("starter_changed_positions", "starter_outcome", "starter_outcome_version", "starter_incarnation"):
        op.drop_column("job_executions", column)
