"""Committed feed evidence, dispatch fences and reception uncertainty for owner mail."""

from datetime import timedelta

import pytest
from sqlalchemy import event as sql_event
from sqlalchemy import select

from shuffify.models.activity_email import ActivityEmailDelivery as Delivery
from shuffify.models.activity_feed import WorkspaceFeedEvent as Event
from shuffify.models.activity_feed import project_source
from shuffify.models.db import ActivityLog, JobExecution, Workspace, db
from shuffify.services import activity_deliveries as delivery
from shuffify.services import activity_email as consent
from shuffify.services.email_delivery import EmailAcceptance, TransientEmailRefusal
from shuffify.services.workspace_control import withdraw_workspace
from tests.routes.test_spotify_app import postgres_app as postgres_app
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.services.test_routine_incidents import MON, accepted, drain, events, finish, make_schedule, skip
from tests.workspaces import make_workspace


class Sink:
    def __init__(self):
        self.messages = []
        self.reply = EmailAcceptance("smtp")

    def __call__(self, message):
        self.messages.append(message)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def enroll(workspace, kind="shuffle"):
    user = workspace.user
    user.email = "owner@example.test"
    user.email_verified = user.activity_email_claim_current = True
    consent.set_preference(db.session, workspace.id, kind, True, MON - timedelta(days=10))
    db.session.commit()


def record(owner, *, at=None):
    source = ActivityLog(workspace_id=owner, activity_type="shuffle", description="Recorded shuffle.",
                         playlist_name="Sunday mix", created_at=at or delivery.utcnow())
    db.session.add(source)
    db.session.commit()
    return source


@pytest.fixture
def enabled(db_app, monkeypatch):
    sink = Sink()
    monkeypatch.setitem(db_app.config, "ACTIVITY_EMAIL_ENABLED", True)
    monkeypatch.setitem(db_app.config, "EMAIL_TRANSPORT", sink)
    with db_app.app_context():
        yield sink


def rows():
    db.session.expire_all()
    return list(db.session.scalars(select(Delivery).order_by(Delivery.id)))


def test_feed_reconciliation_preserves_event_identity_and_scope(enabled):
    owner = make_workspace()
    other = make_workspace("second")
    enroll(owner)
    record(other.id)
    record(owner.id, at=MON - timedelta(days=15))
    source = record(owner.id)
    assert delivery.reconcile_activity_email() == 1
    row, = rows()
    root = db.session.get(Event, row.event_id)
    assert root.activity_id == source.id and row.workspace_id == owner.id
    assert row.state == "pending" and "owner@" not in str(row.__dict__)
    assert delivery.drain_activity_deliveries()["accepted"] == 1
    assert enabled.messages[0].recipient == "owner@example.test"
    assert f"https://raccoon.fm/activity#entry-{root.id}" in enabled.messages[0].body
    assert project_source(db.session.connection(), source, historical=False) == 0
    db.session.commit()
    assert delivery.reconcile_activity_email() == 0
    assert sum(delivery.drain_activity_deliveries().values()) == 0
    assert rows()[0].attempts == 1 and JobExecution.query.count() == 0


def test_historical_and_disabled_captures_never_send(enabled, monkeypatch, db_app):
    owner = make_workspace()
    enroll(owner)
    with monkeypatch.context() as m:
        m.setitem(db_app.config, "ACTIVITY_EMAIL_ENABLED", False)
        record(owner.id)
    source = record(owner.id)
    Event.query.filter_by(activity_id=source.id).delete()
    assert project_source(db.session.connection(), source, historical=True) == 1
    db.session.commit()
    assert delivery.reconcile_activity_email() == 0 and rows() == []


@pytest.mark.parametrize("reason", ["opt_out", "replace", "withdraw", "content", "transport", "pause"])
def test_pending_eligibility_changes_cancel_without_submission(enabled, reason, db_app, monkeypatch):
    owner = make_workspace()
    enroll(owner)
    source = record(owner.id)
    assert delivery.reconcile_activity_email() == 1
    now = delivery.utcnow()
    if reason == "opt_out":
        consent.set_preference(db.session, owner.id, "shuffle", False, now)
        consent.set_preference(db.session, owner.id, "shuffle", True, now)
    elif reason == "replace":
        consent.request_replacement(db.session, owner.id, "new@example.test", now)
        consent.change_recipient(db.session, owner.id, "cancel", None, now)
    elif reason == "withdraw":
        withdraw_workspace(db.session, owner.id)
    elif reason == "content":
        source.playlist_name = "Changed name"
    elif reason == "transport":
        monkeypatch.setitem(db_app.config, "EMAIL_TRANSPORT_BACKEND", "smtp")
        monkeypatch.setitem(db_app.config, "EMAIL_SMTP_HOST", "different-host")
    else:
        monkeypatch.setitem(db_app.config, "ACTIVITY_EMAIL_ENABLED", False)
    db.session.commit()
    delivery.reconcile_activity_email()
    delivery.drain_activity_deliveries()
    row, = rows()
    assert row.state == "canceled" and not enabled.messages


def test_definitive_transient_refusals_have_a_budget_and_stable_request(enabled, monkeypatch):
    owner = make_workspace()
    enroll(owner)
    record(owner.id)
    assert delivery.reconcile_activity_email() == 1
    enabled.reply = TransientEmailRefusal("temporary")
    now = delivery.utcnow()
    monkeypatch.setattr(delivery, "utcnow", lambda: now)
    for state in ("retryable", "retryable", "refused"):
        assert delivery.drain_activity_deliveries()[state] == 1
        now += timedelta(minutes=3)
    assert sum(delivery.drain_activity_deliveries().values()) == 0
    row, = rows()
    assert row.state == "refused" and row.attempts == 3
    assert enabled.messages == [enabled.messages[0]] * 3
    assert JobExecution.query.count() == 0


@pytest.mark.parametrize("failure", ["no_receipt", "exception", "claim_crash", "receipt_commit"])
def test_ambiguous_submissions_stay_unknown_through_restart(enabled, failure):
    owner = make_workspace()
    enroll(owner)
    record(owner.id)
    assert delivery.reconcile_activity_email() == 1
    if failure == "claim_crash":
        assert delivery._claim()
    else:
        if failure == "no_receipt":
            enabled.reply = None
        if failure == "exception":
            enabled.reply = TimeoutError()

        def fail_receipt(_mapper, _connection, row):
            if failure == "receipt_commit" and row.state == "accepted":
                raise RuntimeError("receipt write unavailable")

        sql_event.listen(Delivery, "before_update", fail_receipt)
        try:
            assert delivery.drain_activity_deliveries()["unknown"] == 1
        finally:
            sql_event.remove(Delivery, "before_update", fail_receipt)
    assert rows()[0].state == "unknown"
    assert sum(delivery.drain_activity_deliveries().values()) == 0
    assert len(enabled.messages) == (0 if failure == "claim_crash" else 1)
    assert JobExecution.query.count() == 0


@pytest.mark.parametrize("already_accepted", [False, True])
def test_authoritative_busy_correction_cancels_only_unsubmitted_openings(enabled, already_accepted):
    schedule = make_schedule(db.session)
    owner = db.session.get(Workspace, schedule.workspace_id)
    enroll(owner, "routine_busy")
    first = skip(db.session, schedule, 0)
    second = skip(db.session, schedule, 1)
    drain()
    opened, = events(db.session, "opened")
    assert opened.execution_id == second.id
    assert delivery.reconcile_activity_email() == 1
    if already_accepted:
        assert delivery.drain_activity_deliveries()["accepted"] == 1
    finish(db.session, accepted(db.session, schedule, 0), "success")
    drain()
    assert events(db.session, "corrected")[0].root_id == opened.root_id
    assert db.session.get(JobExecution, first.id).status == "skipped"
    assert not delivery.reconcile_activity_email()
    assert not sum(delivery.drain_activity_deliveries().values())
    assert len(enabled.messages) == int(already_accepted)
    assert rows()[0].state == ("accepted" if already_accepted else "canceled")


def test_delayed_projection_preserves_disabled_terminal_source_and_opening_only(enabled, db_app, monkeypatch):
    schedule = make_schedule(db.session)
    owner = db.session.get(Workspace, schedule.workspace_id)
    for kind in ("schedule_run", "routine_partial"):
        enroll(owner, kind)
    with monkeypatch.context() as m:
        m.setitem(db_app.config, "ACTIVITY_EMAIL_ENABLED", False)
        finish(db.session, accepted(db.session, schedule, 0), "partial")
    finish(db.session, accepted(db.session, schedule, 1), "partial")
    drain()
    assert len(events(db.session, "opened")) == 2
    assert delivery.reconcile_activity_email() == 1
    assert delivery.drain_activity_deliveries()["accepted"] == 1
    assert [d.activity_type for d in rows()] == ["routine_partial"]


@pytest.mark.integration
def test_concurrent_postgres_delivery_workers_submit_once(postgres_app, monkeypatch):
    from tests.services.operations.test_repository import race

    sink = Sink()
    monkeypatch.setitem(postgres_app.config, "ACTIVITY_EMAIL_ENABLED", True)
    monkeypatch.setitem(postgres_app.config, "EMAIL_TRANSPORT", sink)
    with postgres_app.app_context():
        owner = make_workspace()
        enroll(owner)
        record(owner.id)

    def reconcile_then_send(_):
        with postgres_app.app_context():
            delivery.reconcile_activity_email()
            return delivery.drain_activity_deliveries()["accepted"]

    assert sum(race(reconcile_then_send)) == len(sink.messages) == 1
    with postgres_app.app_context():
        row, = rows()
        assert row.state == "accepted" and row.attempts == 1


@pytest.mark.parametrize("change", ["opt_out", "replacement", "closure"])
def test_owner_change_after_durable_claim_precedes_any_provider_submission(enabled, change):
    from shuffify.services import account_closure

    owner = make_workspace()
    enroll(owner)
    record(owner.id)
    delivery.reconcile_activity_email()
    claim = delivery._claim()
    assert claim and rows()[0].state == "unknown"
    if change == "closure":
        account_closure.request_close(db.session, owner.user_id, None)
    elif change == "opt_out":
        consent.set_preference(db.session, owner.id, "shuffle", False, delivery.utcnow())
    else:
        consent.request_replacement(db.session, owner.id, "second@example.test", delivery.utcnow())
    db.session.commit()
    assert delivery._deliver(claim) == "canceled" and enabled.messages == []
    assert rows()[0].state == "canceled" and JobExecution.query.count() == 0


def test_grant_scrub_removes_delivery_records_and_account_erasure_preserves_other_owners(enabled):
    from shuffify.services import account_closure
    from shuffify.services.workspace_control import read_control

    owner = make_workspace()
    other = make_workspace("other-scope")
    enroll(owner)
    enroll(other)
    record(owner.id)
    record(other.id)
    assert delivery.reconcile_activity_email() == 2
    assert delivery.drain_activity_deliveries()["accepted"] == 2
    owner_id, user_id, other_id = owner.id, owner.user_id, other.id
    withdraw_workspace(db.session, owner_id)
    db.session.commit()
    for _ in range(25):
        account_closure._erase_grant_page(db.session, owner_id, user_id, 1)
        db.session.commit()
        generation = read_control(db.session, owner_id).generation
        receipt = db.session.get(account_closure.SpotifyGrantErasure, (owner_id, generation))
        if receipt and receipt.local_erased_at:
            break
    assert [d.workspace_id for d in rows()] == [other_id]
    lifecycle = account_closure.request_close(db.session, user_id, None)
    db.session.flush()
    account_closure._erase(db.session, owner.user, lifecycle)
    db.session.commit()
    assert [d.workspace_id for d in rows()] == [other_id]


def test_stale_retryable_mail_is_canceled_when_consent_is_revoked(enabled):
    owner = make_workspace()
    enroll(owner)
    record(owner.id)
    delivery.reconcile_activity_email()
    enabled.reply = TransientEmailRefusal("known refusal")
    assert delivery.drain_activity_deliveries()["retryable"] == 1
    consent.set_preference(db.session, owner.id, "shuffle", False, delivery.utcnow())
    db.session.commit()
    assert rows()[0].state == "canceled"
    assert sum(delivery.drain_activity_deliveries().values()) == 0 and len(enabled.messages) == 1


@pytest.mark.integration
def test_inflight_acceptance_survives_an_optout_that_cancels_the_next_message(postgres_app, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event as ThreadEvent

    from shuffify.services.account_closure import lock_account

    provider_entered, finish_contact, optout_entered = ThreadEvent(), ThreadEvent(), ThreadEvent()
    submitted = []

    def transport(message):
        submitted.append(message)
        provider_entered.set()
        assert finish_contact.wait(4)
        return EmailAcceptance("smtp")

    monkeypatch.setitem(postgres_app.config, "ACTIVITY_EMAIL_ENABLED", True)
    monkeypatch.setitem(postgres_app.config, "EMAIL_TRANSPORT", transport)
    with postgres_app.app_context():
        owner = make_workspace()
        enroll(owner)
        owner_id, user_id = owner.id, owner.user_id
        record(owner_id)
        record(owner_id)
        assert delivery.reconcile_activity_email() == 2

    def send():
        with postgres_app.app_context():
            return delivery.drain_activity_deliveries(limit=1)

    def optout():
        with postgres_app.app_context():
            optout_entered.set()
            lock_account(db.session, user_id)
            consent.set_preference(db.session, owner_id, "shuffle", False, delivery.utcnow())
            db.session.commit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempt = pool.submit(send)
        assert provider_entered.wait(4)
        change = pool.submit(optout)
        try:
            assert optout_entered.wait(4)
        finally:
            finish_contact.set()
        assert attempt.result(timeout=4)["accepted"] == 1
        change.result(timeout=4)
    with postgres_app.app_context():
        assert [row.state for row in rows()] == ["accepted", "canceled"]
        assert sum(delivery.drain_activity_deliveries().values()) == 0
    assert len(submitted) == 1


def two_busy_episodes(enrollment_limit=2):
    schedule = make_schedule(db.session)
    owner = db.session.get(Workspace, schedule.workspace_id)
    enroll(owner, "routine_busy")
    for day in (0, 1, 3, 4):
        skip(db.session, schedule, day)
    drain()
    survivor, redundant = events(db.session, "opened")
    assert delivery.reconcile_activity_email(limit=enrollment_limit) == enrollment_limit
    assert [row.event_id for row in rows()] == [survivor.id, redundant.id][:enrollment_limit]
    return schedule, survivor, redundant


@pytest.mark.parametrize("before", ["pending", "retryable", "accepted", "unknown"])
def test_late_busy_bridge_cancels_only_unsubmitted_redundant_opening(enabled, before):
    schedule, survivor, redundant = two_busy_episodes()
    assert delivery.drain_activity_deliveries(limit=1)["accepted"] == 1
    if before != "pending":
        enabled.reply = {"retryable": TransientEmailRefusal("rate limited"), "accepted": EmailAcceptance("smtp"),
                         "unknown": TimeoutError()}[before]
        assert delivery.drain_activity_deliveries(limit=1)[before] == 1
    assert [row.state for row in rows()] == ["accepted", before]
    submissions_before_bridge = list(enabled.messages)
    bridge = skip(db.session, schedule, 2)
    drain()
    correction, = events(db.session, "corrected")
    assert (correction.root_id, correction.execution_id) == (redundant.root_id, bridge.id)
    expected = "canceled" if before in ("pending", "retryable") else before
    assert [(row.event_id, row.state) for row in rows()] == [(survivor.id, "accepted"), (redundant.id, expected)]
    assert delivery.reconcile_activity_email() == 0
    assert not sum(delivery.drain_activity_deliveries().values())
    assert enabled.messages == submissions_before_bridge


def test_corrected_streak_member_keeps_supported_opening_eligible(enabled):
    schedule = make_schedule(db.session)
    owner = db.session.get(Workspace, schedule.workspace_id)
    enroll(owner, "routine_busy")
    for day in range(6):
        skip(db.session, schedule, day)
    drain()
    survivor, = events(db.session, "opened")
    assert delivery.reconcile_activity_email() == 1

    admitted = finish(db.session, accepted(db.session, schedule, 2), "success")
    drain()
    correction, = events(db.session, "member_corrected")
    assert (correction.root_id, correction.execution_id) == (survivor.root_id, admitted.id)
    assert not events(db.session, "corrected")
    first, second = events(db.session, "opened")
    assert first.id == survivor.id
    assert [(row.event_id, row.state) for row in rows()] == [(survivor.id, "pending")]
    assert delivery.reconcile_activity_email() == 1
    assert delivery.drain_activity_deliveries()["accepted"] == 2
    assert [msg.delivery_id for msg in enabled.messages] == [row.delivery_key for row in rows()]
    assert [row.event_id for row in rows()] == [survivor.id, second.id]


@pytest.mark.integration
@pytest.mark.parametrize("stage", ["enrollment", "inflight_refusal"])
def test_late_bridge_waits_for_concurrent_enrollment_or_submission(postgres_app, monkeypatch, stage):
    import time
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue
    from threading import Event as ThreadEvent

    from sqlalchemy import text

    from shuffify.models.db import Schedule

    sink = Sink()
    delivery_entered, release_delivery = ThreadEvent(), ThreadEvent()
    correction_pid = Queue()
    monkeypatch.setitem(postgres_app.config, "ACTIVITY_EMAIL_ENABLED", True)
    monkeypatch.setitem(postgres_app.config, "EMAIL_TRANSPORT", sink)
    with postgres_app.app_context():
        schedule, _, _ = two_busy_episodes(1 if stage == "enrollment" else 2)
        schedule_id = schedule.id
        assert delivery.drain_activity_deliveries(limit=1)["accepted"] == 1

    def rendezvous():
        delivery_entered.set()
        assert release_delivery.wait(8)

    if stage == "enrollment":
        original = delivery._message

        def after_consent(*args):
            result = original(*args)
            rendezvous()
            return result

        monkeypatch.setattr(delivery, "_message", after_consent)
    else:
        def refuse(message):
            rendezvous()
            raise TransientEmailRefusal("not accepted")

        monkeypatch.setitem(postgres_app.config, "EMAIL_TRANSPORT", refuse)

    def enroll_or_send():
        with postgres_app.app_context():
            if stage == "enrollment":
                return delivery.reconcile_activity_email()
            return delivery.drain_activity_deliveries(limit=1)["retryable"]

    def correct():
        with postgres_app.app_context():
            skip(db.session, db.session.get(Schedule, schedule_id), 2)
            correction_pid.put(db.session.scalar(text("SELECT pg_backend_pid()")))
            drain()

    with ThreadPoolExecutor(max_workers=2) as pool, postgres_app.app_context():
        sending = pool.submit(enroll_or_send)
        assert delivery_entered.wait(5)
        correcting = pool.submit(correct)
        try:
            pid = correction_pid.get(timeout=5)
            deadline = time.monotonic() + 5
            with db.engine.connect() as observer:
                while not observer.scalar(text("SELECT cardinality(pg_blocking_pids(:pid))"), {"pid": pid}):
                    assert time.monotonic() < deadline, "projection never reached the locked opening"
                    time.sleep(0.01)
        finally:
            release_delivery.set()
        assert sending.result(timeout=5) == 1
        correcting.result(timeout=5)
        assert [row.state for row in rows()] == ["accepted", "canceled"]
