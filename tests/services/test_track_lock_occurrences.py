"""Pins belong to one row of a playlist, not to every row sharing a URI."""

import pytest

from shuffify.enums import LockTier
from shuffify.models.db import TrackLock, db
from shuffify.services.track_lock_service import TrackLockService
from tests.workspaces import new_workspace

PLAYLIST = "playlist_dup"
K, H, I = "spotify:track:k", "spotify:track:h", "spotify:track:i"
DUP = "spotify:track:dup"
BEFORE = [K, DUP, H, I, DUP]  # [K, O, H, I, N]


@pytest.fixture
def workspace(app_ctx):
    row = new_workspace(spotify_id="lock_occ_user", display_name="Lock Occ")
    db.session.add(row)
    db.session.commit()
    return row


def positions(workspace):
    return sorted(
        (lock.position, lock.track_uri, lock.lock_tier)
        for lock in TrackLockService.get_locks_for_playlist(workspace.id, PLAYLIST)
    )


def test_pinning_the_second_copy_leaves_the_first_pin_alone(workspace):
    first = TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 1)
    second = TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 4)
    assert first["id"] != second["id"]
    assert positions(workspace) == [
        (1, DUP, LockTier.STANDARD), (4, DUP, LockTier.STANDARD),
    ]


def test_toggle_by_lock_id_cycles_only_that_pin(workspace):
    first = TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 1)
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 4)
    upgraded = TrackLockService.toggle_lock(
        workspace.id, PLAYLIST, DUP, 1, lock_id=first["id"],
    )
    assert upgraded["lock_tier"] == LockTier.SUPER
    assert positions(workspace) == [
        (1, DUP, LockTier.SUPER), (4, DUP, LockTier.STANDARD),
    ]
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 1, lock_id=first["id"])
    assert positions(workspace) == [(4, DUP, LockTier.STANDARD)]


def test_lock_id_for_another_uri_is_not_cycled(workspace):
    other = TrackLockService.toggle_lock(workspace.id, PLAYLIST, K, 0)
    result = TrackLockService.toggle_lock(
        workspace.id, PLAYLIST, DUP, 1, lock_id=other["id"],
    )
    assert result["track_uri"] == DUP and result["id"] != other["id"]
    assert (0, K, LockTier.STANDARD) in positions(workspace)


def test_reconcile_keeps_the_pin_on_the_original_copy(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 1)
    after = [DUP, DUP, K, H, I]  # newest copy N (old 4) first, O (old 1) still at 1
    TrackLockService.update_positions_after_reorder(
        workspace.id, PLAYLIST, after, sources=[4, 1, 0, 2, 3], before_uris=BEFORE,
    )
    assert positions(workspace) == [(1, DUP, LockTier.STANDARD)]


def test_reconcile_follows_the_pinned_copy_when_it_moves(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 4)  # the newer copy
    after = [DUP, DUP, K, H, I]
    TrackLockService.update_positions_after_reorder(
        workspace.id, PLAYLIST, after, sources=[4, 1, 0, 2, 3], before_uris=BEFORE,
    )
    assert positions(workspace) == [(0, DUP, LockTier.STANDARD)]


def test_reconcile_drops_only_the_removed_copys_pin(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 1)
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 4)
    after = [K, DUP, H, I]  # O (old 1) removed
    TrackLockService.update_positions_after_reorder(
        workspace.id, PLAYLIST, after, sources=[0, 4, 2, 3], before_uris=BEFORE,
    )
    assert positions(workspace) == [(1, DUP, LockTier.STANDARD)]


def test_reconcile_with_a_stale_position_and_one_copy_follows_that_copy(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, H, 0)  # stale: H sits at 2
    TrackLockService.update_positions_after_reorder(
        workspace.id, PLAYLIST, [H, K, DUP, I, DUP],
        sources=[2, 0, 1, 3, 4], before_uris=BEFORE,
    )
    assert positions(workspace) == [(0, H, LockTier.STANDARD)]


def test_reconcile_never_guesses_between_copies_with_a_stale_position(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 0)  # K sits at 0
    TrackLockService.update_positions_after_reorder(
        workspace.id, PLAYLIST, [DUP, DUP, K, H, I],
        sources=[4, 1, 0, 2, 3], before_uris=BEFORE,
    )
    assert positions(workspace) == []


def test_legacy_reconcile_keeps_a_pin_whose_slot_still_holds_the_uri(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 1)
    TrackLockService.update_positions_after_reorder(
        workspace.id, PLAYLIST, [DUP, DUP, K, H, I],
    )
    assert positions(workspace) == [(1, DUP, LockTier.STANDARD)]


def test_legacy_reconcile_does_not_pick_a_copy_when_the_slot_changed(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 1)
    TrackLockService.update_positions_after_reorder(
        workspace.id, PLAYLIST, [K, H, DUP, I, DUP],
    )
    assert positions(workspace) == []


def test_legacy_reconcile_still_moves_a_unique_uri(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, H, 2)
    TrackLockService.update_positions_after_reorder(
        workspace.id, PLAYLIST, [H, K, DUP, I, DUP],
    )
    assert positions(workspace) == [(0, H, LockTier.STANDARD)]


def test_locked_uris_are_unchanged_for_rotation(workspace):
    TrackLockService.toggle_lock(workspace.id, PLAYLIST, DUP, 1)
    assert TrackLockService.get_locked_uris(workspace.id, PLAYLIST) == {DUP}
    assert TrackLockService.get_locked_positions(workspace.id, PLAYLIST) == {1: DUP}
