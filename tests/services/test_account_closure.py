"""Local closure deadlines, purge scope and browser lifecycle fencing."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from shuffify.models.db import (
    AccountClosure,
    LoginHistory,
    PlaylistPair,
    PlaylistSnapshot,
    Schedule,
    SpotifyConnection,
    User,
    Workspace,
    WorkspaceSettings,
    db,
)
from shuffify.services import account_closure as closure
from shuffify.spotify.cache import SpotifyCache
from tests.routes.test_core_routes import google_callback
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.workspaces import session_values


def _google_account(storage, subject="closed-google"):
    workspace = Workspace(user=User(google_sub=subject))
    storage.add(workspace)
    storage.flush()
    return workspace


@pytest.fixture
def controls(monkeypatch):
    """Drive lifecycle boundary tests through a controllable workspace fence."""
    from shuffify.services import workspace_control

    states = {}
    controls = Mock(spec=workspace_control)

    def withdraw(storage, workspace_id):
        previous = states.get(workspace_id)
        if previous is None or previous.state != "withdrawn":
            generation = previous.generation + 1 if previous else 1
            states[workspace_id] = SimpleNamespace(
                state="withdrawn", generation=generation, changed_at=closure.utcnow(),
            )
        return states[workspace_id]

    def reopen(storage, workspace_id):
        states[workspace_id] = SimpleNamespace(
            state="disconnected", generation=states[workspace_id].generation + 1, changed_at=closure.utcnow(),
        )

    controls.states = states
    controls.withdraw_workspace.side_effect = withdraw
    controls.reopen_workspace.side_effect = reopen
    controls.read_control.side_effect = lambda storage, ws: states.get(ws, SimpleNamespace(state="active"))
    controls.withdrawal_is_settled.return_value = True

    def candidates(storage, after_id, limit):
        withdrawn = [
            ws for ws, control in states.items()
            if control.state == "withdrawn" and not closure.grant_erasure_complete(storage, ws, control.generation)
        ]
        disconnected = [ws for ws, control in states.items() if control.state == "disconnected"]
        withdrawn.extend(storage.scalars(select(SpotifyConnection.workspace_id).where(
            SpotifyConnection.workspace_id.in_(disconnected), SpotifyConnection.spotify_id.is_not(None),
        )))
        return list(storage.execute(select(Workspace.id, Workspace.user_id).where(
            Workspace.id.in_(withdrawn), Workspace.id > after_id,
        ).order_by(Workspace.id).limit(limit)))

    monkeypatch.setattr(closure, "_controls", lambda: controls)
    monkeypatch.setattr(closure, "_grant_candidates", candidates)
    return controls


def test_account_browser_lifecycle_and_expired_google_return(app, monkeypatch, controls):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(closure, "utcnow", lambda: now)
    first, stale, returning = (app.test_client() for _ in range(3))
    from tests.google_sign_in import CLIENT_ID
    app.config["GOOGLE_CLIENT_ID"] = CLIENT_ID
    with app.app_context():
        workspace = _google_account(db.session)
        values = session_values(workspace)
        db.session.commit()
    for browser in (first, stale):
        with browser.session_transaction() as sess:
            sess.update(values)
    assert first.get("/api/account/status").json["state"] == "active"
    response = first.post("/api/account/close")
    assert response.status_code == 200
    assert response.json == {
        "success": True, "state": "closing", "paused": True, "connected": False, "reconnect_ready": False,
        "requested_at": now.isoformat(), "settled_at": None, "purge_at": None,
    }
    assert stale.get("/api/account/status").status_code == 401
    assert first.get("/spotify/connect").location == "/"
    assert first.post("/api/account/restore").status_code == 409
    with app.app_context():
        assert closure.maintain_page(db.session)["settled"] == 1

    # A Google return begun after close signs in only to the account endpoints.
    now += timedelta(seconds=1)
    google_callback(returning, state=f"{now.isoformat()}|fresh-google", sub=values["google_sub"])
    assert returning.get("/api/account/status").json["state"] == "closed"
    assert returning.get("/spotify/connect").location == "/"
    assert returning.post("/api/account/restore").json["state"] == "active"
    assert first.get("/api/account/status").status_code == 401
    assert returning.get("/api/account/status").json["connected"] is False
    google_callback(stale, state=f"{(now - timedelta(seconds=2)).isoformat()}|stale", sub=values["google_sub"])
    assert stale.get("/api/account/status").status_code == 401


def test_account_status_keeps_workspace_pause_independent_of_account_closure(app, controls):
    with app.app_context():
        workspace = _google_account(db.session)
        workspace.spotify_connection = SpotifyConnection(
            spotify_id="synthetic-spotify", encrypted_refresh_token="synthetic", status="ok",
        )
        values = session_values(workspace, access_token=None)
        db.session.commit()
    controls.read_control.side_effect = None
    controls.read_control.return_value = SimpleNamespace(state="paused", generation=2)
    browser = app.test_client()
    with browser.session_transaction() as sess:
        sess.update(values)
    assert browser.get("/api/account/status").json == {
        "success": True, "state": "active", "paused": True, "connected": True, "reconnect_ready": True,
        "requested_at": None, "settled_at": None, "purge_at": None,
    }


@pytest.mark.integration
def test_purge_boundary_and_no_stale_google_fallthrough(app, postgres_repository, monkeypatch, controls):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(closure, "utcnow", lambda: now)
    admission = Mock()
    monkeypatch.setattr(closure, "_erase_admissions", lambda user: admission(user.id))
    with Session(postgres_repository.engine) as storage:
        workspace = _google_account(storage)
        user, owner = workspace.user.id, workspace.id
        storage.add(LoginHistory(user_id=user, ip_address="127.0.0.1", login_type="oauth_initial"))
        storage.add(PlaylistSnapshot(
            workspace_id=owner, playlist_id="playlist", playlist_name="cache", track_uris_json="[]",
        ))
        schedule = Schedule(workspace_id=owner, job_type="shuffle", target_playlist_id="playlist")
        storage.add(schedule)
        unrelated = _google_account(storage, "unrelated-google").user.id
        storage.commit()
        epoch = closure.request_close(storage, user, None).session_epoch
        storage.commit()
        assert storage.get(Schedule, schedule.id).is_enabled is False
        assert closure.maintain_page(storage, limit=1)["settled"] == 1
        assert closure.maintain_page(storage, limit=1)["grants_erased"] == 1
        deadline = storage.get(AccountClosure, user).purge_at
        assert deadline == now + timedelta(days=14)
        now = deadline - timedelta(microseconds=1)
        assert closure.maintain_page(storage)["purged"] == 0
        assert storage.query(LoginHistory).count() == 1
        now = deadline
        with pytest.raises(closure.AccountConflict):
            closure.restore(storage, user, epoch)
        storage.rollback()
        assert closure.maintain_page(storage)["purged"] == 1
        assert closure.maintain_page(storage)["purged"] == 0
        admission.assert_called_once_with(user)
        assert storage.get(User, user) is None
        assert storage.get(User, unrelated) is not None
        assert storage.query(LoginHistory).count() == 0
        assert not closure.google_return_is_current(storage, deadline - timedelta(seconds=1))
        assert not closure.google_return_is_current(storage, None)


def test_grant_purge_waits_for_withdrawal_and_cache_pages(app, monkeypatch, controls):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(closure, "utcnow", lambda: now)
    controls.withdrawal_is_settled.return_value = False
    cache = Mock()
    cache.purge_account_page.side_effect = [(315, False), (0, True)]
    monkeypatch.setattr("shuffify.get_spotify_cache", lambda: cache)
    with app.app_context():
        workspace = _google_account(db.session)
        workspace.spotify_connection = SpotifyConnection(spotify_id="synthetic-spotify")
        db.session.commit()
        user, owner = workspace.user_id, workspace.id
        epoch = closure.request_close(db.session, user, None).session_epoch
        db.session.commit()
        controls.withdraw_workspace.assert_called_once_with(db.session, owner)
        assert closure.maintain_page(db.session)["pending"] == 1
        cache.purge_account_page.assert_not_called()
        controls.withdrawal_is_settled.return_value = True
        assert closure.maintain_page(db.session)["settled"] == 1
        assert db.session.get(AccountClosure, user).purge_at == now + timedelta(days=14)
        cache.purge_account_page.assert_not_called()
        closure.restore(db.session, user, epoch)
        db.session.commit()
        controls.reopen_workspace.assert_not_called()
        now += timedelta(minutes=15)
        assert closure.maintain_page(db.session)["grants_pending"] == 1
        assert closure.maintain_page(db.session)["grants_erased"] == 1
        assert cache.purge_account_page.call_args_list == [
            (("synthetic-spotify", 0, 100), {}), (("synthetic-spotify", 315, 100), {}),
        ]
        controls.reopen_workspace.assert_called_once_with(db.session, owner)
        assert db.session.get(Workspace, owner).spotify_connection.spotify_id is None


def test_cache_page_deletes_only_reserved_account_keys():
    from hashlib import sha256

    redis = Mock()
    account = "synthetic-spotify"
    digest = sha256(account.encode()).hexdigest()
    expected = f"shuffify:cache:tracks_account_v2:playlist-hash:{digest}".encode()
    other = f"shuffify:cache:search:{digest}".encode()
    redis.scan.return_value = 4, [expected, other]
    assert SpotifyCache(redis).purge_account_page(account, 3, 1) == (4, False)
    assert redis.delete.call_args_list == [
        ((expected,), {}),
        (("shuffify:cache:user:synthetic-spotify", "shuffify:cache:playlists:synthetic-spotify"), {}),
    ]


def test_standalone_grant_erasure_precedes_reopen_and_preserves_generation(app, controls):
    with app.app_context():
        workspace = _google_account(db.session)
        workspace.spotify_connection = SpotifyConnection(
            spotify_id="scope-a", spotify_display_name="provider profile", credential_generation=6,
        )
        db.session.add(PlaylistSnapshot(
            workspace=workspace, playlist_id="playlist", playlist_name="Spotify history", track_uris_json="[]",
        ))
        other = _google_account(db.session, "unrelated")
        other.spotify_connection = SpotifyConnection(spotify_id="scope-b")
        db.session.commit()
        user, owner, other_id = workspace.user_id, workspace.id, other.id
        controls.withdraw_workspace(db.session, owner)
        assert closure.maintain_page(db.session, limit=1)["grants_pending"] == 1
        controls.reopen_workspace.assert_not_called()
        assert closure.maintain_page(db.session, limit=1)["grants_erased"] == 1
        controls.reopen_workspace.assert_called_once_with(db.session, owner)
        assert closure.grant_erasure_complete(db.session, owner, 1)
        assert db.session.get(User, user).is_active
        assert db.session.get(Workspace, owner).spotify_connection.credential_generation == 6
        assert db.session.get(Workspace, owner).spotify_connection.spotify_id is None
        assert db.session.get(Workspace, other_id).spotify_connection.spotify_id == "scope-b"
        controls.withdraw_workspace(db.session, owner)
        assert not closure.grant_erasure_complete(db.session, owner, 3)
        assert closure.maintain_page(db.session)["grants_erased"] == 1
        assert closure.grant_erasure_complete(db.session, owner, 3)
        assert not closure.grant_erasure_complete(db.session, owner, 1)


@pytest.mark.integration
def test_restore_wins_before_deadline_while_purge_waits_on_postgres(
    postgres_repository, monkeypatch, controls,
):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(closure, "utcnow", lambda: now)
    engine = postgres_repository.engine
    with Session(engine) as storage:
        user = _google_account(storage).user_id
        epoch = closure.request_close(storage, user, None).session_epoch
        storage.commit()
        assert closure.maintain_page(storage)["settled"] == 1
        deadline = storage.get(AccountClosure, user).purge_at
        storage.rollback()
        now = deadline - timedelta(microseconds=1)
        closure.restore(storage, user, epoch)
        now = deadline
        started = Event()

        def maintain():
            with Session(engine) as concurrent:
                started.set()
                return closure.maintain_page(concurrent)

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(maintain)
            try:
                assert started.wait(5)
            finally:
                storage.commit()
            assert future.result(timeout=10)["purged"] == 0
        assert storage.get(User, user).is_active


def test_legacy_disconnected_grant_scrubs_identifiers_before_reopen(app, controls):
    from shuffify.services.scheduler_service import ScheduleError, SchedulerService

    with app.app_context():
        workspace = _google_account(db.session)
        workspace.spotify_connection = SpotifyConnection(spotify_id="old-account", credential_generation=5)
        workspace.settings = WorkspaceSettings(
            theme="dark", default_algorithm_params={"spotify_uri": "old-track"}, extra={"playlist": "old-target"},
        )
        schedule = Schedule(
            workspace_id=workspace.id, job_type="shuffle", target_playlist_id="old-target",
            target_playlist_name="Private name", source_playlist_ids=["old-source"],
            algorithm_params={"provider_uri": "old-track"},
        )
        db.session.add(schedule)
        db.session.add(PlaylistPair(
            workspace_id=workspace.id, production_playlist_id="old-target", archive_playlist_id="old-archive",
        ))
        db.session.commit()
        owner = workspace.id
        controls.states[owner] = SimpleNamespace(state="disconnected", generation=7, changed_at=closure.utcnow())
        assert closure.maintain_page(db.session)["grants_erased"] == 1
        assert closure.grant_erasure_complete(db.session, owner, 8)
        assert schedule.target_playlist_id == ""
        assert schedule.target_playlist_name is None
        assert schedule.source_playlist_ids == []
        assert schedule.algorithm_params == {}
        assert not schedule.is_enabled
        assert db.session.query(PlaylistPair).count() == 0
        assert workspace.spotify_connection.spotify_id is None
        assert workspace.spotify_connection.credential_generation == 5
        assert workspace.settings.theme == "dark"
        assert workspace.settings.default_algorithm_params == {}
        assert workspace.settings.extra is None
        with pytest.raises(ScheduleError):
            SchedulerService.update_schedule(schedule.id, owner, is_enabled=True)
        SchedulerService.update_schedule(schedule.id, owner, target_playlist_id="new-target")
        assert schedule.target_playlist_id == "new-target"


def test_overdue_erasure_uses_original_withdrawal_and_reports_retained_field_names(app, controls, monkeypatch):
    from redis.exceptions import ConnectionError

    withdrew = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = withdrew + timedelta(days=5)
    monkeypatch.setattr(closure, "utcnow", lambda: now)
    report = Mock()
    monkeypatch.setattr(closure, "_report_overdue_grants", report)
    cache = Mock()
    cache.purge_account_page.side_effect = ConnectionError("synthetic Redis outage")
    monkeypatch.setattr("shuffify.get_spotify_cache", lambda: cache)
    with app.app_context():
        workspace = _google_account(db.session)
        workspace.spotify_connection = SpotifyConnection(spotify_id="private-spotify-id")
        db.session.commit()
        owner = workspace.id
        controls.states[owner] = SimpleNamespace(state="withdrawn", generation=7, changed_at=withdrew)
        result = closure.maintain_page(db.session)
        cache.purge_account_page.assert_called_once_with("private-spotify-id", 0, 100)
        assert result["grants_overdue"] == result["grants_pending"] == 1
        assert result["retained_identifiers"] == [{
            "workspace_id": owner, "generation": 7, "withdrawn_at": withdrew.isoformat(),
            "overdue": True, "retained_identifiers": ["spotify_id"],
        }]
        assert "private-spotify-id" not in str(result)
        report.assert_called_once_with()


@pytest.mark.integration
def test_maintenance_filters_idle_closures_before_locking(postgres_repository, controls, monkeypatch):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(closure, "utcnow", lambda: now)
    sign_in_lock = Mock(wraps=closure.lock_sign_in)
    monkeypatch.setattr(closure, "lock_sign_in", sign_in_lock)
    monkeypatch.setattr(closure, "_erase_admissions", lambda user: None)

    with Session(postgres_repository.engine) as storage:
        idle = _google_account(storage, "idle").user_id
        due = _google_account(storage, "due").user_id
        for user_id in (idle, due):
            closure.request_close(storage, user_id, None)
        storage.commit()

        assert closure.maintain_page(storage)["settled"] == 2
        sign_in_lock.assert_not_called()
        # The lower-ID idle closure cannot consume the sole page slot.
        due_record = storage.get(AccountClosure, due)
        due_record.purge_at = now
        due_record.requested_at = due_record.settled_at = now - timedelta(days=14)
        storage.commit()
        result = closure.maintain_page(storage, limit=1)
        assert result["purged"] == 1
        assert result["next_after_id"] == due
        assert storage.get(User, idle) is not None
        sign_in_lock.assert_called_once_with(storage)
        sign_in_lock.reset_mock()
        assert closure.maintain_page(storage, limit=1)["next_after_id"] is None
        sign_in_lock.assert_not_called()
