"""The reviewed starter slot has the same identity through preview, refresh and admission."""

from datetime import datetime, timedelta
from threading import Event
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from shuffify.enums import BrokenReason, ConnectionStatus
from shuffify.models.db import Schedule, db
from shuffify.scheduler import get_schedule_registration
from shuffify.services.operations.commands.routine_capture import CaptureRejected, capture_schedule, recapture
from shuffify.services.operations.commands.routine_schemas import ScheduleRunCommand
from shuffify.services.operations.repository import OperationRepository
from shuffify.services.schedule_fire_outcomes import process_scheduled_fire
from shuffify.services.schedule_utils import schedule_revision, stored_definition
from shuffify.services.scheduled_admission import build_cadence, starter_first_outcomes, starter_next_due
from shuffify.services.worker_control import WorkerControlClient
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.services.operations.test_scheduled_admission import NOW, submit
from tests.services.operations.test_scheduled_admission import schedule as schedule
from tests.services.operations.test_scheduler_recovery import executions, runtime
from tests.services.operations.test_scheduler_recovery import scheduler_clock as scheduler_clock
from tests.services.operations.test_worker_scheduler_postgres import make_schedule


@pytest.mark.parametrize(
    "zone, expression, after, expected",
    [
        ("America/New_York", "30 1 * * *", "2026-11-01T05:00", "2026-11-01T05:30"),
        ("America/New_York", "30 1 * * *", "2026-11-01T05:30", "2026-11-02T06:30"),
        ("America/New_York", "30 1 * * sun", "2026-11-01T06:00", "2026-11-08T06:30"),
        ("America/New_York", "30 2 * * *", "2026-03-08T06:00", "2026-03-09T06:30"),
        ("America/New_York", "30 2 * * sun", "2026-03-08T06:00", "2026-03-15T06:30"),
        ("Australia/Lord_Howe", "45 1 * * *", "2026-04-04T14:00", "2026-04-04T14:45"),
        ("Australia/Lord_Howe", "45 1 * * *", "2026-04-04T14:45", "2026-04-05T15:15"),
        ("Australia/Lord_Howe", "15 2 * * *", "2026-10-03T14:00", "2026-10-04T15:15"),
    ],
)
def test_preview_and_cadence_share_daily_and_weekly_gap_and_fold_policy(zone, expression, after, expected):
    now = datetime.fromisoformat(after + "+00:00")
    expected = datetime.fromisoformat(expected + "+00:00")
    row = SimpleNamespace(
        schedule_type="cron", schedule_value=expression, timezone=zone, starter_policy_version=1,
    )
    assert starter_next_due(row, now) == expected
    row.created_at, row.starter_first_due_at = now, expected
    trigger = build_cadence(row).trigger
    assert trigger.get_next_fire_time(None, now + timedelta(microseconds=1)) == expected
    assert trigger.get_next_fire_time(expected, expected) == starter_next_due(row, expected)


def _save_starter(schedule):
    before = NOW - timedelta(seconds=1)
    schedule.schedule_type = "cron"
    schedule.schedule_value = f"{NOW.minute} {NOW.hour} * * *"
    schedule.starter_policy_version = 1
    schedule.starter_first_due_at = NOW
    schedule.definition_changed_at = before
    schedule.target_playlist_name = "The reviewed playlist"
    db.session.commit()


def _registration(snapshot, schedule_id):
    return snapshot["registrations"][str(schedule_id)]


def test_starter_changes_fingerprint_and_worker_revision_without_changing_public_definition(schedule, db_app):
    _save_starter(schedule)
    original_definition = stored_definition(schedule)
    original = build_cadence(schedule).fingerprint, schedule_revision(schedule)
    schedule.starter_first_due_at += timedelta(days=1)
    successor = build_cadence(schedule).fingerprint, schedule_revision(schedule)
    assert all(before != after for before, after in zip(original, successor))
    schedule.starter_policy_version = None
    schedule.starter_first_due_at = None
    legacy = build_cadence(schedule).fingerprint, schedule_revision(schedule)
    assert all(before != after for before, after in zip(successor, legacy))
    assert stored_definition(schedule) == original_definition


def test_default_off_gates_stale_due_and_expired_starter_work(schedule, db_app, scheduler_clock):
    _save_starter(schedule)
    repository = OperationRepository()
    assert submit(repository, schedule).code == "starter_disabled"
    skipped = process_scheduled_fire(
        repository, schedule.id, build_cadence(schedule).fingerprint, NOW,
        clock=lambda: NOW + timedelta(days=2), is_leader=lambda: True, default_timezone="UTC",
    )
    assert skipped.code == "starter_disabled"
    with runtime(db_app, repository, scheduler_clock) as worker:
        assert worker.ready.wait(2)
        assert _registration(worker.registration_snapshot([schedule.id]), schedule.id) is None
    assert executions(repository) == []


def test_crossing_due_between_scan_and_install_keeps_first_slot(schedule, db_app, scheduler_clock, monkeypatch):
    db_app.config["ROUTINE_STARTER_ENABLED"] = True
    _save_starter(schedule)
    repository = OperationRepository()
    scanned, install, firing, finish, admitted = (Event() for _ in range(5))

    def admit(*args, **kwargs):
        firing.set()
        assert finish.wait(2)
        return process_scheduled_fire(*args, **kwargs)

    worker = runtime(db_app, repository, scheduler_clock, admitted=admitted, admission_callback=admit)
    ensure_scheduler = worker._ensure_scheduler

    def barrier():
        scanned.set()
        assert install.wait(2)
        ensure_scheduler()

    monkeypatch.setattr(worker, "_ensure_scheduler", barrier)
    monkeypatch.setattr(
        WorkerControlClient, "registrations", lambda _client, ids: worker.registration_snapshot(ids),
    )
    try:
        assert get_schedule_registration(schedule, include_starter_timing=True)["starter_timing"] == {
            "state": "pending", "scheduled_for": None,
        }
        worker.start()
        assert scanned.wait(2)
        scheduler_clock[0] = NOW + timedelta(seconds=1)
        install.set()
        assert worker.ready.wait(2) and firing.wait(2)
        registration = get_schedule_registration(schedule, include_starter_timing=True)
        assert registration["status"] == "registered"
        assert registration["next_run_at"] is None
        assert registration["starter_timing"] == {"state": "due", "scheduled_for": NOW.isoformat()}
        assert "starter_timing" not in get_schedule_registration(schedule)
        finish.set()
        assert admitted.wait(2)
        assert worker.wait_applied(worker.request_refresh(), 2)
        (row,) = executions(repository)
        assert row.scheduled_for == NOW
        assert row.payload["command"]["starter_attribution"]["timezone"] == "UTC"
        after = get_schedule_registration(schedule, include_starter_timing=True)
        assert after["starter_timing"]["state"] == "future"
        assert after["next_run_at"] == (NOW + timedelta(days=1)).isoformat()
    finally:
        install.set()
        finish.set()
        worker.close()


def test_startup_recovers_first_at_inclusive_grace_after_delayed_commit_once(schedule, db_app, scheduler_clock):
    db_app.config["ROUTINE_STARTER_ENABLED"] = True
    scheduler_clock[0] = NOW + timedelta(seconds=1)
    _save_starter(schedule)
    assert schedule.definition_changed_at < NOW
    scheduler_clock[0] = NOW + timedelta(hours=1)
    repository = OperationRepository()
    admitted = Event()
    schedule_id = schedule.id
    with runtime(db_app, repository, scheduler_clock, admitted=admitted) as worker:
        assert worker.ready.wait(2) and admitted.wait(2)
        (row,) = executions(repository)
        assert row.scheduled_for == NOW
    with runtime(db_app, repository, scheduler_clock) as worker:
        assert worker.ready.wait(2)
        assert worker._scheduler.get_job(f"starter_{schedule_id}") is None
        assert [row.scheduled_for for row in executions(repository)] == [NOW]


def test_long_outage_records_one_history_skip_and_exposes_next_future(schedule, db_app, scheduler_clock, monkeypatch):
    db_app.config["ROUTINE_STARTER_ENABLED"] = True
    _save_starter(schedule)
    scheduler_clock[0] = NOW + timedelta(days=30, hours=2)
    repository = OperationRepository()
    missed = Event()
    schedule_id = schedule.id

    def on_event(name, _value):
        if name == "missed":
            missed.set()

    def forbidden(*args, **kwargs):
        pytest.fail("The expired first occurrence must remain history-only")

    monkeypatch.setattr("shuffify.services.scheduled_admission.capture_schedule", forbidden)
    monkeypatch.setattr("shuffify.spotify.api.SpotifyAPI.__init__", forbidden)
    with runtime(db_app, repository, scheduler_clock, event_callback=on_event) as worker:
        assert worker.ready.wait(2) and missed.wait(2)
        assert worker.wait_applied(worker.request_refresh(), 2)
        registration = _registration(worker.registration_snapshot([schedule_id]), schedule_id)
        assert registration["starter_timing"] == {"state": "missed", "scheduled_for": NOW.isoformat()}
        assert registration["next_run_at"] == (NOW + timedelta(days=31)).isoformat()
    with runtime(db_app, repository, scheduler_clock) as worker:
        assert worker.ready.wait(2)
        assert worker._scheduler.get_job(f"starter_{schedule_id}") is None
        (row,) = executions(repository)
        assert row.kind is None and row.scheduled_for is None
        assert row.started_at == NOW and row.result_json["schedule_skip_code"] == "misfire"


@pytest.mark.parametrize("change", ["pause_resume", "timing_edit", "definition_edit"])
def test_superseded_first_slot_never_enters_queue_or_history(schedule, db_app, scheduler_clock, change):
    db_app.config["ROUTINE_STARTER_ENABLED"] = True
    _save_starter(schedule)
    cadence = build_cadence(schedule)
    scheduler_clock[0] = NOW + timedelta(hours=2)
    if change == "pause_resume":
        schedule.is_enabled = False
        db.session.commit()
        schedule.is_enabled = True
    elif change == "timing_edit":
        revised = NOW + timedelta(minutes=1)
        schedule.schedule_value = f"{revised.minute} {revised.hour} * * *"
        schedule.starter_first_due_at = starter_next_due(schedule, scheduler_clock[0])
    else:
        schedule.target_playlist_name = "A later name"
    db.session.commit()
    repository = OperationRepository()
    old = process_scheduled_fire(
        repository, schedule.id, cadence.fingerprint, NOW,
        clock=lambda: scheduler_clock[0], is_leader=lambda: True, default_timezone="UTC",
    )
    assert old.code == ("cadence_changed" if change == "timing_edit" else "eligibility_changed")
    with runtime(db_app, repository, scheduler_clock) as worker:
        assert worker.ready.wait(2)
        registration = _registration(worker.registration_snapshot([schedule.id]), schedule.id)
        assert registration["starter_timing"]["state"] == "future"
        assert datetime.fromisoformat(registration["next_run_at"]) > scheduler_clock[0]
        assert executions(repository) == []


def test_manual_gate_replays_accepted_intent_and_keeps_original_attribution(schedule, db_app):
    _save_starter(schedule)
    repository = OperationRepository()
    owner, schedule_id = schedule.workspace_id, schedule.id

    def factory(storage):
        command = capture_schedule(storage, owner, schedule_id)
        return command.reserved_targets, {"version": 1, "command": command.model_dump(mode="json")}

    def enqueue(key):
        return repository.enqueue(
            kind="schedule_run", workspace_id=owner, schedule_id=schedule_id, request_key=key,
            intent={"schedule_id": schedule_id}, command_factory=factory,
        )

    with pytest.raises(CaptureRejected, match="temporarily unavailable") as rejected:
        enqueue("blocked")
    assert rejected.value.code == "starter_unavailable"
    db_app.config["ROUTINE_STARTER_ENABLED"] = True
    accepted = enqueue("accepted")
    command = ScheduleRunCommand.model_validate(accepted.payload["command"])
    assert command.triggered_by == "manual"
    assert command.starter_attribution.model_dump() == {
        "policy_version": 1, "schedule_id": schedule_id, "schedule_created_at": schedule.created_at.isoformat(),
        "target_label": "The reviewed playlist", "timezone": "UTC",
    }
    db_app.config["ROUTINE_STARTER_ENABLED"] = False
    assert enqueue("accepted").id == accepted.id
    with Session(db.engine) as storage:
        assert recapture(storage, owner, command).starter_attribution == command.starter_attribution
    schedule.target_playlist_name = "Renamed"
    schedule.timezone = "America/New_York"
    schedule.starter_policy_version = None
    schedule.starter_first_due_at = None
    db.session.commit()
    with Session(db.engine) as storage:
        assert recapture(storage, owner, command).starter_attribution == command.starter_attribution
        legacy = capture_schedule(storage, owner, schedule_id)
        assert "starter_attribution" not in legacy.model_dump(mode="json")
        assert ScheduleRunCommand.model_validate(legacy.model_dump(mode="json")) == legacy


@pytest.mark.integration
def test_postgres_persists_exact_first_slot_history_and_keeps_it_settled(postgres_repository, db_app):
    db_app.config["ROUTINE_STARTER_ENABLED"] = True
    schedule_id = make_schedule(postgres_repository).id
    with Session(postgres_repository.engine) as storage, storage.begin():
        schedule = storage.get(Schedule, schedule_id)
        schedule.schedule_type = "cron"
        schedule.schedule_value = f"{NOW.minute} {NOW.hour} * * *"
        schedule.starter_policy_version = 1
        schedule.starter_first_due_at = NOW
        schedule.definition_changed_at = NOW - timedelta(seconds=1)
        cadence = build_cadence(schedule).fingerprint

    def fire(when):
        return process_scheduled_fire(
            postgres_repository, schedule_id, cadence, NOW,
            clock=lambda: when, is_leader=lambda: True, default_timezone="UTC",
        )

    assert fire(NOW + timedelta(days=30)).code == "misfire"
    assert fire(NOW).code == "first_already_settled"
    with Session(postgres_repository.engine) as storage:
        schedule = storage.get(Schedule, schedule_id)
        assert starter_first_outcomes(storage, [schedule]) == {schedule_id: "misfire"}
    (row,) = executions(postgres_repository)
    assert row.kind is None and row.scheduled_for is None


def test_broken_connection_settles_exact_first_slot_but_not_an_ordinary_slot(schedule, db_app):
    db_app.config["ROUTINE_STARTER_ENABLED"] = True
    _save_starter(schedule)
    connection = schedule.workspace.spotify_connection
    connection.status = ConnectionStatus.BROKEN
    connection.broken_reason = BrokenReason.APP_REJECTED
    db.session.commit()
    repository = OperationRepository()
    fingerprint = build_cadence(schedule).fingerprint
    for due in (NOW, NOW, NOW + timedelta(days=1)):
        result = process_scheduled_fire(
            repository, schedule.id, fingerprint, due, clock=lambda: due,
            is_leader=lambda: True, default_timezone="UTC",
        )
        assert result.code in {"app_broken", "first_already_settled"}
    row, = executions(repository)
    assert row.started_at == NOW and row.status == "skipped" and row.kind is None
    assert row.result_json["schedule_skip_code"] == "app_broken"
