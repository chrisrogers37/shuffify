"""A Workshop baseline can identify indistinguishable copies only within one Spotify revision."""

from unittest.mock import patch

import pytest

from shuffify.models.playlist import Playlist
from shuffify.services.playlist_service import PlaylistService
from shuffify.services.track_lock_service import TrackLockService
from shuffify.spotify.exceptions import SpotifyRateLimitError, SpotifyReadTransientError
from tests.mutable_spotify import uri
from tests.routes.test_track_locks_routes import _observed_copies


@pytest.mark.parametrize(("dates", "reordered", "expected"), [
    ([None, "2026-12-11T23:42:00Z"], False, "fresh"),
    ([None, "2026-12-11T23:42:00Z"], True, None),
    (["2026-10-16T02:39:41Z", "2026-12-11T23:42:00Z"], False, None),
])
def test_bootstrap_certifies_only_ambiguous_rows_in_the_rendered_order(auth_client, dates, reordered, expected):
    duplicate = uri(1)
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
        if all(dates):
            api.get_playlist_items_raw.assert_not_called()
        observed = auth_client.get("/api/workshop/pl1/current-state")
    assert response.status_code == observed.status_code == 200
    assert response.json["tracks"] == tracks
    assert response.json.get("snapshot_id") == expected
    assert observed.json["snapshot_id"] == "fresh"
    assert [row["added_at"] for row in observed.json["current_tracks"]] == observed_dates


@pytest.mark.parametrize("failure", [SpotifyRateLimitError("Slow", retry_after=9), SpotifyReadTransientError("Busy")])
def test_optional_pin_revision_failure_keeps_loaded_workshop_available(auth_client, failure):
    duplicate = uri(1)
    tracks = [{"uri": duplicate, "added_at": None}] * 2
    api = _observed_copies(duplicate, [None, None])
    api.get_playlist_items_raw.side_effect = failure
    with (
        patch("shuffify.routes.require_auth", return_value=api),
        patch("shuffify.routes.contexts.PlaylistService", autospec=PlaylistService) as playlists,
    ):
        playlists.return_value.get_playlist.return_value = Playlist("pl1", "Two copies", "user123", tracks=tracks)
        playlists.return_value.get_user_playlists.return_value = []
        response = auth_client.get("/api/workshop/pl1")
    assert response.status_code == 200
    assert response.json["tracks"] == tracks
    assert "snapshot_id" not in response.json


def test_stale_tab_cannot_pin_an_indistinguishable_replacement(auth_client):
    duplicate = uri(1)
    api = _observed_copies(duplicate, [None, None])
    endpoint = "/api/workshop/pl1/locks"
    selection = {"track_uri": duplicate, "position": 1, "added_at": None}
    with patch("shuffify.routes.require_auth", return_value=api):
        refused = auth_client.post(f"{endpoint}/toggle", json={**selection, "expected_snapshot_id": "old"})
        assert (refused.status_code, refused.json["error_code"]) == (409, "stale_pin_baseline")
        wrong_row = auth_client.post(
            f"{endpoint}/toggle", json={**selection, "track_uri": uri(2), "expected_snapshot_id": "fresh"},
        )
        assert (wrong_row.status_code, wrong_row.json["error_code"]) == (409, "stale_pin_baseline")
        assert auth_client.get(endpoint).json["locks"] == []
        accepted = auth_client.post(f"{endpoint}/toggle", json={**selection, "expected_snapshot_id": "fresh"})
        assert accepted.status_code == 200
        assert accepted.json["lock"]["position"] == 1

    assert [call.kwargs for call in api.get_playlist_items_raw.call_args_list] == [
        {"limit": 1, "offset": 1},
        {"limit": 1, "offset": 1},
    ]


@pytest.mark.parametrize("date", [None, "2026-10-16T00:00:00Z"])
def test_snapshot_bound_lock_id_must_still_belong_to_selected_copy(auth_client, date):
    duplicate = uri(1)
    added = uri(2)
    url = "/api/workshop/pl1/locks/toggle"
    api = _observed_copies(duplicate, [date, date])
    body = {"track_uri": duplicate, "position": 0, "added_at": date, "expected_snapshot_id": "fresh"}
    with patch("shuffify.routes.require_auth", return_value=api):
        first = auth_client.post(url, json=body)
        assert first.status_code == 200
        pin = first.json["lock"]
        with auth_client.session_transaction() as session:
            workspace_id = session["workspace_id"]
        with auth_client.application.app_context():
            TrackLockService.update_positions_after_reorder(
                workspace_id, "pl1", [added, duplicate, duplicate], sources=[None, 0, 1],
                before_uris=[duplicate, duplicate], before_added_at=[date, date],
                after_added_at=[None, date, date],
            )
        api.get_playlist.return_value.update(snapshot_id="after", items={"total": 3})
        page = api.get_playlist_items_raw.return_value
        page["items"].insert(0, {"item": {"uri": added}, "added_at": None})
        page["total"] = 3

        stale = auth_client.post(url, json={**body, "position": 1, "lock_id": pin["id"]})
        assert (stale.status_code, stale.json["error_code"]) == (409, "stale_pin_baseline")
        misattributed = auth_client.post(url, json={
            **body, "position": 2, "lock_id": pin["id"], "expected_snapshot_id": "after",
        })
        assert (misattributed.status_code, misattributed.json["error_code"]) == (409, "stale_pin_baseline")
        assert auth_client.get(url.removesuffix("/toggle")).json["locks"] == [{**pin, "position": 1}]

        valid = auth_client.post(url, json={
            **body, "position": 1, "lock_id": pin["id"], "expected_snapshot_id": "after",
        })
        assert (valid.status_code, valid.json["lock"]["lock_tier"]) == (200, "super")
        api.reset_mock()
        legacy = auth_client.post(url, json={
            "track_uri": duplicate, "position": 2, "lock_id": pin["id"],
        })
        assert (legacy.status_code, legacy.json["lock"]) == (200, None)
        api.get_playlist_items_raw.assert_not_called()


@pytest.mark.parametrize(("dates", "status", "reads"), [
    ([None, None], 409, 0),
    (["2026-10-16T00:00:00Z", "2026-10-16T00:00:00Z"], 409, 1),
    (["2026-10-16T00:00:00Z", None], 409, 1),
    (["2026-10-16T00:00:00Z", "2026-10-17T00:00:00Z"], 200, 1),
])
def test_tokenless_positional_create_requires_provable_date_uniqueness(auth_client, dates, status, reads):
    duplicate = uri(1)
    endpoint = "/api/workshop/pl1/locks"
    api = _observed_copies(duplicate, dates)
    with patch("shuffify.routes.require_auth", return_value=api):
        result = auth_client.post(f"{endpoint}/toggle", json={
            "track_uri": duplicate, "position": 0, "added_at": dates[0],
        })
        assert result.status_code == status, result.json
        locks = auth_client.get(endpoint).json["locks"]
        if status == 409:
            assert result.json["error_code"] == "stale_pin_baseline"
            assert locks == []
        else:
            assert locks == [result.json["lock"]]
    assert api.get_playlist_items_raw.call_count == reads
