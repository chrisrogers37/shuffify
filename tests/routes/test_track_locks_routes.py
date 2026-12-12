"""
Tests for track lock routes.

Covers authentication, validation, and happy paths for
GET /workshop/<id>/locks, POST .../toggle, POST .../unlock-all.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from shuffify.models.db import TrackLock, db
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


def _observed_copies(track_uri, dates):
    api = MagicMock(spec=SpotifyAPI)
    api.get_playlist.return_value = {
        "owner": {"id": "user123"}, "snapshot_id": "fresh", "items": {"total": len(dates)},
    }
    api.get_playlist_items_raw.return_value = {
        "offset": 0, "total": len(dates), "next": None,
        "items": [{"item": {"uri": track_uri}, "added_at": date} for date in dates],
    }
    return api


@pytest.mark.parametrize("existing_pin", ["dated", "legacy", "same_date_copy"])
def test_pin_at_empty_slot_checks_for_a_pin_on_the_observed_copy(auth_client, existing_pin):
    track_uri = uri(1)
    endpoint = api_path("/workshop/pl1/locks")
    now = datetime.now(timezone.utc)
    original_date = (now - timedelta(days=1)).isoformat()
    current_date = original_date if existing_pin == "same_date_copy" else (now + timedelta(days=1)).isoformat()
    api = _observed_copies(track_uri, [current_date, original_date])

    with patch("shuffify.routes.require_auth", return_value=api):
        original = auth_client.post(f"{endpoint}/toggle", json={
            "track_uri": track_uri, "position": 0,
            **({} if existing_pin == "legacy" else {"added_at": original_date}),
        })
        assert original.status_code == 200
        api.get_playlist_items_raw.assert_not_called()

        second = auth_client.post(f"{endpoint}/toggle", json={
            "track_uri": track_uri, "position": 1, "added_at": original_date,
        })
        locks = auth_client.get(endpoint).get_json()["locks"]

    api.get_playlist_items_raw.assert_called_once_with("pl1", limit=50, offset=0)
    first_pin = original.get_json()["lock"]
    if existing_pin == "same_date_copy":
        assert second.status_code == 200
        second_pin = second.get_json()["lock"]
        assert second_pin["id"] != first_pin["id"]
        assert sorted(locks, key=lambda lock: lock["position"]) == [first_pin, second_pin]
    else:
        assert second.status_code == 409
        assert locks == [first_pin]


def test_dated_request_does_not_cycle_a_legacy_pin_with_an_undated_sibling(auth_client):
    track_uri = uri(1)
    endpoint = api_path("/workshop/pl1/locks")
    added_at = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    api = _observed_copies(track_uri, [added_at, None])
    body = {"track_uri": track_uri, "position": 0}

    with patch("shuffify.routes.require_auth", return_value=api):
        first = auth_client.post(f"{endpoint}/toggle", json=body)
        assert first.status_code == 200
        reply = auth_client.post(f"{endpoint}/toggle", json={**body, "added_at": added_at})
        locks = auth_client.get(endpoint).get_json()["locks"]

    assert reply.status_code == 409
    assert locks == [first.get_json()["lock"]]


def test_expired_stale_slot_does_not_block_a_verified_new_pin(auth_client):
    track_uri = uri(1)
    endpoint = api_path("/workshop/pl1/locks")
    old, sibling, new = [
        f"2026-10-{day}T00:00:00Z" for day in (16, 17, 18)
    ]
    api = _observed_copies(track_uri, [new, old, sibling])
    url = f"{endpoint}/toggle"

    with patch("shuffify.routes.require_auth", return_value=api):
        first = auth_client.post(url, json={"track_uri": track_uri, "position": 0, "added_at": old})
        second = auth_client.post(url, json={"track_uri": track_uri, "position": 1, "added_at": sibling})
        assert first.status_code == second.status_code == 200
        expired_id = first.get_json()["lock"]["id"]
        with auth_client.application.app_context():
            db.session.get(TrackLock, expired_id).expires_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
            db.session.commit()
        stale_request = auth_client.post(url, json={
            "track_uri": track_uri, "position": 0, "added_at": old, "lock_id": expired_id,
        })
        reply = auth_client.post(url, json={"track_uri": track_uri, "position": 0, "added_at": new})
        locks = auth_client.get(endpoint).get_json()["locks"]

    assert stale_request.status_code == 409
    assert reply.status_code == 200
    replacement = reply.get_json()["lock"]
    assert replacement["id"] != expired_id
    assert sorted(locks, key=lambda lock: lock["position"]) == [replacement, second.get_json()["lock"]]
    with auth_client.application.app_context():
        assert db.session.get(TrackLock, expired_id) is None


@pytest.mark.parametrize("case", ["dated", "undated", "relocated"])
@pytest.mark.parametrize("permanent", [False, True])
def test_explicit_create_cannot_cycle_an_active_pin(auth_client, case, permanent):
    track_uri = uri(1)
    added_at = None if case == "undated" else "2026-10-16T00:00:00Z"
    endpoint = api_path("/workshop/pl1/locks")
    url = f"{endpoint}/toggle"
    original = {"track_uri": track_uri, "position": 0, "added_at": added_at}
    dates = [added_at, None] if case == "relocated" else [added_at]
    api = _observed_copies(track_uri, dates)

    with patch("shuffify.routes.require_auth", return_value=api):
        pin = auth_client.post(url, json=original).get_json()["lock"]
        if permanent:
            pin = auth_client.post(url, json={**original, "lock_id": pin["id"]}).get_json()["lock"]
        request = original
        if case == "relocated":
            api.get_playlist_items_raw.return_value["items"].reverse()
            request = {**original, "added_at": None}
        reply = auth_client.post(url, json=request)
        assert reply.status_code == 409
        assert auth_client.get(endpoint).get_json()["locks"] == [pin]


def test_create_conflicts_when_a_same_date_pin_has_lost_its_slot(auth_client):
    track_uri = uri(1)
    added_at = "2026-10-16T00:00:00Z"
    endpoint = api_path("/workshop/pl1/locks")
    body = {"track_uri": track_uri, "position": 2, "added_at": added_at}
    api = _observed_copies(track_uri, ["2026-10-17T00:00:00Z", added_at, added_at])

    with patch("shuffify.routes.require_auth", return_value=api):
        pin = auth_client.post(f"{endpoint}/toggle", json=body).get_json()["lock"]
        api.get_playlist_items_raw.return_value["items"].reverse()
        reply = auth_client.post(f"{endpoint}/toggle", json={**body, "position": 0})
        assert reply.status_code == 409
        assert auth_client.get(endpoint).get_json()["locks"] == [pin]


@pytest.mark.parametrize("expired", [False, True])
def test_relocation_only_clears_an_expired_destination_pin(auth_client, expired):
    track_uri = uri(1)
    first_date, second_date = "2026-10-16T00:00:00Z", "2026-10-17T00:00:00Z"
    endpoint = api_path("/workshop/pl1/locks")
    url = f"{endpoint}/toggle"
    first = {"track_uri": track_uri, "position": 0, "added_at": first_date}
    second = {"track_uri": track_uri, "position": 1, "added_at": second_date}
    api = _observed_copies(track_uri, [first_date, second_date])

    with patch("shuffify.routes.require_auth", return_value=api):
        first_pin = auth_client.post(url, json=first).get_json()["lock"]
        second_pin = auth_client.post(url, json=second).get_json()["lock"]
        if expired:
            with auth_client.application.app_context():
                db.session.get(TrackLock, second_pin["id"]).expires_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
                db.session.commit()

        api.get_playlist_items_raw.return_value["items"].reverse()
        reply = auth_client.post(url, json={**second, "position": 0})
        if not expired:
            assert reply.status_code == 409
            locks = auth_client.get(endpoint).get_json()["locks"]
            assert sorted(locks, key=lambda lock: lock["position"]) == [first_pin, second_pin]
            return

        assert reply.status_code == 200
        replacement = reply.get_json()["lock"]
        assert replacement["id"] != second_pin["id"]
        assert replacement["position"] == 0
        assert replacement["added_at"] == second_pin["added_at"]
        stale = auth_client.post(url, json={**second, "position": 0, "lock_id": second_pin["id"]})
        assert stale.status_code == 409
        locks = auth_client.get(endpoint).get_json()["locks"]
        assert sorted(locks, key=lambda lock: lock["position"]) == [replacement, {**first_pin, "position": 1}]

    with auth_client.application.app_context():
        assert db.session.get(TrackLock, second_pin["id"]) is None
