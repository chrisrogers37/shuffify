"""
Tests for PendingRaidService.

Tests cover listing pending raid tracks and promoting them
when a finalize is verified.
"""

from datetime import datetime, timezone

import pytest

from shuffify.enums import PendingRaidStatus
from shuffify.models.db import PendingRaidTrack, db
from shuffify.services.operations.executors.collect_storage import stage_pending
from shuffify.services.pending_raid_service import (
    PendingRaidService,
)
from shuffify.services.user_service import UserService


@pytest.fixture
def workspace(db_app):
    """Provide a test user."""
    with db_app.app_context():
        result = UserService.sign_in_from_spotify({
            "id": "user123",
            "display_name": "Test User",
            "images": [],
        })
        yield result.workspace


@pytest.fixture
def sample_tracks():
    """Sample track dicts for staging."""
    return [
        {
            "uri": "spotify:track:t1",
            "name": "Track One",
            "artists": ["Artist A"],
            "album_name": "Album 1",
            "album_image_url": "https://img/1.jpg",
            "duration_ms": 200000,
        },
        {
            "uri": "spotify:track:t2",
            "name": "Track Two",
            "artists": ["Artist B", "Artist C"],
            "album_name": "Album 2",
            "album_image_url": "https://img/2.jpg",
            "duration_ms": 180000,
        },
        {
            "uri": "spotify:track:t3",
            "name": "Track Three",
            "artists": ["Artist A"],
            "album_name": "Album 3",
        },
    ]


def stage(workspace, target_playlist_id, tracks):
    """Stage ``tracks`` as the Collect executor does, and commit them."""
    stage_pending(db.session, workspace.id, target_playlist_id, tracks)
    db.session.commit()


# =============================================================
# List Pending
# =============================================================


class TestList:
    """Tests for PendingRaidService.list_pending."""

    def test_list_pending(self, workspace, sample_tracks):
        stage(workspace, "pl1", sample_tracks)
        pending = PendingRaidService.list_pending(
            workspace.id, "pl1"
        )
        assert len(pending) == 3

    def test_list_excludes_promoted(
        self, workspace, sample_tracks
    ):
        stage(workspace, "pl1", sample_tracks)
        # Promote one
        track = PendingRaidTrack.query.first()
        PendingRaidService.complete_finalize([track])
        pending = PendingRaidService.list_pending(
            workspace.id, "pl1"
        )
        assert len(pending) == 2


# =============================================================
# Complete Finalize
# =============================================================


class TestCompleteFinalize:
    """Tests for PendingRaidService.complete_finalize."""

    def test_complete_finalize_promotes_pending_tracks(
        self, workspace, sample_tracks
    ):
        stage(workspace, "pl1", sample_tracks)
        PendingRaidService.complete_finalize(
            PendingRaidTrack.query.all()
        )
        tracks = PendingRaidTrack.query.all()
        assert len(tracks) == 3
        for t in tracks:
            assert t.status == PendingRaidStatus.PROMOTED
            assert t.resolved_at is not None

    def test_a_retried_finalize_leaves_already_promoted_tracks_untouched(
        self, workspace, sample_tracks
    ):
        stage(workspace, "pl1", sample_tracks)
        first, *rest = PendingRaidTrack.query.order_by(PendingRaidTrack.id).all()
        PendingRaidService.complete_finalize([first])
        earlier = datetime(2026, 1, 1, tzinfo=timezone.utc)
        first.resolved_at = earlier
        db.session.commit()

        PendingRaidService.complete_finalize(PendingRaidTrack.query.all())

        assert db.session.get(PendingRaidTrack, first.id).resolved_at == earlier
        for t in rest:
            assert db.session.get(PendingRaidTrack, t.id).status == PendingRaidStatus.PROMOTED
