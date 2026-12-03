"""Synthetic acceptance across invitation, Google sign-in and Spotify BYO routes."""

from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from shuffify.models.db import ActivityLog, SpotifyConnection, User, Workspace
from shuffify.spotify.auth import code_challenge
from tests.google_sign_in import unsigned_id_token
from tests.paths import api_path
from tests.routes.test_core_routes import EXCHANGE, PROFILE, exchanged, spotify_callback
from tests.routes.test_spotify_app import APP, OTHER_APP, PATH, dashboard


def sign_in(client, subject):
    login = client.get("/login?legal_consent=1")
    assert login.status_code == 302
    state = parse_qs(urlsplit(login.location).query)["state"][0]
    token = unsigned_id_token(state, sub=subject, email=f"{subject}@example.com")
    with patch("shuffify.services.google_oidc.exchange_code", return_value=token):
        response = client.get("/auth/google/callback", query_string={"code": "google-code", "state": state})
    assert response.status_code == 302
    session = client.get(api_path("/session"))
    assert session.status_code == 200
    return session.json


def start_connect(client, app_id):
    response = client.get("/spotify/connect")
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.location).query)
    assert query["client_id"] == [app_id]
    assert query["code_challenge_method"] == ["S256"]
    return query


def connect(client, app_id, spotify_id):
    query = start_connect(client, app_id)
    profile = {**PROFILE, "id": spotify_id, "uri": f"spotify:user:{spotify_id}"}
    with patch(EXCHANGE, autospec=True, return_value=exchanged(profile)) as exchange:
        response = client.get(
            "/spotify/callback", query_string={"code": "spotify-code", "state": query["state"][0]}
        )
    assert response.status_code == 302
    exchange.assert_called_once()
    credentials, code = exchange.call_args.args
    assert credentials.client_id == app_id
    assert code == "spotify-code"
    assert query["code_challenge"] == [code_challenge(exchange.call_args.kwargs["code_verifier"])]
    assert query["redirect_uri"] == [exchange.call_args.kwargs["redirect_uri"]]
    assert client.get(api_path("/session")).json["setup"]["spotify_connected"] is True


def test_invitation_enrolls_independent_byo_owner_and_denies_outsider(db_app):
    db_app.config.update(
        CONFIG_NAME="production",
        PUBLIC_ORIGIN="http://127.0.0.1:5000",
        GOOGLE_SIGNUP_SUBJECTS=frozenset({"original-owner"}),
    )
    original_owner = db_app.test_client()
    invited_owner = db_app.test_client()
    outsider = db_app.test_client()

    assert sign_in(original_owner, "original-owner")["signed_in"] is True
    assert original_owner.put(PATH, json={"dashboard_url": dashboard(APP)}).status_code == 200
    connect(original_owner, APP, "spotify-original")

    db_app.config["GOOGLE_SIGNUP_SUBJECTS"] = frozenset({"invited-owner"})
    assert sign_in(invited_owner, "invited-owner")["signed_in"] is True
    assert invited_owner.put(PATH, json={"dashboard_url": dashboard(APP)}).status_code == 200
    assert spotify_callback(invited_owner).location == "/setup/4"
    assert invited_owner.get(api_path("/session")).json["setup"]["connect_notice"] == "app_in_use_elsewhere"
    assert invited_owner.put(PATH, json={"dashboard_url": dashboard(OTHER_APP)}).status_code == 200

    # Declining provider consent leaves the workspace unverified and retryable.
    query = start_connect(invited_owner, OTHER_APP)
    with patch(EXCHANGE, autospec=True) as exchange:
        refused = invited_owner.get(
            "/spotify/callback", query_string={"error": "access_denied", "state": query["state"][0]}
        )
    assert refused.status_code == 302
    exchange.assert_not_called()
    setup = invited_owner.get(api_path("/session")).json["setup"]
    assert setup["connect_notice"] == "access_denied"
    assert setup["spotify_connected"] is False
    assert SpotifyConnection.query.count() == 1
    connect(invited_owner, OTHER_APP, "spotify-invited")

    before = (User.query.count(), Workspace.query.count(), ActivityLog.query.count())
    rejected = sign_in(outsider, "uninvited-owner")
    assert rejected["signed_in"] is False
    assert rejected["notice"]["code"] == "invitation_required"
    assert outsider.put(PATH, json={"dashboard_url": dashboard(OTHER_APP)}).status_code == 401
    assert (User.query.count(), Workspace.query.count(), ActivityLog.query.count()) == before

    owners_and_connections = {
        (workspace.user.google_sub, workspace.spotify_connection.client_id, workspace.spotify_connection.spotify_id)
        for workspace in Workspace.query.all()
    }
    assert owners_and_connections == {
        ("original-owner", APP, "spotify-original"),
        ("invited-owner", OTHER_APP, "spotify-invited"),
    }
