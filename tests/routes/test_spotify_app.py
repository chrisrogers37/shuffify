"""PUT /api/workspace/spotify-app: a workspace saves the Spotify app it connects through."""

import time
from unittest.mock import patch
from uuid import uuid4

import pytest

from config import TestConfig
from shuffify import create_app
from shuffify.models.db import User, Workspace, db
from shuffify.routes.spotify_app import CANDIDATE_KEY
from tests.paths import api_path
from tests.routes.test_core_routes import EXCHANGE, PROFILE, exchanged, spotify_callback, start_connect
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.workspaces import make_workspace, session_values

PATH = api_path("/workspace/spotify-app")
APP = "0123456789abcdef0123456789abcdef"
OTHER_APP = "fedcba9876543210fedcba9876543210"


def dashboard(app_id):
    return f"https://developer.spotify.com/dashboard/{app_id}"


def signed_in(app, *, client_id=None, **connection):
    """A client signed in to a new workspace: with ``client_id``, one whose connection holds that app."""
    with app.app_context():
        if client_id is None:
            workspace = Workspace(user=User(display_name="Alice", google_sub=f"google-{uuid4().hex}"))
            db.session.add(workspace)
            db.session.flush()
        else:
            workspace = make_workspace(f"spotify-{uuid4().hex}", "Alice", client_id=client_id, **connection)
        db.session.commit()
        values = session_values(workspace, access_token=None)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess.update(values)
    return client


def connection_of(app, client):
    with client.session_transaction() as sess:
        workspace_id = sess["workspace_id"]
    with app.app_context():
        row = db.session.get(Workspace, workspace_id).spotify_connection
        return None if row is None else {column.name: getattr(row, column.name) for column in row.__table__.columns}


def test_saving_needs_a_signed_in_person(db_app):
    response = db_app.test_client().put(PATH, json={"dashboard_url": dashboard(APP)})
    assert response.status_code == 401


@pytest.mark.parametrize("suffix", ["", "/", "/settings", "/settings/"])
def test_staging_a_dashboard_link_keeps_only_the_public_id_in_the_session(db_app, suffix):
    client = signed_in(db_app)
    with client.session_transaction() as saved:
        saved["connect_notice"] = "access_denied"
    response = client.put(PATH, json={"dashboard_url": dashboard(APP.upper()) + suffix})

    assert (response.status_code, response.json["status"]) == (200, "unchecked")
    assert APP not in response.get_data(as_text=True).lower()
    assert connection_of(db_app, client) is None
    with client.session_transaction() as saved:
        assert saved[CANDIDATE_KEY]["client_id"] == APP
        assert "connect_notice" not in saved
    setup = client.get(api_path("/session")).json["setup"]
    assert (setup["spotify_app"], setup["spotify_app_pending"]) == ("unchecked", True)
    assert setup["spotify_connected"] is False
    assert client.get(api_path("/library")).json["error_code"] == "spotify_not_connected"


@pytest.mark.parametrize("body", [
    None, {}, [APP], {"client_id": APP}, {"dashboard_url": APP}, {"dashboard_url": None},
    {"dashboard_url": 123}, {"dashboard_url": dashboard(APP), "client_secret": OTHER_APP},
    {"dashboard_url": dashboard(APP) + "?client_secret=" + OTHER_APP},
    {"dashboard_url": dashboard(APP) + "#" + OTHER_APP}, {"dashboard_url": dashboard(APP) + "/extra"},
    {"dashboard_url": dashboard(APP).replace("https:", "http:")},
    {"dashboard_url": dashboard(APP).replace(".com/", ".com.example/")},
    {"dashboard_url": dashboard(APP).replace(".com/", ".com@example.com/")},
    {"dashboard_url": dashboard(APP).replace(".com/", ".com:443/")},
    {"dashboard_url": dashboard(APP).replace("/dashboard/", "/other/")},
    {"dashboard_url": dashboard(APP[:-1])}, {"dashboard_url": dashboard(APP + "0")},
    {"dashboard_url": dashboard(APP) + "\n"},
])
def test_invalid_input_is_never_reflected_logged_staged_or_persisted(db_app, shuffify_logs, body):
    client = signed_in(db_app)
    response = client.put(PATH, json=body)

    assert (response.status_code, response.json["error_code"]) == (400, "invalid_dashboard_url")
    assert response.json["retryable"] is False
    for marker in (APP, OTHER_APP):
        assert marker not in response.get_data(as_text=True)
        assert marker not in shuffify_logs.text
    assert connection_of(db_app, client) is None
    with client.session_transaction() as saved:
        assert CANDIDATE_KEY not in saved


def test_an_expired_candidate_cannot_start_or_complete_an_exchange(db_app, monkeypatch):
    monkeypatch.setitem(db_app.config, "PUBLIC_ORIGIN", "http://127.0.0.1:5000")
    client = signed_in(db_app)
    client.put(PATH, json={"dashboard_url": dashboard(APP)})
    pending = start_connect(client)
    with client.session_transaction() as saved:
        candidate = saved[CANDIDATE_KEY]
        saved[CANDIDATE_KEY] = {**candidate, "expires_at": time.time() - 1}
    with patch(EXCHANGE) as exchange:
        client.get("/spotify/callback", query_string={"state": pending["state"], "code": "test"})
        exchange.assert_not_called()
    assert client.get("/spotify/connect").location == "/setup/3"
    setup = client.get(api_path("/session")).json["setup"]
    assert (setup["spotify_app"], setup["spotify_app_pending"]) == ("none", False)
    assert setup["connect_notice"] == "invalid_state"
    assert connection_of(db_app, client) is None


def test_two_workspaces_can_stage_one_app_and_only_the_verified_callback_claims_it(db_app, monkeypatch):
    monkeypatch.setitem(db_app.config, "PUBLIC_ORIGIN", "http://127.0.0.1:5000")
    first, second = signed_in(db_app), signed_in(db_app)
    for client in (first, second):
        assert client.put(PATH, json={"dashboard_url": dashboard(APP)}).status_code == 200
    assert connection_of(db_app, first) is None and connection_of(db_app, second) is None
    assert spotify_callback(second).location == "/"
    assert spotify_callback(first, profile={"id": "other-account"}).location == "/setup/4"

    assert connection_of(db_app, first) is None
    assert connection_of(db_app, second)["client_id"] == APP
    assert first.get(api_path("/session")).json["setup"]["connect_notice"] == "app_in_use_elsewhere"
    first.put(PATH, json={"dashboard_url": dashboard(OTHER_APP)})
    assert spotify_callback(first, profile={"id": "other-account"}).location == "/"


def test_replacement_requires_a_grant_for_the_same_account_and_keeps_the_old_app_until_success(db_app, monkeypatch):
    monkeypatch.setitem(db_app.config, "PUBLIC_ORIGIN", "http://127.0.0.1:5000")
    client = signed_in(db_app, client_id=APP)
    before = connection_of(db_app, client)
    client.put(PATH, json={"dashboard_url": dashboard(OTHER_APP)})
    setup = client.get(api_path("/session")).json["setup"]
    assert (setup["spotify_app"], setup["spotify_app_pending"], setup["spotify_connected"]) == ("ok", True, True)
    assert connection_of(db_app, client) == before
    spotify_callback(client)
    assert client.get(api_path("/session")).json["setup"]["connect_notice"] == "wrong_spotify_account"
    assert connection_of(db_app, client) == before
    state = start_connect(client)["state"]
    token, profile = exchanged({**PROFILE, "id": before["spotify_id"]})
    token.pop("refresh_token")
    with patch(EXCHANGE, return_value=(token, profile)):
        client.get("/spotify/callback", query_string={"code": "test", "state": state})
    assert connection_of(db_app, client) == before
    assert spotify_callback(client, profile=profile).location == "/"
    after = connection_of(db_app, client)
    assert (after["client_id"], after["spotify_id"]) == (OTHER_APP, before["spotify_id"])
    assert after["encrypted_refresh_token"] != before["encrypted_refresh_token"]
    assert after["credential_generation"] == before["credential_generation"] + 1
    assert client.get(api_path("/session")).json["setup"]["spotify_app_pending"] is False


@pytest.fixture
def postgres_app(postgres_repository, monkeypatch, tmp_path):
    """The app on the test PostgreSQL schema."""
    engine = postgres_repository.engine
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(TestConfig, "REDIS_URL", None)
    monkeypatch.setattr(TestConfig, "SQLALCHEMY_DATABASE_URI", engine.url.render_as_string(hide_password=False))
    monkeypatch.setattr(TestConfig, "SQLALCHEMY_ENGINE_OPTIONS", {"execution_options": engine.get_execution_options()})
    app = create_app("testing")
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def backend_app(request):
    return request.getfixturevalue("db_app" if request.param == "sqlite" else "postgres_app")


@pytest.mark.parametrize("legacy_id", [None, APP], ids=["migrated", "unverified"])
def test_a_legacy_binding_requires_a_fresh_link_and_the_original_account(db_app, monkeypatch, legacy_id):
    from shuffify.models.db import SpotifyConnection

    monkeypatch.setitem(db_app.config, "PUBLIC_ORIGIN", "http://127.0.0.1:5000")
    client = signed_in(db_app, client_id=APP)
    with db_app.app_context():
        row = SpotifyConnection.query.one()
        row.client_id = legacy_id
        row.status = "unchecked"
        row.encrypted_refresh_token = None
        db.session.commit()
        original_account = row.spotify_id
    setup = client.get(api_path("/session")).json["setup"]
    assert (setup["spotify_app"], setup["spotify_connected"], setup["spotify_app_pending"]) == ("none", False, False)
    assert client.get("/spotify/connect").location == "/setup/3"
    client.put(PATH, json={"dashboard_url": dashboard(OTHER_APP)})
    assert spotify_callback(client, profile={"id": "different"}).location == "/setup/4"
    assert client.get(api_path("/session")).json["setup"]["connect_notice"] == "wrong_spotify_account"
    assert connection_of(db_app, client)["client_id"] == legacy_id
    assert spotify_callback(client, profile={"id": original_account}).location == "/"
    assert connection_of(db_app, client)["client_id"] == OTHER_APP
