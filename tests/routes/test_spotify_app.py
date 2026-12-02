"""PUT /api/workspace/spotify-app: a workspace saves the Spotify app it connects through."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from config import TestConfig
from shuffify import create_app
from shuffify.enums import ConnectionStatus
from shuffify.models.db import SpotifyConnection, User, Workspace, db
from shuffify.services import user_service
from tests.paths import api_path
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.workspaces import make_workspace, session_values

PATH = api_path("/workspace/spotify-app")
APP = "0123456789abcdef0123456789abcdef"
OTHER_APP = "fedcba9876543210fedcba9876543210"
LONG_AGO = datetime(2020, 1, 1, tzinfo=timezone.utc)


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
    response = db_app.test_client().put(PATH, json={"client_id": APP})
    assert response.status_code == 401


@pytest.mark.parametrize("client_id", [APP, OTHER_APP], ids=["the-same-app", "another-app"])
def test_a_save_removes_the_last_connects_notice(db_app, client_id):
    client = signed_in(db_app, client_id=APP)
    with client.session_transaction() as sess:
        sess["connect_notice"] = "spotify_app_rejected"

    assert client.put(PATH, json={"client_id": client_id}).status_code == 200

    with client.session_transaction() as sess:
        assert "connect_notice" not in sess


def test_a_first_save_creates_the_workspaces_unchecked_connection(db_app):
    client = signed_in(db_app)

    response = client.put(PATH, json={"client_id": APP.upper()})

    assert response.status_code == 200
    body = response.get_json()
    assert (body["client_id"], body["status"]) == (APP, "unchecked")
    saved = connection_of(db_app, client)
    assert (saved["client_id"], saved["status"], saved["credential_generation"]) == (APP, "unchecked", 0)
    assert saved["encrypted_refresh_token"] is None


@pytest.mark.parametrize("status, reason", [("ok", None), ("broken", "app_rejected")])
def test_saving_the_app_already_saved_changes_nothing(db_app, status, reason):
    client = signed_in(db_app, client_id=APP)
    with db_app.app_context():
        db.session.query(SpotifyConnection).filter_by(client_id=APP).update(
            {"status": status, "broken_reason": reason, "status_changed_at": LONG_AGO}
        )
        db.session.commit()
    before = connection_of(db_app, client)

    response = client.put(PATH, json={"client_id": APP.upper()})

    assert response.status_code == 200
    assert (response.get_json()["client_id"], response.get_json()["status"]) == (APP, status)
    assert connection_of(db_app, client) == before


@pytest.mark.parametrize("status, reason", [("ok", None), ("broken", "app_rejected")])
def test_replacing_the_app_drops_what_the_old_one_issued_and_keeps_the_account(db_app, status, reason):
    client = signed_in(db_app, client_id=OTHER_APP)
    with db_app.app_context():
        db.session.query(SpotifyConnection).filter_by(client_id=OTHER_APP).update(
            {"status": status, "broken_reason": reason, "status_changed_at": LONG_AGO}
        )
        db.session.commit()
    before = connection_of(db_app, client)

    response = client.put(PATH, json={"client_id": APP})

    assert (response.status_code, response.get_json()["status"]) == (200, "unchecked")
    after = connection_of(db_app, client)
    assert (after["id"], after["client_id"], after["spotify_id"]) == (before["id"], APP, before["spotify_id"])
    assert (after["status"], after["broken_reason"], after["encrypted_refresh_token"]) == ("unchecked", None, None)
    assert after["credential_generation"] == before["credential_generation"] + 1
    assert after["status_changed_at"] > LONG_AGO
    assert OTHER_APP not in repr(after)


def test_an_app_another_workspace_has_saved_is_refused(db_app):
    signed_in(db_app, client_id=APP)
    client = signed_in(db_app, client_id=OTHER_APP)
    before = connection_of(db_app, client)

    response = client.put(PATH, json={"client_id": APP})

    assert response.status_code == 409
    body = response.get_json()
    assert (body["error_code"], body["retryable"]) == ("app_in_use_elsewhere", False)
    assert connection_of(db_app, client) == before


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"client_id": None},
        {"client_id": 12345678901234567890123456789012},
        {"client_id": APP[:-1]},
        {"client_id": APP + "0"},
        {"client_id": f" {APP}"},
        {"client_id": f"{APP}\n"},
        {"client_id": "g" * 32},
        {"client_id": f"https://open.spotify.com/app/{APP}"},
        {"client_id": APP, "client_secret": OTHER_APP},
        [APP],
    ],
)
def test_a_body_that_is_not_one_client_id_gets_the_same_fixed_answer(db_app, shuffify_logs, body):
    client = signed_in(db_app)

    response = client.put(PATH, json=body)

    assert response.status_code == 400
    answer = response.get_json()
    assert (answer["error_code"], answer["retryable"]) == ("invalid_client_id", False)
    assert answer["message"] == (
        "A Spotify client ID is 32 characters, digits and the letters a to f. "
        "Copy it from your app's page in the Spotify Developer Dashboard."
    )
    for value in (APP, OTHER_APP, "g" * 32, "12345678901234567890123456789012"):
        assert value not in response.get_data(as_text=True)
        assert value not in shuffify_logs.text
    assert connection_of(db_app, client) is None


def test_the_log_lines_of_a_save_name_the_workspace_and_connection_only(db_app, shuffify_logs):
    signed_in(db_app, client_id=OTHER_APP)
    client = signed_in(db_app)
    client.put(PATH, json={"client_id": APP})
    client.put(PATH, json={"client_id": OTHER_APP})

    assert "Saved the Spotify app of connection" in shuffify_logs.text
    assert "another workspace has it" in shuffify_logs.text
    assert APP not in shuffify_logs.text
    assert OTHER_APP not in shuffify_logs.text


def test_a_save_that_cannot_lock_the_connection_asks_to_try_again(db_app, monkeypatch, shuffify_logs):
    client = signed_in(db_app, client_id=OTHER_APP)
    before = connection_of(db_app, client)

    def lock_timeout(storage):
        raise OperationalError("SET lock_timeout", {}, Exception("lock timeout"))

    monkeypatch.setattr(user_service, "bound_lock_wait", lock_timeout)
    response = client.put(PATH, json={"client_id": APP})

    assert response.status_code == 503
    assert response.get_json()["retryable"] is True
    assert response.headers["Retry-After"] == "10"
    assert connection_of(db_app, client) == before
    assert "OperationalError" in shuffify_logs.text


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


def check_once_too_late(monkeypatch, *, recheck=True):
    """The first check that no other workspace has the app finds nothing, as when the other save commits
    between the check and the write; the check after the refused write is the real one unless ``recheck``
    is False. The checks made."""
    real, checks = user_service._refuse_app_held_elsewhere, []

    def check(workspace, client_id):
        checks.append(client_id)
        if recheck and len(checks) > 1:
            real(workspace, client_id)

    monkeypatch.setattr(user_service, "_refuse_app_held_elsewhere", check)
    return checks


@pytest.mark.parametrize("saved", [None, OTHER_APP])
def test_a_save_that_loses_the_race_for_an_app_gets_the_same_refusal(backend_app, monkeypatch, saved):
    signed_in(backend_app, client_id=APP)
    client = signed_in(backend_app, client_id=saved)
    before = connection_of(backend_app, client)
    checks = check_once_too_late(monkeypatch)

    response = client.put(PATH, json={"client_id": APP})

    assert response.status_code == 409
    assert response.get_json()["error_code"] == "app_in_use_elsewhere"
    assert checks == [APP, APP]
    assert connection_of(backend_app, client) == before


def test_a_refused_write_no_other_workspace_explains_asks_to_try_again(backend_app, monkeypatch, shuffify_logs):
    signed_in(backend_app, client_id=APP)
    client = signed_in(backend_app)
    check_once_too_late(monkeypatch, recheck=False)

    response = client.put(PATH, json={"client_id": APP})

    assert (response.status_code, response.get_json()["retryable"]) == (503, True)
    assert connection_of(backend_app, client) is None
    assert "IntegrityError" in shuffify_logs.text
    assert APP not in shuffify_logs.text


def test_a_saved_app_leaves_the_connection_unable_to_act_until_it_connects(db_app):
    client = signed_in(db_app)
    client.put(PATH, json={"client_id": APP})

    setup = client.get(api_path("/session")).get_json()["setup"]
    assert (setup["spotify_app"], setup["spotify_connected"]) == (ConnectionStatus.UNCHECKED, False)
    refused = client.get(api_path("/library"))
    assert refused.status_code == 401
    assert (refused.get_json()["error_code"], refused.get_json()["retryable"]) == ("spotify_not_connected", False)
