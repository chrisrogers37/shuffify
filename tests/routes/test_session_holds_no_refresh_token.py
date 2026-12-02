"""The session never holds a Spotify refresh token: the Spotify connection is its only home.

The session keeps the access token and its expiry, a cache, bound to the
connection it was issued for. A request without a usable one gets one from
the stored refresh token, and a workspace without a stored token is not
connected.
"""

import json

import pytest
import requests
from flask import session
from sqlalchemy.exc import OperationalError

from shuffify.models.db import User, db
from shuffify.routes import get_db_workspace, require_auth
from shuffify.services import credential_refresher
from shuffify.services.token_service import TokenService
from tests.paths import api_path
from tests.workspaces import make_workspace, session_values, workspace_of

REFRESH_KEYS = {"refresh_token", "encrypted_refresh_token"}
BINDING_KEYS = {"connection_id", "credential_generation", "spotify_id"}
EXPIRED = {"access_token": "expired-5d41", "token_type": "Bearer", "expires_at": 0}


@pytest.fixture
def spotify_app(db_app):
    """The app, with no refresh token kept in this process before or after the test."""
    credential_refresher._kept.clear()
    yield db_app
    credential_refresher._kept.clear()


def reply(status, body):
    response = requests.Response()
    response.status_code, response._content = status, json.dumps(body).encode()
    return response


class Spotify:
    """Spotify's token endpoint and Web API, answered here: every grant issues a new refresh token."""

    def __init__(self, monkeypatch):
        self.grants, self.presented = [], []
        # A token request inside a request's Spotify deadline goes through a Session, as every API call does.
        monkeypatch.setattr("shuffify.spotify.auth.requests.post", self.token)
        monkeypatch.setattr("requests.sessions.Session.request", self.request)

    def request(self, method, url, **kwargs):
        # Patched onto requests.Session as a bound method, so the session is not passed.
        return self.token(url, **kwargs) if url.endswith("/api/token") else self.web_api()

    def token(self, url, data=None, **kwargs):
        self.grants.append(data["grant_type"])
        if data["grant_type"] == "refresh_token":
            self.presented.append(data["refresh_token"])
        number = len(self.grants)
        return reply(200, {"access_token": f"access-{number}", "token_type": "Bearer", "expires_in": 3600,
                           "refresh_token": f"refresh-{number}"})

    def web_api(self):
        return reply(200, {"id": "alice", "display_name": "Alice"})


def add_workspace(spotify_id="alice", refresh_token="refresh-0"):
    workspace = make_workspace(
        spotify_id, encrypted_refresh_token=TokenService.encrypt_token(refresh_token) if refresh_token else None,
    )
    db.session.commit()
    return workspace


def stored(spotify_id="alice"):
    db.session.expire_all()
    return TokenService.decrypt_token(workspace_of(spotify_id).spotify_connection.encrypted_refresh_token)


def session_of(client):
    with client.session_transaction() as sess:
        return dict(sess)


def signed_in(app, workspace):
    """A client signed in as the workspace's person, holding no access token."""
    identity = session_values(workspace, access_token=None)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess.update(identity)
    return client


def test_a_connect_stores_the_refresh_token_in_the_connection_row_only(spotify_app, monkeypatch):
    spotify = Spotify(monkeypatch)
    monkeypatch.setitem(spotify_app.config, "PUBLIC_ORIGIN", "http://127.0.0.1:5000")
    # Signed in with Google, and the workspace's app saved; no Spotify account yet.
    workspace = make_workspace(None, "Alice", encrypted_refresh_token=None)
    db.session.commit()
    client_id = workspace.spotify_connection.client_id
    client = signed_in(spotify_app, workspace)
    client.put("/api/workspace/spotify-app", json={"dashboard_url": f"https://developer.spotify.com/dashboard/{client_id}"})
    client.get("/spotify/connect")
    with client.session_transaction() as sess:
        state = sess["spotify_connect"]["state"]
    response = client.get("/spotify/callback", query_string={"code": "code-5d41", "state": state})

    assert response.status_code == 302 and spotify.grants == ["authorization_code"]
    token = session_of(client)["spotify_token"]
    assert set(token) == {"access_token", "token_type", "expires_at"} | BINDING_KEYS
    assert token["access_token"] == "access-1"
    assert stored() == "refresh-1"


def test_a_refresh_writes_the_access_token_to_the_session_and_the_rotated_token_to_the_row(
    spotify_app, monkeypatch,
):
    spotify = Spotify(monkeypatch)
    with spotify_app.test_request_context():
        workspace = add_workspace()
        session.update(session_values(workspace, access_token=None), spotify_token=EXPIRED)
        assert require_auth() is not None
        token = dict(session["spotify_token"])

    assert spotify.presented == ["refresh-0"]
    assert set(token) == {"access_token", "token_type", "expires_at"} | BINDING_KEYS
    assert token["access_token"] == "access-1"
    assert stored() == "refresh-1"


@pytest.mark.parametrize("key", sorted(REFRESH_KEYS))
def test_a_live_session_that_still_carries_a_refresh_token_has_it_dropped_on_its_next_request(auth_client, key):
    with auth_client.session_transaction() as sess:
        token = {name: value for name, value in sess["spotify_token"].items() if name not in REFRESH_KEYS}
        carried = "refresh-5d41" if key == "refresh_token" else TokenService.encrypt_token("refresh-5d41")
        sess["spotify_token"] = {**token, key: carried}

    response = auth_client.get(api_path("/session"))

    assert response.status_code == 200 and response.get_json()["signed_in"] is True
    assert session_of(auth_client)["spotify_token"] == token


class TestWhoSignedIn:
    """The session's person must be the one who signed in, and its workspace theirs."""

    def test_the_session_names_its_person_and_their_workspace(self, spotify_app):
        workspace = add_workspace()
        with spotify_app.test_request_context():
            session.update(session_values(workspace, access_token=None))
            assert get_db_workspace().id == workspace.id

    def test_a_person_who_holds_another_google_subject_signs_the_session_out(self, spotify_app):
        workspace = add_workspace()
        identity = session_values(workspace, access_token=None)
        # As after the database was rebuilt while the session lived: the id now
        # names someone else.
        db.session.get(User, identity["user_id"]).google_sub = "google-someone-else"
        db.session.commit()
        with spotify_app.test_request_context():
            session.update(identity)
            assert get_db_workspace() is None
            assert not {"user_id", "google_sub", "workspace_id"} & session.keys()

    def test_a_workspace_that_is_not_the_persons_signs_the_session_out(self, spotify_app):
        mine, theirs = add_workspace(), add_workspace("bob", "refresh-bob")
        identity = {**session_values(mine, access_token=None), "workspace_id": theirs.id}
        with spotify_app.test_request_context():
            session.update(identity)
            assert get_db_workspace() is None
            assert not {"user_id", "google_sub", "workspace_id"} & session.keys()

    def test_a_session_whose_workspace_is_gone_is_signed_out(self, spotify_app, monkeypatch):
        spotify = Spotify(monkeypatch)
        workspace = add_workspace()
        identity = session_values(workspace, access_token=None)
        db.session.delete(workspace)
        db.session.commit()
        with spotify_app.test_request_context():
            session.update(identity, spotify_token=EXPIRED)
            assert require_auth() is None
        assert spotify.grants == []


class TestNoAccessToken:
    """A signed-in session with no access token, as one signed in again elsewhere."""

    def test_with_a_stored_token_it_loads_data_without_reconnecting(self, spotify_app, monkeypatch):
        spotify = Spotify(monkeypatch)
        client = signed_in(spotify_app, add_workspace())

        response = client.get(api_path("/activity"))

        assert response.status_code == 200, response.get_json()
        assert spotify.presented == ["refresh-0"]
        assert session_of(client)["spotify_token"]["access_token"] == "access-1"

    def test_without_a_stored_token_it_is_not_connected(self, spotify_app, monkeypatch):
        spotify = Spotify(monkeypatch)
        client = signed_in(spotify_app, add_workspace(refresh_token=None))

        response = client.get(api_path("/activity"))

        assert response.status_code == 401
        assert response.get_json()["error_code"] == "spotify_not_connected"
        assert spotify.grants == []
        assert "spotify_token" not in session_of(client)

    def test_a_database_refusal_finding_its_row_answers_503_and_keeps_the_session(self, spotify_app, monkeypatch):
        spotify = Spotify(monkeypatch)
        client = signed_in(spotify_app, add_workspace())

        def unavailable(workspace_id):
            raise OperationalError("SELECT workspaces", {}, Exception("connection lost"))

        monkeypatch.setattr("shuffify.routes._load_workspace", unavailable)
        before = session_of(client)

        response = client.get(api_path("/activity"))

        assert response.status_code == 503, response.get_json()
        assert response.headers["Retry-After"] == str(credential_refresher.LOCK_TIMEOUT_SECONDS)
        assert session_of(client) == before
        assert spotify.grants == []


@pytest.mark.parametrize("token", [EXPIRED, None], ids=["expired-access-token", "no-access-token"])
def test_a_session_whose_stored_token_cannot_be_decrypted_is_signed_out(
    spotify_app, monkeypatch, shuffify_logs, token,
):
    spotify = Spotify(monkeypatch)
    workspace = make_workspace("alice", encrypted_refresh_token="not-a-fernet-token")
    db.session.commit()
    with spotify_app.test_request_context():
        session.update(session_values(workspace, access_token=None))
        if token is not None:
            session["spotify_token"] = token
        assert require_auth() is None
    assert spotify.grants == []
    assert "cannot be decrypted" in shuffify_logs.text
    assert "not-a-fernet-token" not in shuffify_logs.text


def test_a_database_refusal_answers_503_with_retry_after_and_keeps_the_session(spotify_app, monkeypatch):
    spotify = Spotify(monkeypatch)
    workspace = add_workspace()

    def unavailable(storage, connection_id):
        raise OperationalError("SELECT ... FOR NO KEY UPDATE", {}, Exception("lock timeout"))

    monkeypatch.setattr(credential_refresher, "_locked_stored_token", unavailable)
    client = signed_in(spotify_app, workspace)
    with client.session_transaction() as sess:
        sess["spotify_token"] = EXPIRED
    before = session_of(client)

    response = client.get(api_path("/activity"))

    assert response.status_code == 503, response.get_json()
    assert response.headers["Retry-After"] == str(credential_refresher.LOCK_TIMEOUT_SECONDS)
    assert session_of(client) == before
    assert spotify.grants == []
