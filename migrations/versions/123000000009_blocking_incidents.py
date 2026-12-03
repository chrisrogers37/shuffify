"""Create the durable blocking incident alert queue."""

import sqlalchemy as sa
from alembic import op

revision = "123000000009"
down_revision = "123000000005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "blocking_incident_alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incident_code", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.CheckConstraint("state IN ('pending', 'unknown', 'sent')", name="ck_blocking_incident_alert_state"),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ix_blocking_incident_alert_group", "blocking_incident_alerts", ["incident_code", "created_at"],
    )
    op.create_index("ix_blocking_incident_alert_pending", "blocking_incident_alerts", ["state", "id"])


def downgrade():
    op.drop_table("blocking_incident_alerts")
