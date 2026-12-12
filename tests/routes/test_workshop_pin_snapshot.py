"""A Workshop baseline can identify indistinguishable copies only within one Spotify revision."""

from unittest.mock import patch

import pytest

from shuffify.models.playlist import Playlist
from shuffify.services.playlist_service import PlaylistService
from tests.mutable_spotify import uri
from tests.routes.test_track_locks_routes import _observed_copies


@pytest.mark.parametrize("reordered", [False, True])
def test_bootstrap_certifies_only_the_rendered_order(auth_client, reordered):
    duplicate = uri(1)
    dates = ["2026-10-16T02:39:41Z", "2026-12-11T23:42:00Z"]
    tracks = [{"uri": duplicate, "added_at": date} for date in dates]
    observed_dates = dates[::-1] if reordered else dates
    api = _observed_copies(duplicate, observed_dates)
    with (
        patch("shuffify.routes.require_auth", return_value=api),
        patch("shuffify.routes.contexts.PlaylistService", autospec=PlaylistService) as playlists,
    ):
        playlists.return_value.get_playlist.return_value = Playlist(
            "pl1", "Two copies", "user123", tracks=tracks,
        )
        playlists.return_value.get_user_playlists.return_value = []
        response = auth_client.get("/api/workshop/pl1")
        observed = auth_client.get("/api/workshop/pl1/current-state")
    assert response.status_code == observed.status_code == 200
    assert response.json["tracks"] == tracks
    assert response.json.get("snapshot_id") == (None if reordered else "fresh")
    assert observed.json["snapshot_id"] == "fresh"
    assert [row["added_at"] for row in observed.json["current_tracks"]] == observed_dates


def test_stale_tab_cannot_pin_an_indistinguishable_replacement(auth_client):
    duplicate = uri(1)
    api = _observed_copies(duplicate, [None, None])
    endpoint = "/api/workshop/pl1/locks"
    selection = {"track_uri": duplicate, "position": 1, "added_at": None}
    with patch("shuffify.routes.require_auth", return_value=api):
        refused = auth_client.post(f"{endpoint}/toggle", json={**selection, "expected_snapshot_id": "old"})
        assert refused.status_code == 409
        assert auth_client.get(endpoint).json["locks"] == []
        accepted = auth_client.post(f"{endpoint}/toggle", json={**selection, "expected_snapshot_id": "fresh"})
        assert accepted.status_code == 200
        assert accepted.json["lock"]["position"] == 1
