"""A workspace's own Spotify app: saved, connected through, and the only app its Spotify calls use."""

from tests.e2e.conftest import App


def library_ids(app):
    sections = app.ok("get", "/library")["sections"]
    return {row["id"] for rows in sections.values() for row in rows}


def test_a_new_workspace_saves_its_app_then_connects_and_reads_its_playlists(fake):
    alice = App("alice", fake.display_name("alice"), connect=False)
    setup = alice.ok("get", "/session")["setup"]
    assert (setup["spotify_app"], setup["spotify_connected"]) == ("none", False)
    refused = alice.get("/api/library")
    assert (refused.status_code, refused.json()["error_code"]) == (401, "spotify_not_connected")

    saved = alice.save_app(setup["redirect_url"])
    assert saved.status_code == 200, saved.text
    assert saved.json()["status"] == "unchecked"
    assert "client_id" not in saved.json()
    assert alice.ok("get", "/session")["setup"]["spotify_app_pending"] is True
    assert alice.ok("get", "/session")["setup"]["spotify_connected"] is False

    assert alice.connect()["setup"]["spotify_connected"] is True
    assert library_ids(alice)


def test_cancel_on_spotifys_dialog_is_the_connect_notice_until_a_connect(fake):
    alice = App("alice", fake.display_name("alice"), connect=False)
    saved = alice.save_app(alice.ok("get", "/session")["setup"]["redirect_url"])
    assert saved.status_code == 200, saved.text

    authorize = alice.get("/spotify/connect", allow_redirects=False).headers["Location"]
    callback = alice.get(f"{authorize}&deny=1", allow_redirects=False).headers["Location"]
    assert alice.get(callback, allow_redirects=False).headers["Location"] == "/setup/4"

    for _ in range(2):
        setup = alice.ok("get", "/session")["setup"]
        assert (setup["connect_notice"], setup["spotify_app"]) == ("access_denied", "unchecked")
    assert alice.connect()["setup"]["connect_notice"] is None


def test_each_workspace_calls_spotify_through_its_own_app(fake):
    alice = App("alice", fake.display_name("alice"))
    bob = App("bob", fake.display_name("bob"))
    assert library_ids(alice) and library_ids(bob)

    assert alice.client_id != bob.client_id
    assert {(call["user"], call["client_id"]) for call in fake.calls()} == {
        ("alice", alice.client_id),
        ("bob", bob.client_id),
    }
