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
    assert datetime.fromisoformat(status["purge_at"]) - datetime.fromisoformat(status["settled_at"]) == timedelta(days=14)

    restored = returning.ok("post", "/account/restore", json={})
    assert restored["state"] == "active"
    assert restored["connected"] is False
    assert fake.uris(playlist) == original
    assert bob.ok("get", "/account/status")["connected"]
