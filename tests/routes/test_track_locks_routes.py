"""
Tests for track lock routes.

Covers authentication, validation, and happy paths for
GET /workshop/<id>/locks, POST .../toggle, POST .../unlock-all.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from shuffify.spotify.api import SpotifyAPI
from tests.mutable_spotify import uri
from tests.paths import api_path

# =============================================================
# Authentication Tests
# =============================================================


class TestAuthRequired:
    """All lock endpoints require authentication."""

    @patch("shuffify.routes.require_auth")
    def test_get_locks_unauth(self, mock_auth, db_app):
        mock_auth.return_value = None
        with db_app.test_client() as c:
            resp = c.get(api_path("/workshop/pl1/locks"))
            assert resp.status_code == 401

    @patch("shuffify.routes.require_auth")
    def test_toggle_lock_unauth(
        self, mock_auth, db_app
    ):
        mock_auth.return_value = None
        with db_app.test_client() as c:
            resp = c.post(
                api_path("/workshop/pl1/locks/toggle"),
                json={
                    "track_uri": "spotify:track:t1",
                    "position": 0,
                },
            )
            assert resp.status_code == 401

    @patch("shuffify.routes.require_auth")
    def test_unlock_all_unauth(
        self, mock_auth, db_app
    ):
        mock_auth.return_value = None
        with db_app.test_client() as c:
            resp = c.post(
                api_path("/workshop/pl1/locks/unlock-all"),
                json={},
            )
            assert resp.status_code == 401


# =============================================================
# Get Locks Tests
# =============================================================


class TestGetLocks:
    """Tests for GET /workshop/<id>/locks."""

    @patch("shuffify.routes.require_auth")
    def test_get_locks_empty(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()
        resp = auth_client.get(api_path("/workshop/pl1/locks"))
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True
        assert data["locks"] == []

    @patch("shuffify.routes.require_auth")
    def test_get_locks_with_data(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()

        # Create a lock
        auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t1",
                "position": 0,
            },
        )

        resp = auth_client.get(api_path("/workshop/pl1/locks"))
        data = resp.get_json()
        assert data["success"] is True
        assert len(data["locks"]) == 1
        assert data["locks"][0]["track_uri"] == (
            "spotify:track:t1"
        )
        assert data["locks"][0]["lock_tier"] == "standard"


# =============================================================
# Toggle Lock Tests
# =============================================================


class TestToggleLock:
    """Tests for POST /workshop/<id>/locks/toggle."""

    @patch("shuffify.routes.require_auth")
    def test_toggle_creates_standard(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()
        resp = auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t1",
                "position": 0,
            },
        )
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["success"] is True
        assert data["lock"]["lock_tier"] == "standard"

    @patch("shuffify.routes.require_auth")
    def test_toggle_with_stale_lock_id_is_a_409(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()
        resp = auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t1",
                "position": 0,
                "lock_id": 987654,
            },
        )
        assert resp.status_code == 409
        assert resp.get_json()["success"] is False
        listing = auth_client.get(api_path("/workshop/pl1/locks"))
        assert listing.get_json()["locks"] == []

    @patch("shuffify.routes.require_auth")
    def test_toggle_upgrades_to_super(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()

        # First toggle -> standard
        auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t1",
                "position": 0,
            },
        )

        # Second toggle -> super
        resp = auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t1",
                "position": 0,
            },
        )
        data = resp.get_json()
        assert data["lock"]["lock_tier"] == "super"

    @patch("shuffify.routes.require_auth")
    def test_toggle_unlocks(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()

        # Toggle 3 times: standard -> super -> unlocked
        for _ in range(3):
            resp = auth_client.post(
                api_path("/workshop/pl1/locks/toggle"),
                json={
                    "track_uri": "spotify:track:t1",
                    "position": 0,
                },
            )
        data = resp.get_json()
        assert data["success"] is True
        assert data["lock"] is None

    @patch("shuffify.routes.require_auth")
    def test_toggle_invalid_uri(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()
        resp = auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "invalid_uri",
                "position": 0,
            },
        )
        assert resp.status_code == 400

    @patch("shuffify.routes.require_auth")
    def test_toggle_missing_body(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()
        resp = auth_client.post(
            api_path("/workshop/pl1/locks/toggle")
        )
        assert resp.status_code == 400


# =============================================================
# Unlock All Tests
# =============================================================


class TestUnlockAll:
    """Tests for POST /workshop/<id>/locks/unlock-all."""

    @patch("shuffify.routes.require_auth")
    def test_unlock_all_success(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()

        # Create locks and verify they succeed
        r1 = auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t1",
                "position": 0,
            },
        )
        assert r1.get_json()["success"] is True

        r2 = auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t2",
                "position": 1,
            },
        )
        assert r2.get_json()["success"] is True

        # Verify locks exist
        resp = auth_client.get(api_path("/workshop/pl1/locks"))
        assert len(resp.get_json()["locks"]) == 2

        resp = auth_client.post(
            api_path("/workshop/pl1/locks/unlock-all"),
            json={"track_uris": None},
        )
        data = resp.get_json()
        assert data["success"] is True, (
            f"unlock-all failed: {data}"
        )
        assert data["count"] == 2

        # Verify all unlocked
        resp = auth_client.get(api_path("/workshop/pl1/locks"))
        data = resp.get_json()
        assert data["locks"] == []

    @patch("shuffify.routes.require_auth")
    def test_unlock_specific_uris(
        self, mock_auth, auth_client
    ):
        mock_auth.return_value = MagicMock()

        auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t1",
                "position": 0,
            },
        )
        auth_client.post(
            api_path("/workshop/pl1/locks/toggle"),
            json={
                "track_uri": "spotify:track:t2",
                "position": 1,
            },
        )

        resp = auth_client.post(
            api_path("/workshop/pl1/locks/unlock-all"),
            json={
                "track_uris": ["spotify:track:t1"],
            },
        )
        data = resp.get_json()
        assert data["count"] == 1

        # t2 should still be locked
        resp = auth_client.get(api_path("/workshop/pl1/locks"))
        data = resp.get_json()
        assert len(data["locks"]) == 1
        assert data["locks"][0]["track_uri"] == (
            "spotify:track:t2"
        )


class TestUnlockAllListBound:
    def test_over_spotify_playlist_limit_rejected(self, auth_client):
        with patch("shuffify.routes.require_auth") as auth, patch(
            "shuffify.routes.track_locks.TrackLockService.bulk_unlock", autospec=True
        ) as unlock:
            response = auth_client.post(
                api_path("/workshop/pl1/locks/unlock-all"),
                json={"track_uris": [uri(i) for i in range(10_001)]},
            )

        assert response.status_code == 400
        assert response.get_json() == {
            "success": False,
            "error_code": "invalid_request",
            "category": "error",
            "message": "Invalid request.",
        }
        auth.assert_not_called()
        unlock.assert_not_called()

    @pytest.mark.parametrize("body, removed, remaining", [
        ({"track_uris": [uri(i) for i in range(10_000)]}, 1, [uri(10_000)]),
        ({"track_uris": []}, 0, [uri(9_999), uri(10_000)]),
        ({}, 2, []),
    ])
    def test_only_requested_locks_are_removed(self, auth_client, body, removed, remaining):
        with patch("shuffify.routes.require_auth", return_value=MagicMock(spec=SpotifyAPI)):
            for position, track_uri in enumerate([uri(9_999), uri(10_000)]):
                response = auth_client.post(
                    api_path("/workshop/pl1/locks/toggle"),
                    json={"track_uri": track_uri, "position": position},
                )
                assert response.status_code == 200
            response = auth_client.post(api_path("/workshop/pl1/locks/unlock-all"), json=body)
            locks = auth_client.get(api_path("/workshop/pl1/locks"))

        assert response.status_code == 200
        assert response.get_json()["count"] == removed
        assert sorted(lock["track_uri"] for lock in locks.get_json()["locks"]) == remaining


class TestToggleRowIdentity:
    """The toggle request names the pin it cycles."""

    def test_lock_id_is_optional_and_positive(self):
        from pydantic import ValidationError

        from shuffify.schemas.track_lock_requests import TrackLockToggleRequest

        base = {"track_uri": "spotify:track:t1", "position": 1}
        assert TrackLockToggleRequest(**base).lock_id is None
        assert TrackLockToggleRequest(**base, lock_id=3).lock_id == 3
        with pytest.raises(ValidationError):
            TrackLockToggleRequest(**base, lock_id=0)


@pytest.mark.parametrize("old_row", ["moved", "removed", "unknown_date"])
def test_pin_newer_copy_after_authorized_observation(auth_client, old_row):
    api = MagicMock(spec=SpotifyAPI)
    old = "2026-10-16T00:00:00Z"
    newer = "2026-12-10T00:00:00Z"
    duplicate = uri(1)
    endpoint = api_path("/workshop/pl1/locks")
    body = {"track_uri": duplicate, "position": 0}
    dates = [newer]
    if old_row != "removed":
        dates.append(old if old_row == "moved" else None)
    api.get_playlist.return_value = {
        "owner": {"id": "user123"}, "snapshot_id": "fresh", "items": {"total": len(dates)},
    }
    api.get_playlist_items_raw.return_value = {
        "offset": 0, "total": len(dates), "next": None,
        "items": [{"item": {"uri": duplicate}, "added_at": date} for date in dates],
    }

    with patch("shuffify.routes.require_auth", return_value=api):
        first = auth_client.post(f"{endpoint}/toggle", json={**body, "added_at": old})
        assert first.status_code == 200
        api.get_playlist.assert_not_called()
        first_pin = first.get_json()["lock"]
        second = auth_client.post(f"{endpoint}/toggle", json={**body, "added_at": newer})
        locks = auth_client.get(endpoint).get_json()["locks"]

    assert api.get_playlist.call_count == 2
    api.get_playlist_items_raw.assert_called_once_with("pl1", limit=50, offset=0)
    if old_row == "unknown_date":
        assert second.status_code == 409
        assert locks == [first_pin]
        return

    assert second.status_code == 200
    new_pin = second.get_json()["lock"]
    assert new_pin["added_at"] == "2026-12-10T00:00:00+00:00"
    assert new_pin["position"] == 0
    assert new_pin["id"] != first_pin["id"]
    expected = [new_pin, {**first_pin, "position": 1}] if old_row == "moved" else [new_pin]
    assert sorted(locks, key=lambda lock: lock["position"]) == expected


@pytest.mark.parametrize("authorized", [True, False])
def test_mismatched_or_unauthorized_observation_cannot_replace_a_pin(auth_client, authorized):
    api = MagicMock(spec=SpotifyAPI)
    old = "2026-10-16T00:00:00Z"
    new = "2026-12-10T00:00:00Z"
    duplicate = uri(1)
    endpoint = api_path("/workshop/pl1/locks")
    body = {"track_uri": duplicate, "position": 0}
    api.get_playlist.return_value = {
        "owner": {"id": "user123" if authorized else "someone_else"},
        "snapshot_id": "fresh",
        "items": {"total": 1},
    }
    api.get_playlist_items_raw.return_value = {
        "offset": 0, "total": 1, "next": None,
        "items": [{"item": {"uri": duplicate}, "added_at": old}],
    }

    with patch("shuffify.routes.require_auth", return_value=api):
        first = auth_client.post(f"{endpoint}/toggle", json={**body, "added_at": old})
        assert first.status_code == 200
        reply = auth_client.post(f"{endpoint}/toggle", json={**body, "added_at": new})
        locks = auth_client.get(endpoint).get_json()["locks"]

    assert reply.status_code == (409 if authorized else 403)
    assert locks == [first.get_json()["lock"]]
    if not authorized:
        api.get_playlist_items_raw.assert_not_called()


def test_pin_newer_copy_when_a_legacy_pin_still_claims_its_slot(auth_client):
    api = MagicMock(spec=SpotifyAPI)
    duplicate = uri(1)
    endpoint = api_path("/workshop/pl1/locks")
    body = {"track_uri": duplicate, "position": 0}
    api.get_playlist.return_value = {
        "owner": {"id": "user123"}, "snapshot_id": "fresh", "items": {"total": 2},
    }
    with patch("shuffify.routes.require_auth", return_value=api):
        first = auth_client.post(f"{endpoint}/toggle", json=body)
        assert first.status_code == 200
        legacy = first.get_json()["lock"]
        created = datetime.fromisoformat(legacy["created_at"]).astimezone(timezone.utc)
        old = (created - timedelta(days=1)).isoformat()
        new = (created + timedelta(days=1)).isoformat()
        api.get_playlist_items_raw.return_value = {
            "offset": 0, "total": 2, "next": None,
            "items": [{"item": {"uri": duplicate}, "added_at": date} for date in [new, old]],
        }
        second = auth_client.post(f"{endpoint}/toggle", json={**body, "added_at": new})
        locks = auth_client.get(endpoint).get_json()["locks"]

    assert second.status_code == 200
    newer = second.get_json()["lock"]
    assert newer["id"] != legacy["id"]
    assert sorted(locks, key=lambda lock: lock["position"]) == [
        newer, {**legacy, "position": 1, "added_at": old},
    ]
