"""Persist the cutoff for canceling unstarted queue entries across resume."""

import sqlalchemy as sa
from alembic import op

revision = "1230c07a002"
down_revision = "1230c07a001"


def upgrade():
    op.add_column("workspace_controls", sa.Column("cancel_queued_before", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE workspace_controls SET cancel_queued_before = changed_at WHERE state = 'paused'")
    op.execute("""
        UPDATE schedules SET is_enabled = FALSE, definition_changed_at = CURRENT_TIMESTAMP
        WHERE is_enabled AND workspace_id IN (
            SELECT workspace_id FROM workspace_controls WHERE state IN ('withdrawn', 'disconnected')
        )
    """)


def downgrade():
    op.drop_column("workspace_controls", "cancel_queued_before")
