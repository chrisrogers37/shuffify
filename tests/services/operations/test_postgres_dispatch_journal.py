"""A lost PostgreSQL dispatch reservation on either side of a fake Spotify write."""

from contextlib import contextmanager

import pytest
from sqlalchemy import text

from harness.fake_spotify import spotify_id
from shuffify.models.db import db
from shuffify.services import workspace_control
from shuffify.services.operations.repository import OperationRepository
from shuffify.spotify.observation import current_observer
from shuffify.worker import OperationWorker
from tests.services.operations.test_read_deferral_budget import make_due
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.services.test_credential_refresher import add_workspace, wait_for
from tests.services.test_credential_refresher import fake_spotify as fake_spotify
from tests.services.test_credential_refresher import fake_spotify_server as fake_spotify_server
from tests.services.test_credential_refresher import make_postgres_app as make_postgres_app
from tests.services.test_credential_refresher import postgres_app as postgres_app


@pytest.mark.integration
@pytest.mark.parametrize("when", ["before send", "after send"])
def test_lost_reservation_records_whether_spotify_received_the_write(postgres_app, fake_spotify, monkeypatch, when):
    owner = add_workspace()
    store = fake_spotify.config["STORE"]
    playlist_id = spotify_id("playlist", "alice-morning-mix")
    playlist = store.playlists[playlist_id]
    baseline = playlist.uris
    desired = list(reversed(baseline))
    repository = OperationRepository(db.engine)
    row = repository.enqueue(kind="example", workspace_id=owner.workspace, targets=[playlist_id], payload={})

    def handler(runtime):
        return {"success": runtime.api.update_playlist_tracks(playlist_id, desired)}

    worker = OperationWorker(postgres_app, repository=repository, handlers={"example": handler}, heartbeat_interval=0)
    locked_dispatch = workspace_control._locked_dispatch
    dropped = False

    @contextmanager
    def drop_write_connection(engine, workspace_id):
        nonlocal dropped
        with locked_dispatch(engine, workspace_id) as (session, current):
            dispatch = current_observer()
            if dropped or dispatch is None or dispatch.active_batch is None:
                yield session, current
                return
            dropped = True
            if when == "after send":
                yield session, current
                assert wait_for(lambda: playlist.uris == desired)
            # Disconnect only this reservation's PostgreSQL backend. The worker's
            # separate queue connection can still checkpoint the dispatch evidence.
            session.execute(text("SELECT pg_terminate_backend(pg_backend_pid())"))
            pytest.fail("PostgreSQL did not disconnect the reservation")

    def writes():
        return [call["operation"] for call in store.calls if call["operation"].startswith("PUT ")]

    monkeypatch.setattr(workspace_control, "_locked_dispatch", drop_write_connection)
    completed = worker.run_once(row.id)
    assert dropped
    operation = repository.get(row.id)
    batch = operation.journal["plans"][0]["batches"][0]
    if when == "before send":
        assert not completed and operation.state == "running" and operation.lease_owner is None
        assert batch["state"] == "prepared" and batch["attempts"] == 0
        assert "dispatched_at" not in batch and "transport_error" not in batch
        assert operation.journal["read_retry"]["attempts"] == 1
        assert writes() == [] and playlist.uris == baseline
        make_due(worker, row.id)
        assert worker.run_once(row.id)
        assert repository.get(row.id).state == "succeeded"
        assert writes() == ["PUT /playlists/{playlist_id}/items"] and playlist.uris == desired
    else:
        assert batch["attempts"] == 1 and batch["transport_error"] == "OperationalError"
        assert "dispatched_at" in batch and "read_retry" not in operation.journal
        assert completed
        assert operation.state == "rolled_back"
        assert playlist.uris == baseline
        assert writes() == ["PUT /playlists/{playlist_id}/items"] * 2
