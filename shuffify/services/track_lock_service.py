"""
Service for managing per-track position locks within playlists.

Supports two lock tiers:
- Standard: auto-expires after 30 days.
- Super: permanent until manually removed.

Locked tracks are protected from shuffle reordering,
rotation swap-outs, and manual drag-and-drop in the Workshop.
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Set

from shuffify.enums import LockTier
from shuffify.models.db import TrackLock, db
from shuffify.services.base import safe_commit
from shuffify.services.playlist_lock import locked_commit_target

logger = logging.getLogger(__name__)

STANDARD_EXPIRY_DAYS = TrackLock.STANDARD_EXPIRY_DAYS


class TrackLockError(Exception):
    """Base error for track lock operations."""

    pass


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class TrackLockConflict(TrackLockError):
    """The request names a pin that is gone or belongs to another row."""


class TrackLockService:
    """Manages per-track position locks."""

    @staticmethod
    def _active_filter():
        """SQLAlchemy filter clause for non-expired locks."""
        now = datetime.now(timezone.utc)
        return db.or_(
            TrackLock.expires_at.is_(None),
            TrackLock.expires_at > now,
        )

    @staticmethod
    @locked_commit_target("playlist_id")
    def toggle_lock(
        workspace_id: int,
        playlist_id: str,
        track_uri: str,
        position: int,
        lock_id: Optional[int] = None,
        added_at: Optional[datetime] = None,
    ) -> Optional[Dict]:
        """
        Cycle lock tier: unlocked -> standard -> super -> unlocked.

        A pin belongs to one row. ``lock_id`` names the pin being cycled;
        without it only a pin on this URI at this exact position is
        cycled, so pinning a second copy of a URI never changes the first.
        ``added_at`` is the row's Spotify added_at, kept so the pin finds
        the same copy after a refresh. A ``lock_id`` that is gone, names
        another URI, or whose stored ``added_at`` disagrees raises
        ``TrackLockConflict`` and changes nothing.

        Returns:
            Dict with new lock state, or None if unlocked.
        """
        query = TrackLock.query.filter_by(
            workspace_id=workspace_id,
            spotify_playlist_id=playlist_id,
        )
        if lock_id is not None:
            # An explicit id never retargets: a missing pin or one on another
            # URI is a conflict, not a reason to cycle or create a different pin.
            existing = query.filter_by(id=lock_id).first()
            if existing is None or existing.track_uri != track_uri:
                raise TrackLockConflict(
                    "That pin changed or was removed. Refresh locks and try again."
                )
        else:
            existing = query.filter_by(
                track_uri=track_uri, position=position
            ).first()
        if (
            existing is not None
            and added_at is not None
            and existing.occurrence_added_at is not None
            and existing.occurrence_added_at != _utc(added_at)
        ):
            raise TrackLockConflict(
                "That pin belongs to a different copy of this track. "
                "Refresh locks and try again."
            )

        if existing is None:
            return TrackLockService._create_lock(
                workspace_id, playlist_id, track_uri,
                position, LockTier.STANDARD, added_at,
            )

        if existing.is_expired:
            db.session.delete(existing)
            db.session.flush()
            return TrackLockService._create_lock(
                workspace_id, playlist_id, track_uri,
                position, LockTier.STANDARD, added_at,
            )

        if existing.lock_tier == LockTier.STANDARD:
            existing.lock_tier = LockTier.SUPER
            existing.expires_at = None
            safe_commit(
                "upgrade lock to super for "
                f"{track_uri} in {playlist_id}",
                TrackLockError,
            )
            return existing.to_dict()

        # Super lock -> unlock
        db.session.delete(existing)
        safe_commit(
            f"unlock {track_uri} in {playlist_id}",
            TrackLockError,
        )
        return None

    @staticmethod
    def _create_lock(
        workspace_id: int,
        playlist_id: str,
        track_uri: str,
        position: int,
        tier: str,
        added_at: Optional[datetime] = None,
    ) -> Dict:
        """Create a new TrackLock record."""
        now = datetime.now(timezone.utc)
        expires_at = None
        if tier == LockTier.STANDARD:
            expires_at = now + timedelta(
                days=STANDARD_EXPIRY_DAYS
            )

        lock = TrackLock(
            workspace_id=workspace_id,
            spotify_playlist_id=playlist_id,
            track_uri=track_uri,
            position=position,
            lock_tier=tier,
            created_at=now,
            expires_at=expires_at,
            occurrence_added_at=added_at,
        )
        db.session.add(lock)
        safe_commit(
            f"create {tier} lock for {track_uri} "
            f"at pos {position} in {playlist_id}",
            TrackLockError,
        )
        return lock.to_dict()

    @staticmethod
    @locked_commit_target("playlist_id")
    def unlock(
        workspace_id: int,
        playlist_id: str,
        track_uri: str,
    ) -> bool:
        """
        Remove a lock for a specific track.

        Returns:
            True if a lock was removed, False if none existed.
        """
        count = TrackLock.query.filter_by(
            workspace_id=workspace_id,
            spotify_playlist_id=playlist_id,
            track_uri=track_uri,
        ).delete()
        safe_commit(
            f"unlock {track_uri} in {playlist_id}",
            TrackLockError,
        )
        return count > 0

    @staticmethod
    @locked_commit_target("playlist_id")
    def bulk_unlock(
        workspace_id: int,
        playlist_id: str,
        track_uris: Optional[List[str]] = None,
    ) -> int:
        """
        Unlock multiple (or all) tracks in a playlist.

        Args:
            track_uris: Specific URIs to unlock, or None
                to unlock all tracks in the playlist.

        Returns:
            Number of locks removed.
        """
        query = TrackLock.query.filter_by(
            workspace_id=workspace_id,
            spotify_playlist_id=playlist_id,
        )
        if track_uris is not None:
            query = query.filter(
                TrackLock.track_uri.in_(track_uris)
            )
        count = query.delete(
            synchronize_session="fetch"
        )
        safe_commit(
            f"bulk unlock {count} tracks in {playlist_id}",
            TrackLockError,
        )
        return count

    @staticmethod
    def get_locks_for_playlist(
        workspace_id: int,
        playlist_id: str,
    ) -> List[TrackLock]:
        """Return all active (non-expired) locks for a playlist."""
        return TrackLock.query.filter(
            TrackLock.workspace_id == workspace_id,
            TrackLock.spotify_playlist_id == playlist_id,
            TrackLockService._active_filter(),
        ).all()

    @staticmethod
    def get_locked_positions(
        workspace_id: int,
        playlist_id: str,
    ) -> Dict[int, str]:
        """
        Return {position: track_uri} for all active locks.

        Used by shuffle algorithms to know which positions
        are immovable.
        """
        locks = TrackLockService.get_locks_for_playlist(
            workspace_id, playlist_id,
        )
        return {lock.position: lock.track_uri for lock in locks}

    @staticmethod
    def get_locked_uris(
        workspace_id: int,
        playlist_id: str,
    ) -> Set[str]:
        """
        Return set of track URIs that are actively locked.

        Used by rotation to exclude locked tracks from
        the eligible swap-out pool.
        """
        locks = TrackLockService.get_locks_for_playlist(
            workspace_id, playlist_id,
        )
        return {lock.track_uri for lock in locks}

    @staticmethod
    def update_positions_after_reorder(
        workspace_id: int,
        playlist_id: str,
        new_uri_order: List[str],
        *,
        session=None,
        commit=True,
        sources: Optional[List[Optional[int]]] = None,
        before_uris: Optional[List[str]] = None,
    ) -> int:
        """
        Reconcile lock positions after a playlist reorder.

        A pin follows its own row. ``sources[new]`` is the old index of the
        row now at ``new`` (None for an added row) and ``before_uris`` the
        old order: together they tell which copy of a duplicated URI a pin
        was on. Without them a pin on a URI that appears more than once
        stays only if its slot still holds that URI, and is dropped
        otherwise, since another copy would be a guess. Pins on removed
        rows are deleted.

        Returns:
            Number of locks updated (not deleted).
        """
        if session is not None and commit:
            raise ValueError("An explicit track-lock session requires commit=False.")
        storage = session if session is not None else db.session
        locks = storage.query(TrackLock).filter_by(
            workspace_id=workspace_id,
            spotify_playlist_id=playlist_id,
        ).all()

        if not locks:
            return 0

        copies: Dict[str, List[int]] = {}
        for idx, uri in enumerate(new_uri_order):
            copies.setdefault(uri, []).append(idx)
        new_by_old = {}
        if sources is not None and before_uris is not None:
            new_by_old = {
                old: new for new, old in enumerate(sources) if old is not None
            }

        outcomes = []
        for lock in locks:
            if sources is not None and before_uris is not None:
                new_pos = TrackLockService._follow_row(
                    lock, before_uris, new_by_old, new_uri_order
                )
            else:
                slots = copies.get(lock.track_uri, [])
                if len(slots) == 1:
                    new_pos = slots[0]
                elif lock.position in slots:
                    new_pos = lock.position
                else:
                    new_pos = None
            outcomes.append((lock, new_pos))

        # Delete, park movers on unused negative slots, then settle: the
        # unique slot constraint must hold between every statement.
        for lock, new_pos in outcomes:
            if new_pos is None:
                storage.delete(lock)
                logger.info(
                    "Deleted lock for %s at %s in %s: its row was removed "
                    "or cannot be told from another copy",
                    lock.track_uri, lock.position, playlist_id,
                )
        storage.flush()
        movers = [(lock, pos) for lock, pos in outcomes if pos is not None and lock.position != pos]
        for lock, _ in movers:
            lock.position = -lock.id
        storage.flush()
        for lock, new_pos in movers:
            lock.position = new_pos
        updated = sum(1 for _, p in outcomes if p is not None)

        if commit:
            safe_commit(
                f"reconcile lock positions in {playlist_id} "
                f"({updated} updated)",
                TrackLockError,
            )
        else:
            storage.flush()
        return updated

    @staticmethod
    def _follow_row(lock, before_uris, new_by_old, new_uri_order):
        """New slot of the one row a lock was on, or None."""
        pos = lock.position
        if 0 <= pos < len(before_uris) and before_uris[pos] == lock.track_uri:
            old = pos
        else:
            held = [i for i, uri in enumerate(before_uris) if uri == lock.track_uri]
            if len(held) != 1:
                return None
            old = held[0]
        new = new_by_old.get(old)
        if new is None or new_uri_order[new] != lock.track_uri:
            return None
        return new

    # ---------------------------------------------------------
    # Graceful-fallback helper for callers that should never
    # crash when the lock update fails.
    # ---------------------------------------------------------

    @staticmethod
    def safe_reconcile_positions(
        workspace_id: int,
        playlist_id: str,
        new_uris: List[str],
        **row_identity,
    ) -> None:
        """update_positions_after_reorder with graceful fallback."""
        try:
            TrackLockService.update_positions_after_reorder(
                workspace_id, playlist_id, new_uris, **row_identity
            )
        except Exception as e:
            db.session.rollback()
            logger.warning(
                "Failed to reconcile locks after "
                "reorder for %s: %s",
                playlist_id, e,
            )
