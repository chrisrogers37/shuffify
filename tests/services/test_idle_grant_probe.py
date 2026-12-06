"""A signed-out workspace with no active routines still detects external revocation."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from shuffify.enums import BrokenReason, ConnectionStatus
from shuffify.models.db import db
from shuffify.services import grant_probe
from shuffify.services.blocking_incidents import BlockingIncident
from shuffify.spotify.dispatch_guard import SpotifyDispatchBlocked
from shuffify.spotify.exceptions import SpotifyAppRejected, SpotifyGrantRevoked
from tests.workspaces import new_workspace


def test_idle_grant_is_checked_using_its_own_client_and_retried_after_transient_failure(db_app):
    now = datetime.now(timezone.utc)
    workspace = new_workspace()
    connection = workspace.spotify_connection
    connection.grant_probe_at = now
    db.session.add(workspace)
    db.session.commit()
    with patch.object(grant_probe.CredentialRefresher, "refresh_token", side_effect=TimeoutError) as refresh:
        assert grant_probe.probe_one(now=now)
        assert not grant_probe.probe_one(now=now)
        refresh.assert_called_once_with()
    db.session.expire_all()
    assert connection.client_id
    with patch.object(grant_probe.CredentialRefresher, "refresh_token") as refresh:
        assert grant_probe.probe_one(now=now + grant_probe.RETRY_INTERVAL)
        assert not grant_probe.probe_one(now=now + timedelta(hours=1))
        refresh.assert_called_once_with()


def test_revoked_grant_is_withdrawn_without_touching_another_workspace(db_app):
    now = datetime.now(timezone.utc)
    revoked, other = new_workspace("alice"), new_workspace("bob")
    revoked.spotify_connection.grant_probe_at = now
    db.session.add_all([revoked, other])
    db.session.commit()
    with patch.object(grant_probe.CredentialRefresher, "refresh_token", side_effect=SpotifyGrantRevoked("refused")):
        assert grant_probe.probe_one(now=now)
    db.session.expire_all()
    assert revoked.spotify_connection is None or revoked.spotify_connection.encrypted_refresh_token is None
    assert other.spotify_connection.encrypted_refresh_token


def test_rejected_app_is_marked_reported_once_and_checked_again_after_the_full_interval(db_app):
    now = datetime.now(timezone.utc)
    workspace = new_workspace()
    connection = workspace.spotify_connection
    connection.grant_probe_at = now
    db.session.add(workspace)
    db.session.commit()
    rejected = SpotifyAppRejected("invalid client", error="invalid_client")
    with (
        patch.object(grant_probe.CredentialRefresher, "refresh_token", side_effect=rejected) as refresh,
        patch.object(grant_probe, "report_blocking_incident") as report,
    ):
        assert grant_probe.probe_one(now=now)
        assert not grant_probe.probe_one(now=now + grant_probe.RETRY_INTERVAL)
        assert grant_probe.probe_one(now=now + grant_probe.PROBE_INTERVAL)
        assert refresh.call_count == 2
        report.assert_called_once_with(BlockingIncident.SPOTIFY_UNAVAILABLE)
    db.session.expire_all()
    assert connection.status == ConnectionStatus.BROKEN
    assert connection.broken_reason == BrokenReason.APP_REJECTED
    assert connection.encrypted_refresh_token


def test_late_revocation_receipt_cannot_withdraw_replacement_grant(db_app):
    now = datetime.now(timezone.utc)
    workspace = new_workspace()
    connection = workspace.spotify_connection
    connection.grant_probe_at = now
    db.session.add(workspace)
    db.session.commit()
    claimed = grant_probe.claim_due(now)
    connection.client_id = "replacement-app"
    connection.credential_generation += 1
    db.session.commit()
    grant_probe._withdraw_revoked(claimed)
    db.session.expire_all()
    assert connection.encrypted_refresh_token
    assert connection.client_id == "replacement-app"


def test_probe_overtaken_by_withdrawal_does_not_report_spotify_outage(db_app):
    now = datetime.now(timezone.utc)
    workspace = new_workspace()
    workspace.spotify_connection.grant_probe_at = now
    db.session.add(workspace)
    db.session.commit()
    with (
        patch.object(grant_probe.CredentialRefresher, "refresh_token", side_effect=SpotifyDispatchBlocked()),
        patch.object(grant_probe, "report_blocking_incident") as report,
    ):
        assert grant_probe.probe_one(now=now)
        report.assert_not_called()
