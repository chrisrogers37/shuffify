"""Aggregate retained starter visits and their first qualifying scheduled completion."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, func, literal_column, select, tuple_

from shuffify.enums import ConnectionStatus
from shuffify.models.db import (
    STARTER_VERIFIED_EXECUTION,
    JobExecution,
    RoutineStarterVisit,
    SpotifyConnection,
    User,
    Workspace,
)
from shuffify.models.workspace_control import WorkspaceControl

WINDOW_DAYS = 14
MAX_COHORT_PAGE = 500


def _cohort_page_statement(dialect, as_of, *, after, limit):
    visit = RoutineStarterVisit
    page = select(visit.id, visit.eligible_at, visit.workspace_id, visit.control_generation).where(
        visit.eligible_at <= as_of - timedelta(days=WINDOW_DAYS),
    )
    if after is not None:
        page = page.where(tuple_(visit.eligible_at, visit.id) > after)
    page = page.order_by(visit.eligible_at, visit.id).limit(limit).subquery("cohort_page")
    eligible_at = page.c.eligible_at
    retained = and_(
        User.is_active.is_(True),
        SpotifyConnection.status.in_((ConnectionStatus.OK, ConnectionStatus.BROKEN)),
        # Credential replacement can preserve consent. Withdrawal advances the
        # workspace generation before erasure starts; no retired cohort qualifies.
        page.c.control_generation == SpotifyConnection.control_generation,
        page.c.control_generation == func.coalesce(WorkspaceControl.generation, 0),
        (WorkspaceControl.state.is_(None) | WorkspaceControl.state.in_(("active", "paused"))),
    )
    if dialect == "sqlite":
        # Advance the UTC date and keep the complete stored time, including microseconds.
        deadline = func.date(func.substr(eligible_at, 1, 10), f"+{WINDOW_DAYS} days").concat(
            func.substr(eligible_at, 11),
        )
    else:
        # Absolute hours keep the window in UTC even under a non-UTC PostgreSQL session.
        deadline = eligible_at + literal_column(f"INTERVAL '{WINDOW_DAYS * 24} hours'")
    completed = select(JobExecution.completed_at).where(
        JobExecution.workspace_id == page.c.workspace_id,
        STARTER_VERIFIED_EXECUTION,
        JobExecution.completed_at >= eligible_at,
        JobExecution.completed_at < deadline,
    ).order_by(JobExecution.completed_at, JobExecution.id).limit(1).correlate(page).scalar_subquery()
    # Keep a cursor even for a fully withdrawn page. CASE prevents a proof
    # lookup for those rows, including while their executions still exist.
    return select(page.c.id, eligible_at, retained.label("retained"), case(
        (retained, completed),
    ).label("completed_at")).select_from(page).outerjoin(
        Workspace, Workspace.id == page.c.workspace_id,
    ).outerjoin(User, User.id == Workspace.user_id).outerjoin(
        SpotifyConnection, SpotifyConnection.workspace_id == page.c.workspace_id,
    ).outerjoin(WorkspaceControl, WorkspaceControl.workspace_id == page.c.workspace_id).order_by(eligible_at, page.c.id)


def starter_cohort_report(engine, *, as_of=None, page_size=MAX_COHORT_PAGE):
    """Read every page from one database snapshot and return only aggregates."""
    if not 1 <= page_size <= MAX_COHORT_PAGE:
        raise ValueError("The starter report page size must be between 1 and 500")
    as_of = as_of if as_of is not None else datetime.now(timezone.utc)
    if as_of.utcoffset() is None:
        raise ValueError("The starter report as-of timestamp must include a timezone")
    as_of = as_of.astimezone(timezone.utc)
    with engine.connect() as connection:
        if connection.dialect.name == "postgresql":
            connection.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
        elif connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
            # SQLite's legacy transaction mode does not begin a transaction on SELECT.
            connection.exec_driver_sql("BEGIN")
        return _scan_cohorts(connection, as_of=as_of, page_size=page_size)


def _scan_cohorts(connection, *, as_of, page_size=MAX_COHORT_PAGE):
    dialect = connection.dialect.name
    eligible = verified = 0
    elapsed = timedelta()
    after = None
    while True:
        rows = connection.execute(_cohort_page_statement(dialect, as_of, after=after, limit=page_size)).all()
        for visit_id, eligible_at, retained, completed_at in rows:
            after = eligible_at, visit_id
            if not retained:
                continue
            eligible += 1
            if completed_at is not None:
                verified += 1
                elapsed += completed_at - eligible_at
        if len(rows) < page_size:
            break
    return {
        "as_of": as_of.isoformat(),
        "window_days": WINDOW_DAYS,
        "eligible_workspaces": eligible,
        "verified_workspaces": verified,
        "mean_elapsed_seconds": elapsed.total_seconds() / verified if verified else None,
    }
