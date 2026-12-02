"""Whether a workspace's Spotify connection can act: its status, and since when."""

from datetime import datetime, timezone

from shuffify.enums import ConnectionStatus
from shuffify.models.db import SpotifyConnection


class SpotifyConnectionHealth:
    """The changes to a Spotify connection's status."""

    @staticmethod
    def mark_ok(connection: SpotifyConnection) -> None:
        """Mark the connection able to act: status ok, with no broken reason.

        Only a successful connect marks a connection ok, inside the
        transaction that stores the refresh token the connect received; the
        caller commits.
        """
        if connection.status != ConnectionStatus.OK:
            connection.status = ConnectionStatus.OK
            connection.broken_reason = None
            connection.status_changed_at = datetime.now(timezone.utc)
