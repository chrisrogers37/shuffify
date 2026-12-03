"""Exercise withdrawal, offline closure settlement, and Google-only restore through HTTP."""

from datetime import datetime, timedelta
from time import monotonic, sleep

from tests.e2e.conftest import App, pid


def test_withdraw_and_restore_one_workspace_leaves_the_other_app_and_playlist_intact(fake):
    alice = App("alice", fake.display_name("alice"))
    bob = App("bob", fake.display_name("bob"))
    playlist = pid("alice-morning-mix")
    original = fake.uris(playlist)
    assert original
    alice.ok("post", "/account/pause", json={"paused": True})
    alice.ok("post", "/account/disconnect", json={})
    assert not alice.ok("get", "/account/status")["connected"]
    assert bob.ok("get", "/library")["sections"]
    alice.ok("post", "/account/close", json={})
    alice.http.close()

    # No open browser session or scheduled routine is needed for the worker to settle.
    returning = App("alice", fake.display_name("alice"), connect=False, landing="/settings")
    deadline = monotonic() + 150
    while True:
        status = returning.ok("get", "/account/status")
        if status["state"] == "closed":
            break
        assert status["state"] == "closing" and monotonic() < deadline, status
        sleep(2)
    settled = datetime.fromisoformat(status["settled_at"])
    assert datetime.fromisoformat(status["purge_at"]) == settled + timedelta(days=14)

    restored = returning.ok("post", "/account/restore", json={})
    assert restored["state"] == "active"
    assert restored["connected"] is False
    assert fake.uris(playlist) == original
    assert bob.ok("get", "/account/status")["connected"]


def test_worker_detects_revocation_with_no_browser_or_routine(fake):
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import NullPool

    from config import HarnessConfig

    alice = App("alice", fake.display_name("alice"))
    alice.ok("post", "/account/pause", json={"paused": True})
    alice.http.close()
    fake.arm(operation="POST /api/token", kind="grant_revoked")
    HarnessConfig.assert_safe()
    engine = create_engine(HarnessConfig.SQLALCHEMY_DATABASE_URI, poolclass=NullPool)
    try:
        # Make the twelve-hour probe due without keeping a session open or waiting twelve hours.
        with engine.begin() as conn:
            row = conn.execute(text(
                "UPDATE spotify_connections SET grant_probe_at = now() "
                "WHERE client_id = :client_id RETURNING id"
            ), {"client_id": alice.client_id}).one()
            connection_id = row.id
        deadline = monotonic() + 90
        while True:
            with engine.connect() as conn:
                retained = conn.execute(text(
                    "SELECT encrypted_refresh_token IS NOT NULL FROM spotify_connections WHERE id = :id"
                ), {"id": connection_id}).scalar_one_or_none()
            if not retained:
                break
            assert monotonic() < deadline, "idle worker never detected external withdrawal"
            sleep(1)
    finally:
        engine.dispose()
