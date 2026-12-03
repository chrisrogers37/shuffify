"""Account controls with a real database fence and synthetic HTTP only."""

import threading
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from shuffify.models.db import Schedule, SpotifyConnection, db
from shuffify.services.auth_service import bound_session_token
from shuffify.services.credential_refresher import CredentialRefresher
from shuffify.services.operations.repository import OperationRepository
from shuffify.services.user_service import UserService
from shuffify.services.workspace_control import (
    WorkspaceAdmissionBlocked,
    read_control,
    reopen_workspace,
    reserve_grant_dispatch,
    set_workspace_paused,
    withdraw_workspace,
    withdrawal_is_settled,
)
from shuffify.spotify.dispatch_guard import SpotifyDispatchBlocked
from shuffify.spotify.exceptions import SpotifyRefreshUnavailable
from shuffify.spotify.http_client import SpotifyHTTPClient
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.services.test_credential_refresher import add_workspace
from tests.services.test_credential_refresher import make_postgres_app as make_postgres_app
from tests.services.test_credential_refresher import postgres_app as postgres_app
from tests.workspaces import saved_workspace, session_values


def test_withdrawal_cancels_queue_and_fresh_bind_requires_manual_resume(db_app):
    workspace = saved_workspace("owner")
    workspace_id = workspace.id
    connection = workspace.spotify_connection
    connection.credential_generation = 1
    db.session.commit()
    old_app = connection.client_id
    old_token = session_values(workspace)["spotify_token"]
    old_refresher = CredentialRefresher(
        None, connection.id, client_id=old_app, credential_generation=1, control_generation=0,
    )
    repository = OperationRepository()
    accepted = repository.enqueue(kind="example", workspace_id=workspace_id, targets=["a"], payload={})

    with Session(db.engine) as storage, storage.begin():
        status = withdraw_workspace(storage, workspace_id)
        assert withdraw_workspace(storage, workspace_id) == status
        assert withdrawal_is_settled(storage, workspace_id)
    assert repository.get(accepted.id).journal["result"]["target_status"] == "not_written"
    assert repository.claim() is None

    with Session(db.engine) as storage, storage.begin():
        with pytest.raises(WorkspaceAdmissionBlocked):
            reopen_workspace(storage, workspace_id)
        storage.execute(delete(SpotifyConnection).where(SpotifyConnection.workspace_id == workspace_id))
        reopened = reopen_workspace(storage, workspace_id)
    db.session.expire_all()
    version = (None, None)
    with pytest.raises(SpotifyDispatchBlocked):
        UserService.connect_spotify(
            workspace, {"id": "owner"}, "fresh-grant", client_id=old_app,
            expected_version=version, control_generation=status.generation,
        )
    UserService.connect_spotify(
        workspace, {"id": "owner"}, "fresh-grant", client_id=old_app,
        expected_version=version, control_generation=reopened.generation,
    )
    assert read_control(db.session, workspace_id).state == "paused"
    connection = db.session.scalar(select(SpotifyConnection).where(SpotifyConnection.workspace_id == workspace_id))
    assert connection.id == old_token["connection_id"]
    assert connection.credential_generation == old_token["credential_generation"]
    assert bound_session_token(old_token, connection) is None
    with pytest.raises(SpotifyRefreshUnavailable):
        old_refresher.refresh_token()
    with Session(db.engine) as storage, storage.begin():
        assert set_workspace_paused(storage, workspace_id, False).state == "active"


@pytest.mark.integration
def test_withdrawal_can_commit_after_socket_write_before_response(postgres_app):
    ids = add_workspace()
    engine = db.engine
    sent, release = threading.Event(), threading.Event()
    outcomes = []
    calls = []

    class Spotify(BaseHTTPRequestHandler):
        def do_PUT(self):
            calls.append(self.rfile.read(int(self.headers["Content-Length"])))
            sent.set()
            if release.wait(5):
                self.send_response(204)
                self.end_headers()

    def write(api, url):
        with postgres_app.app_context():
            try:
                outcomes.append(api._request_url("PUT", url, json={"example": True}))
            except Exception as error:
                outcomes.append(error)

    reserve = partial(reserve_grant_dispatch, ids.workspace, ids.connection, ids.binding["credential_generation"])
    api = SpotifyHTTPClient("synthetic", reserve_dispatch=reserve)
    with ThreadingHTTPServer(("127.0.0.1", 0), Spotify) as server:
        url = f"http://127.0.0.1:{server.server_port}/v1/playlists/test"
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        writing = threading.Thread(target=write, args=(api, url), daemon=True)
        writing.start()
        try:
            assert sent.wait(3)
            with Session(engine) as storage, storage.begin():
                withdraw_workspace(storage, ids.workspace)
            assert writing.is_alive()
            with pytest.raises(SpotifyDispatchBlocked):
                api._request_url("PUT", url, json={"example": False})
        finally:
            release.set()
            writing.join(5)
            server.shutdown()
            server_thread.join(5)
            api.close()
    assert outcomes == [None]
    assert len(calls) == 1


def test_paused_schedule_cannot_fire_and_resume_does_not_make_up_missed_slots(db_app):
    from datetime import timedelta

    from shuffify.services.scheduled_admission import ineligible_fire

    workspace_id = saved_workspace("routine-owner").id
    schedule = Schedule(
        workspace_id=workspace_id, job_type="shuffle", target_playlist_id="target",
        algorithm_name="BasicShuffle", schedule_type="interval", schedule_value="daily", timezone="UTC",
    )
    db.session.add(schedule)
    db.session.commit()
    schedule_id = schedule.id
    with Session(db.engine) as storage, storage.begin():
        paused = set_workspace_paused(storage, workspace_id, True)
        current = storage.get(Schedule, schedule_id)
        assert ineligible_fire(storage, current, "", paused.changed_at, "UTC", True) == "workspace_paused"
        resumed = set_workspace_paused(storage, workspace_id, False)
        missed = resumed.changed_at - timedelta(milliseconds=1)
        assert ineligible_fire(storage, current, "", missed, "UTC", True) == "eligibility_changed"


@pytest.mark.integration
def test_pause_cutoff_survives_resume_when_another_transaction_locks_queued_row(postgres_app):
    from shuffify.models.db import JobExecution

    ids = add_workspace()
    repository = OperationRepository()
    accepted = repository.enqueue(kind="example", workspace_id=ids.workspace, targets=["a"], payload={})
    with Session(db.engine) as blocker, blocker.begin():
        blocker.scalar(select(JobExecution).where(JobExecution.id == accepted.id).with_for_update())
        with Session(db.engine) as control, control.begin():
            paused = set_workspace_paused(control, ids.workspace, True)
        with Session(db.engine) as control, control.begin():
            resumed = set_workspace_paused(control, ids.workspace, False)
        assert resumed.cancel_queued_before == paused.cancel_queued_before
        assert repository.get(accepted.id).state == "queued"

    assert repository.claim(operation_id=accepted.id) is None
    canceled = repository.get(accepted.id)
    assert canceled.state == "failed"
    assert canceled.journal["result"]["error_code"] == "workspace_paused"
    fresh = repository.enqueue(kind="example", workspace_id=ids.workspace, targets=["b"], payload={})
    assert repository.claim().operation_id == fresh.id
