"""Aggregate retained starter visits and their first qualifying scheduled completion."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256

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


class StarterCohortChanged(RuntimeError):
    """The report could not validate a stable set of retained visits."""


def _cohort_page_statement(dialect, as_of, *, after, limit, include_proof=True):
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
    statement = select(
        page.c.id, eligible_at, page.c.workspace_id, page.c.control_generation,
        User.id.label("user_id"), SpotifyConnection.id.label("connection_id"), retained.label("retained"),
    ).select_from(page).outerjoin(
        Workspace, Workspace.id == page.c.workspace_id,
    ).outerjoin(User, User.id == Workspace.user_id).outerjoin(
        SpotifyConnection, SpotifyConnection.workspace_id == page.c.workspace_id,
    ).outerjoin(WorkspaceControl, WorkspaceControl.workspace_id == page.c.workspace_id).order_by(eligible_at, page.c.id)
    if not include_proof:
        return statement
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
    return statement.add_columns(case((retained, completed)).label("completed_at"))


@contextmanager
def _report_snapshot(engine):
    with engine.connect() as connection:
        if connection.dialect.name == "postgresql":
            connection.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
        elif connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
            # SQLite's legacy transaction mode does not begin a transaction on SELECT.
            connection.exec_driver_sql("BEGIN")
        yield connection


def starter_cohort_report(engine, *, as_of=None, page_size=MAX_COHORT_PAGE):
    """Return snapshot aggregates after checking membership in a fresh snapshot."""
    if not 1 <= page_size <= MAX_COHORT_PAGE:
        raise ValueError("The starter report page size must be between 1 and 500")
    as_of = as_of if as_of is not None else datetime.now(timezone.utc)
    if as_of.utcoffset() is None:
        raise ValueError("The starter report as-of timestamp must include a timezone")
    as_of = as_of.astimezone(timezone.utc)
    for _ in range(2):
        with _report_snapshot(engine) as connection:
            report, expected_membership = _scan_cohorts(connection, as_of=as_of, page_size=page_size)

        # The first read in this fresh snapshot defines the publication boundary.
        membership = sha256()
        with _report_snapshot(engine) as connection:
            for _visit in _retained_cohorts(connection, as_of, page_size, membership, include_proof=False):
                pass
        if membership.digest() == expected_membership:
            return report
    raise StarterCohortChanged("Starter cohort membership changed while the report was running.")


def _retained_cohorts(connection, as_of, page_size, membership, *, include_proof):
    dialect = connection.dialect.name
    after = None
    while True:
        rows = connection.execute(_cohort_page_statement(
            dialect, as_of, after=after, limit=page_size, include_proof=include_proof,
        )).all()
        for row in rows:
            if row.retained:
                # Deterministic order and delimited integer and UTC timestamp fields.
                membership.update((
                    f"{row.id}|{row.eligible_at.isoformat()}|{row.workspace_id}|"
                    f"{row.control_generation}|{row.user_id}|{row.connection_id}\n"
                ).encode("ascii"))
                yield row
        if len(rows) < page_size:
            return
        after = rows[-1].eligible_at, rows[-1].id


def _scan_cohorts(connection, *, as_of, page_size=MAX_COHORT_PAGE):
    membership = sha256()
    eligible = verified = 0
    elapsed = timedelta()
    for row in _retained_cohorts(connection, as_of, page_size, membership, include_proof=True):
        eligible += 1
        if row.completed_at is not None:
            verified += 1
            elapsed += row.completed_at - row.eligible_at
    return {
        "as_of": as_of.isoformat(),
        "window_days": WINDOW_DAYS,
        "eligible_workspaces": eligible,
        "verified_workspaces": verified,
        "mean_elapsed_seconds": elapsed.total_seconds() / verified if verified else None,
    }, membership.digest()
