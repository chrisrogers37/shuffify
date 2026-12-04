"""Detect externally revoked grants even when a workspace has no scheduled work."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.exc import NoResultFound
from sqlalchemy.orm import Session

from shuffify.enums import BrokenReason
from shuffify.models.db import SpotifyConnection, db
from shuffify.services.base import begin_sqlite_write
from shuffify.services.blocking_incidents import BlockingIncident, report_blocking_incident
from shuffify.services.credential_refresher import CredentialRefresher
from shuffify.services.spotify_connection_health import ConnectionRef, SpotifyConnectionHealth
from shuffify.spotify.auth import SpotifyAuthManager
from shuffify.spotify.credentials import SpotifyCredentials
from shuffify.spotify.deadline import spotify_deadline
from shuffify.spotify.dispatch_guard import SpotifyDispatchBlocked
from shuffify.spotify.exceptions import SpotifyAppRejected, SpotifyGrantRevoked

PROBE_INTERVAL = timedelta(hours=12)
RETRY_INTERVAL = timedelta(minutes=15)


@dataclass(frozen=True)
class RetainedGrant:
    connection_id: int
    workspace_id: int
    client_id: str
    generation: int
    control_generation: int
    created_at: datetime
    broken_reason: str | None  # None unless the connection is broken (its check constraint)

    def matches(self):
        return (
            SpotifyConnection.id == self.connection_id,
            SpotifyConnection.workspace_id == self.workspace_id,
            SpotifyConnection.client_id == self.client_id,
            SpotifyConnection.credential_generation == self.generation,
            SpotifyConnection.control_generation == self.control_generation,
            SpotifyConnection.created_at == self.created_at,
        )


def claim_due(now):
    """Reserve one generation for a bounded check. A crash releases it after the retry interval."""
    with Session(db.engine) as storage, storage.begin():
        if storage.get_bind().dialect.name == "sqlite":
            begin_sqlite_write(storage)
        connection = storage.scalar(
            select(SpotifyConnection)
            .where(
                SpotifyConnection.client_id.is_not(None),
                SpotifyConnection.encrypted_refresh_token.is_not(None),
                or_(SpotifyConnection.grant_probe_at.is_(None), SpotifyConnection.grant_probe_at <= now),
            )
            .order_by(SpotifyConnection.grant_probe_at.asc().nulls_first(), SpotifyConnection.id)
            .limit(1).with_for_update(skip_locked=True)
        )
        if connection is None:
            return None
        connection.grant_probe_at = now + RETRY_INTERVAL
        return RetainedGrant(
            connection.id, connection.workspace_id, connection.client_id, connection.credential_generation,
            connection.control_generation, connection.created_at, connection.broken_reason,
        )


def _withdraw_revoked(grant):
    from shuffify.services.workspace_control import disconnect_workspace, lock_control

    with Session(db.engine) as storage, storage.begin():
        # Check before and after locking, since the owner can close or rebind while a probe is in flight.
        if storage.scalar(select(SpotifyConnection.id).where(*grant.matches())) is None:
            return
        try:
            lock_control(storage, grant.workspace_id)
        except NoResultFound:
            return
        if storage.scalar(select(SpotifyConnection.id).where(*grant.matches())) is not None:
            disconnect_workspace(storage, grant.workspace_id)


def probe_one(*, now=None):
    now = now or datetime.now(timezone.utc)
    claim = claim_due(now)
    if claim is None:
        return False
    revoked = claim.broken_reason == BrokenReason.ACCESS_REVOKED
    if not revoked:
        refresher = CredentialRefresher(
            SpotifyAuthManager(SpotifyCredentials(claim.client_id)), claim.connection_id,
            client_id=claim.client_id, credential_generation=claim.generation,
            control_generation=claim.control_generation, probe_retained_grant=True,
        )
        try:
            with spotify_deadline(15):
                refresher.refresh_token()
        except SpotifyGrantRevoked:
            revoked = True
        except SpotifyAppRejected:
            # Spotify no longer accepts the workspace's app. A connection not yet broken
            # for that is marked, as a request's failure hook does, and reported once
            # (mark_broken also answers True for one already broken, so the reason is
            # checked first). Either way the grant is checked again after the full interval.
            if claim.broken_reason != BrokenReason.APP_REJECTED and SpotifyConnectionHealth.mark_broken(
                ConnectionRef(claim.connection_id, claim.workspace_id), BrokenReason.APP_REJECTED,
                claim.generation, control_generation=claim.control_generation,
            ):
                report_blocking_incident(BlockingIncident.SPOTIFY_UNAVAILABLE)
        except SpotifyDispatchBlocked:
            return True  # The grant changed after the probe reservation.
        except Exception:
            # Transport failure alone cannot establish withdrawal. Leave the short retry scheduled.
            report_blocking_incident(BlockingIncident.SPOTIFY_UNAVAILABLE)
            return True
    if revoked:
        _withdraw_revoked(claim)
    else:
        with Session(db.engine) as storage, storage.begin():
            storage.execute(
                update(SpotifyConnection).where(*claim.matches()).values(grant_probe_at=now + PROBE_INTERVAL)
            )
    return True
