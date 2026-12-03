"""Reconnect through HTTP while an isolated maintenance worker retries old cache erasure."""

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from redis.exceptions import ConnectionError
from sqlalchemy import select
from sqlalchemy.orm import Session

from shuffify.models.db import PlaylistSnapshot, Schedule, SpotifyGrantErasure, db
from shuffify.services import account_closure
from shuffify.spotify.cache import SpotifyCache
from tests.routes.test_core_routes import start_connect
from tests.routes.test_spotify_app import APP, OTHER_APP, dashboard, signed_in
from tests.routes.test_spotify_app import postgres_app as postgres_app
from tests.services.operations.test_repository import postgres_repository as postgres_repository
from tests.spotify.test_private_playlist_cache import MemoryRedis


@pytest.mark.integration
def test_fresh_consent_survives_retries_for_two_withdrawn_grants(postgres_app, monkeypatch):
    monkeypatch.setitem(postgres_app.config, "PUBLIC_ORIGIN", "http://127.0.0.1:5000")
    now = datetime.now(timezone.utc) + timedelta(hours=1)
    monkeypatch.setattr(account_closure, "utcnow", lambda: now)
    redis = MemoryRedis()
    cache = SpotifyCache(redis)
    monkeypatch.setattr("shuffify.get_spotify_cache", lambda: cache)
    cache_unavailable = False
    scan = redis.scan

    def scan_cache(*args, **kwargs):
        if cache_unavailable:
            raise ConnectionError("synthetic Redis failure during erasure")
        return scan(*args, **kwargs)

    monkeypatch.setattr(redis, "scan", scan_cache)
    calls = []

    def send(adapter, request, **kwargs):
        url = urlsplit(request.url)
        assert url.hostname in {"accounts.spotify.com", "api.spotify.com"}
        if url.path == "/api/token":
            form = parse_qs(request.body)
            grant = (form.get("code") or form["refresh_token"])[0]
            assert form["client_id"] == [OTHER_APP if grant == "neighbor" else APP]
            body = {"access_token": grant, "refresh_token": grant, "token_type": "Bearer", "expires_in": 3600}
        else:
            grant = request.headers["Authorization"].removeprefix("Bearer ")
            owner = "neighbor" if grant == "neighbor" else "same-spotify-account"
            if url.path == "/v1/me":
                body = {"id": owner, "display_name": grant}
            else:
                assert url.path == "/v1/me/playlists"
                body = {"items": [{"id": "same-playlist", "name": grant, "owner": {"id": owner}}], "next": None}
        calls.append((grant, url.path))
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(body).encode()
        response.url = request.url
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)

    def consent(browser, app, code):
        staged = browser.put("/api/workspace/spotify-app", json={"dashboard_url": dashboard(app)})
        assert staged.status_code == 200
        attempt = start_connect(browser)
        result = browser.get("/spotify/callback", query_string={"state": attempt["state"], "code": code})
        assert result.location == "/"
        assert browser.get("/api/account/status").json["connected"]

    def playlist_title(browser):
        result = browser.get("/api/user-playlists")
        assert result.status_code == 200, result.json
        return result.json["playlists"][0]["name"]

    def maintain():
        with postgres_app.app_context(), Session(db.engine) as storage:
            return account_closure.maintain_page(storage)

    def remember_order(playlist_name):
        with postgres_app.app_context(), Session(db.engine) as storage, storage.begin():
            storage.add(PlaylistSnapshot(
                workspace_id=owner, playlist_id="same-playlist", playlist_name=playlist_name, track_uris_json="[]",
            ))

    owner_browser, neighbor = signed_in(postgres_app), signed_in(postgres_app)
    consent(owner_browser, APP, "old")
    consent(neighbor, OTHER_APP, "neighbor")
    with owner_browser.session_transaction() as saved:
        owner = saved["workspace_id"]
    with neighbor.session_transaction() as saved:
        neighbor_id = saved["workspace_id"]
    with postgres_app.app_context(), Session(db.engine) as storage, storage.begin():
        storage.add_all([
            Schedule(workspace_id=owner, job_type="shuffle", target_playlist_id="same-playlist", is_enabled=True),
            PlaylistSnapshot(
                workspace_id=neighbor_id, playlist_id="same-playlist", playlist_name="neighbor", track_uris_json="[]",
            ),
        ])
    remember_order("old")
    assert playlist_title(owner_browser) == "old"
    other_browser = postgres_app.test_client()
    with owner_browser.session_transaction() as owner_session, other_browser.session_transaction() as saved:
        saved.update(owner_session)
        saved["playlist_states"] = {"same-playlist": {"states": [["old"]], "current_index": 0}}
        saved["external_playlist_history"] = [{"id": "old-external-playlist", "name": "old"}]
    old_cache = set(redis.data)
    assert old_cache
    assert playlist_title(neighbor) == "neighbor"
    neighbor_cache = set(redis.data) - old_cache
    assert neighbor_cache

    def disconnect():
        response = owner_browser.post("/api/account/disconnect")
        assert response.json["state"] == "withdrawn"
        return response.json["generation"]

    stale_attempt = start_connect(owner_browser)
    first = disconnect()
    calls_before = calls.copy()
    owner_browser.get("/spotify/callback", query_string={"state": stale_attempt["state"], "code": "old"})
    assert owner_browser.get("/api/user-playlists").status_code != 200
    assert calls == calls_before
    cache_unavailable = True
    assert maintain()["grants_pending"] == 1
    assert old_cache <= redis.data.keys()
    with postgres_app.app_context(), Session(db.engine) as storage:
        first_observed = storage.get(SpotifyGrantErasure, (owner, first)).observed_at
    assert owner_browser.get("/api/account/status").json["reconnect_ready"]
    consent(owner_browser, APP, "fresh")
    assert playlist_title(owner_browser) == "fresh"
    assert ("fresh", "/v1/me/playlists") in calls
    assert other_browser.get("/api/account/status").json["connected"]
    with other_browser.session_transaction() as saved:
        assert not {"playlist_states", "external_playlist_history", "spotify_token"} & saved.keys()
    fresh_cache = set(redis.data) - old_cache - neighbor_cache
    assert fresh_cache
    remember_order("fresh")

    second = disconnect()
    assert maintain()["grants_pending"] >= 1
    assert owner_browser.get("/api/account/status").json["reconnect_ready"]
    consent(owner_browser, APP, "latest")
    assert playlist_title(owner_browser) == "latest"
    latest_cache = set(redis.data) - old_cache - neighbor_cache - fresh_cache
    assert latest_cache
    remember_order("latest")

    cache_unavailable = False
    calls_before = calls.copy()
    assert maintain()["grants_erased"] == 1
    assert maintain()["grants_erased"] == 1
    assert set(redis.data) == neighbor_cache | latest_cache
    assert playlist_title(owner_browser) == "latest"
    assert playlist_title(neighbor) == "neighbor"
    assert calls == calls_before
    with postgres_app.app_context(), Session(db.engine) as storage:
        assert set(storage.scalars(select(PlaylistSnapshot.playlist_name))) == {"latest", "neighbor"}
        schedule = storage.scalar(select(Schedule).where(Schedule.workspace_id == owner))
        assert not schedule.is_enabled and schedule.target_playlist_id == ""
        records = list(storage.scalars(select(SpotifyGrantErasure).where(
            SpotifyGrantErasure.workspace_id == owner,
        ).order_by(SpotifyGrantErasure.generation)))
        assert [record.generation for record in records] == [first, second]
        assert records[0].observed_at == first_observed
        assert all(record.erased_at for record in records)
