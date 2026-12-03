"""Detect externally revoked grants even when a workspace has no scheduled work."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from shuffify.enums import BrokenReason, ConnectionStatus
from shuffify.models.db import SpotifyConnection, db
from shuffify.services.base import begin_sqlite_write
from shuffify.services.blocking_incidents import BlockingIncident, report_blocking_incident
from shuffify.services.credential_refresher import CredentialRefresher
from shuffify.spotify.auth import SpotifyAuthManager
from shuffify.spotify.credentials import SpotifyCredentials
from shuffify.spotify.deadline import spotify_deadline
from shuffify.spotify.exceptions import SpotifyGrantRevoked

PROBE_INTERVAL = timedelta(hours=12)
RETRY_INTERVAL = timedelta(minutes=15)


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
        return (
            connection.id, connection.workspace_id, connection.client_id, connection.credential_generation,
            connection.status == ConnectionStatus.BROKEN and connection.broken_reason == BrokenReason.ACCESS_REVOKED,
        )


def _withdraw_revoked(connection_id, workspace_id, generation):
    from shuffify.services.workspace_control import disconnect_workspace, lock_control

    with Session(db.engine) as storage, storage.begin():
        lock_control(storage, workspace_id)
        connection = storage.get(SpotifyConnection, connection_id)
        if connection and connection.credential_generation == generation and connection.client_id:
            disconnect_workspace(storage, workspace_id)


def probe_one(*, now=None):
    now = now or datetime.now(timezone.utc)
    claim = claim_due(now)
    if claim is None:
        return False
    connection_id, workspace_id, client_id, generation, revoked = claim
    if not revoked:
        refresher = CredentialRefresher(
            SpotifyAuthManager(SpotifyCredentials(client_id)), connection_id,
            client_id=client_id, credential_generation=generation,
        )
        try:
            with spotify_deadline(15):
                refresher.refresh_token()
        except SpotifyGrantRevoked:
            revoked = True
        except Exception:
            # Transport failure alone cannot establish withdrawal. Leave the short retry scheduled.
            report_blocking_incident(BlockingIncident.SPOTIFY_UNAVAILABLE)
            return True
    if revoked:
        _withdraw_revoked(connection_id, workspace_id, generation)
    else:
        with Session(db.engine) as storage, storage.begin():
            storage.execute(update(SpotifyConnection).where(
                SpotifyConnection.id == connection_id, SpotifyConnection.credential_generation == generation,
            ).values(grant_probe_at=now + PROBE_INTERVAL))
    return True
