"""Exact starter lookup and the retained UTC cohort contract."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event

import pytest
from sqlalchemy import event, false, text
from sqlalchemy.orm import Session

from shuffify.models.db import JobExecution, RoutineStarterVisit, db
from shuffify.services import account_closure, routine_starter_report, signed_digest
from shuffify.services.routine_starter_eligibility import (
    VISIT_PURPOSE,
    _visit_binding,
    record_starter_visit,
    starter_grant,
)
from shuffify.services.routine_starter_proof_queries import select_starter_executions
from shuffify.services.routine_starter_report import starter_cohort_report
from shuffify.services.user_service import UserService, connection_version
from shuffify.services.workspace_control import read_control, set_workspace_paused, withdraw_workspace
from tests.routes.test_spotify_app import backend_app as backend_app
from tests.routes.test_spotify_app import postgres_app as postgres_app
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.workspaces import make_workspace

VISIT = datetime(2026, 3, 7, 23, 59, 59, 999999, tzinfo=timezone.utc)
MATURE = VISIT + timedelta(days=14)
INCARNATION = "42/2026-03-07T23:59:00+00:00"


@pytest.fixture
def starter_app(backend_app):
    with backend_app.app_context():
        yield backend_app


def _visit(workspace, eligible_at=VISIT):
    visit = RoutineStarterVisit(
        workspace_id=workspace.id, eligible_at=eligible_at, surface="library",
        credential_generation=workspace.spotify_connection.credential_generation,
        control_generation=workspace.spotify_connection.control_generation,
    )
    db.session.add(visit)
    db.session.flush()
    return visit


def _run(workspace, completed_at=VISIT, **overrides):
    fields = {
        "workspace_id": workspace.id,
        "status": "success",
        "state": "succeeded",
        "started_at": completed_at,
        "scheduled_for": completed_at,
        "completed_at": completed_at,
        "starter_incarnation": INCARNATION,
        "starter_outcome_version": 1,
        "starter_outcome": "verified",
        "starter_changed_positions": 2,
        "journal": {},
    }
    fields.update(overrides)
    row = JobExecution(**fields)
    db.session.add(row)
    db.session.flush()
    return row


def test_card_batches_by_exact_incarnation_and_orders_skips_by_slot(starter_app):
    owner = make_workspace("starter-owner")
    other = make_workspace("unrelated-owner")
    _run(other, VISIT - timedelta(days=1))
    _run(owner, VISIT - timedelta(days=1), starter_incarnation="reused-id")
    _run(owner, VISIT - timedelta(seconds=1), starter_outcome_version=2)
    _run(owner, VISIT - timedelta(seconds=1), status="failed")
    _run(owner, VISIT - timedelta(seconds=1), starter_changed_positions=0)
    first = _run(owner)
    _run(owner)
    _run(owner, VISIT + timedelta(days=11), scheduled_for=VISIT + timedelta(days=1))
    skip = _run(
        owner, VISIT + timedelta(days=2), scheduled_for=None, status="skipped",
        starter_outcome="skipped", starter_changed_positions=None,
    )
    _run(owner, VISIT + timedelta(days=8), scheduled_for=None, starter_incarnation=None)

    matches = select_starter_executions(db.session, owner.id, [INCARNATION, "missing", INCARNATION])
    assert matches == {INCARNATION: (first, skip), "missing": (None, None)}
    assert first.schedule_id is None and first.journal == {}
    assert select_starter_executions(db.session, owner.id, []) == {}
    with pytest.raises(ValueError, match="10"):
        select_starter_executions(db.session, owner.id, [str(index) for index in range(21)])


def test_report_counts_once_across_incarnations_and_checks_exact_utc_bounds(starter_app):
    start, edge, none, open_visit = [make_workspace(name) for name in ("start", "edge", "none", "open")]
    _visit(start)
    _visit(edge)
    _visit(none)
    _visit(open_visit, VISIT + timedelta(microseconds=1))
    before = VISIT - timedelta(microseconds=1)
    last = MATURE - timedelta(microseconds=1)
    _run(start, before)
    _run(start)
    _run(start, VISIT + timedelta(seconds=23), starter_incarnation="another-incarnation")
    _run(edge, VISIT + timedelta(seconds=2), starter_outcome="unchanged")
    _run(edge, last, starter_incarnation="another-incarnation")
    _run(none, MATURE)
    _run(none, MATURE + timedelta(microseconds=1))
    _run(none, VISIT + timedelta(seconds=1), scheduled_for=None)
    for outcome in ("failed", "uncertain", "rolled_back", "skipped", None):
        _run(none, VISIT + timedelta(seconds=2), starter_outcome=outcome)
    # A replacement of credentials within a retained grant keeps the same visit.
    edge.spotify_connection.credential_generation += 1
    db.session.commit()

    eastern = MATURE.astimezone(timezone(timedelta(hours=-4)))
    expected = {
        "as_of": MATURE.isoformat(), "window_days": 14, "eligible_workspaces": 3, "verified_workspaces": 2,
        "mean_elapsed_seconds": (last - VISIT).total_seconds() / 2,
    }
    assert starter_cohort_report(db.engine, as_of=eastern, page_size=1) == expected
    assert starter_cohort_report(db.engine, as_of=MATURE, page_size=2) == expected
    runner = starter_app.test_cli_runner()
    result = runner.invoke(args=["report-starter-cohort", "--as-of", eastern.isoformat()])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == expected


def test_grant_withdrawal_excludes_retained_rows_through_scrub_and_reconnect(starter_app, monkeypatch):
    starter_app.config.update(ROUTINE_STARTER_ENABLED=True, SCHEDULER_ENABLED=True)
    monkeypatch.setattr("shuffify.get_spotify_cache", lambda: None)
    owner = make_workspace("starter-withdrawal")
    other = make_workspace("unaffected-workspace")
    retired_visit, retired_proof = _visit(owner), _run(owner)
    other_visit = _visit(other)
    owner_id, other_visit_id = owner.id, other_visit.id
    visit_id, proof_id = retired_visit.id, retired_proof.id
    db.session.commit()
    assert starter_cohort_report(db.engine, as_of=MATURE)["verified_workspaces"] == 1

    withdraw_workspace(db.session, owner_id)
    db.session.commit()
    assert db.session.get(RoutineStarterVisit, visit_id) is not None
    assert db.session.get(JobExecution, proof_id) is not None
    for retained_rows in (2, 1, 0):
        report = starter_cohort_report(db.engine, as_of=MATURE, page_size=1)
        assert (report["eligible_workspaces"], report["verified_workspaces"]) == (1, 0)
        assert sum(db.session.get(model, key) is not None for model, key in (
            (RoutineStarterVisit, visit_id), (JobExecution, proof_id),
        )) == retained_rows
        result = account_closure.maintain_page(db.session, limit=1)
        assert result["grants_pending"] == int(retained_rows > 0)
        assert result["grants_erased"] == int(retained_rows == 0)
    assert db.session.get(RoutineStarterVisit, other_visit_id) is not None

    disconnected = read_control(db.session, owner_id)
    assert disconnected.state == "disconnected"
    UserService.connect_spotify(
        owner, {"id": "fresh-account"}, "synthetic-refresh-token", client_id="fresh-app",
        expected_version=connection_version(owner.spotify_connection), control_generation=disconnected.generation,
    )
    set_workspace_paused(db.session, owner_id, paused=False)
    db.session.commit()
    grant = starter_grant(owner)
    assertion = signed_digest.issue(VISIT_PURPOSE, _visit_binding(owner_id, grant, "library"))
    observation = record_starter_visit(owner_id, grant, "library", assertion)
    new_visit = db.session.query(RoutineStarterVisit).filter_by(workspace_id=owner_id).one()
    assert new_visit.eligible_at.isoformat() == observation["eligible_at"]
    assert new_visit.eligible_at > VISIT
    assert new_visit.control_generation == grant[2] > disconnected.generation
    after_reconnect = starter_cohort_report(db.engine, as_of=new_visit.eligible_at + timedelta(days=14))
    assert (after_reconnect["eligible_workspaces"], after_reconnect["verified_workspaces"]) == (2, 0)


def test_closure_hides_mature_cohort_at_request_and_erases_with_workspace(starter_app, monkeypatch):
    now = MATURE
    monkeypatch.setattr(account_closure, "utcnow", lambda: now)
    # Exercise the final account cascade with evidence still present after
    # settlement, as when the bounded grant maintenance has not reached this workspace.
    monkeypatch.setattr(account_closure, "_grant_candidates", lambda *args: [])
    monkeypatch.setattr(account_closure, "_report_overdue_grants", lambda: None)
    owner = make_workspace("starter-closure")
    user_id, visit_id, proof_id = owner.user_id, _visit(owner).id, _run(owner).id
    db.session.commit()
    assert starter_cohort_report(db.engine, as_of=now)["verified_workspaces"] == 1

    account_closure.request_close(db.session, user_id, None)
    db.session.commit()
    assert starter_cohort_report(db.engine, as_of=now)["eligible_workspaces"] == 0
    assert account_closure.maintain_page(db.session)["settled"] == 1
    assert db.session.get(RoutineStarterVisit, visit_id) is not None
    now += account_closure.GRACE_PERIOD
    assert account_closure.maintain_page(db.session)["purged"] == 1
    assert db.session.get(RoutineStarterVisit, visit_id) is None
    assert db.session.get(JobExecution, proof_id) is None


@pytest.mark.integration
def test_report_revalidates_after_withdrawal_and_closure_between_pages(postgres_app):
    with postgres_app.app_context():
        first = make_workspace("snapshot-withdrawal")
        second = make_workspace("snapshot-closure")
        third = make_workspace("snapshot-retained")
        for workspace, seconds in ((first, 1), (second, 2), (third, 4)):
            _visit(workspace)
            _run(workspace, VISIT + timedelta(seconds=seconds))
        first_workspace, second_user = first.id, second.user_id
        db.session.commit()
        engine = db.engine

    first_page_read, resume = Event(), Event()
    report_pages = []

    def observe_report_page(connection, cursor, statement, *_):
        if "AS cohort_page" not in statement:
            return
        phase = "proof" if "job_executions" in statement else "authority"
        with cursor.connection.cursor() as details:
            details.execute(
                "SELECT pg_backend_pid(), current_setting('transaction_isolation'), "
                "current_setting('transaction_read_only'), pg_current_snapshot()::text"
            )
            report_pages.append((phase, *details.fetchone()))
        if len(report_pages) == 1:
            first_page_read.set()
            assert resume.wait(10), "report did not resume after the lifecycle transaction"

    event.listen(engine, "after_cursor_execute", observe_report_page)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(starter_cohort_report, engine, as_of=MATURE, page_size=1)
            try:
                assert first_page_read.wait(10), "report did not reach its first page"
                with Session(engine) as writer, writer.begin():
                    writer_pid = writer.scalar(text("SELECT pg_backend_pid()"))
                    reader_pid = report_pages[0][1]
                    assert reader_pid != writer_pid
                    # These transitions commit together. A two-workspace report
                    # could not correspond to either side of the commit.
                    withdraw_workspace(writer, first_workspace)
                    account_closure.request_close(writer, second_user, None)
            finally:
                resume.set()
            published = result.result(timeout=10)
    finally:
        event.remove(engine, "after_cursor_execute", observe_report_page)

    assert (published["eligible_workspaces"], published["verified_workspaces"]) == (1, 1)
    assert published["mean_elapsed_seconds"] == 4
    assert [page[0] for page in report_pages] == (["proof"] * 4 + ["authority"] * 4) * 2
    assert {page[2:4] for page in report_pages} == {("repeatable read", "on")}
    for start in range(0, len(report_pages), 4):
        assert len({page[4] for page in report_pages[start:start + 4]}) == 1
    assert report_pages[0][4] != report_pages[4][4]


def test_cli_withholds_aggregate_when_membership_keeps_changing(db_app, monkeypatch):
    workspace = make_workspace("unstable-membership")
    _visit(workspace)
    db.session.commit()

    build_page = routine_starter_report._cohort_page_statement
    validations = 0

    def changed_membership(*args, include_proof, **kwargs):
        nonlocal validations
        page = build_page(*args, include_proof=include_proof, **kwargs)
        if include_proof:
            return page
        validations += 1
        return page.where(false())

    monkeypatch.setattr(routine_starter_report, "_cohort_page_statement", changed_membership)
    result = db_app.test_cli_runner().invoke(args=["report-starter-cohort", "--as-of", MATURE.isoformat()])
    assert validations == 2
    assert result.exit_code == 1
    assert result.output == "Error: Starter cohort membership changed while the report was running.\n"
