"""
User service for the people who sign in and the workspaces they own.

A person signs in with Google. Their first sign-in creates them and a first
workspace; the workspace's Spotify connection is attached afterwards, through
the Spotify connect flow.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.exc import IntegrityError

from shuffify.enums import ConnectionStatus
from shuffify.models.db import SpotifyConnection, User, Workspace, db
from shuffify.services.base import commit_failure, safe_commit
from shuffify.services.google_oidc import GoogleIdentity
from shuffify.spotify.credentials import credentials_for

logger = logging.getLogger(__name__)


class UserServiceError(Exception):
    """Base exception for user service operations."""

    pass


class UserNotFoundError(UserServiceError):
    """Raised when a user cannot be found."""

    pass


class SpotifyAccountRefused(UserServiceError):
    """A Spotify account the workspace can't connect: another workspace holds it,
    or the workspace's connection holds another account. Nothing was changed."""


@dataclass
class SignInResult:
    """A saved sign-in: the workspace signed in to, and whether this sign-in created it."""

    workspace: Workspace
    is_new: bool
    # When the person signed in before this sign-in; None on their first.
    previous_login_at: Optional[datetime] = None


def _encrypted(refresh_token: Optional[str]) -> Optional[str]:
    """The refresh token as it is stored, or None when there is none or encryption is not set up."""
    from shuffify.services.token_service import TokenService

    if not refresh_token or not TokenService.is_initialized():
        return None
    return TokenService.encrypt_token(refresh_token)


def _first_workspace(person: User) -> Optional[Workspace]:
    return Workspace.query.filter_by(user_id=person.id).order_by(Workspace.id).first()


def _commit_or_none(operation: str) -> bool:
    """Commit; False, rolled back, when a unique constraint refused it."""
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return False
    except Exception as error:
        db.session.rollback()
        logger.error("Failed to %s: %s", operation, type(error).__name__)
        raise commit_failure(UserServiceError, operation) from error
    return True


class UserService:
    """Service for the people who sign in and the workspaces they own."""

    @staticmethod
    def sign_in_with_google(identity: GoogleIdentity) -> SignInResult:
        """
        Save a Google sign-in: the person, found by their Google subject, and their first workspace.

        The person's first sign-in creates them and a first workspace in one
        transaction, then the workspace's default settings (best effort).
        Every later sign-in counts the login and writes the name, picture and
        email address (with whether Google verified it) only when the token
        carries them, never clearing a stored one. Identity keys on the
        subject alone, never on the email address.

        Two first sign-ins of one person at once: the second loses on the
        unique subject and signs in the person the first created.

        Returns:
            SignInResult with the person's first workspace and whether it is new.

        Raises:
            UserServiceError: If the sign-in can't be saved.
        """
        now = datetime.now(timezone.utc)
        person = User.query.filter_by(google_sub=identity.sub).first()
        if person is None:
            workspace = UserService._create(identity, now)
            if workspace is not None:
                return SignInResult(workspace=workspace, is_new=True)
            # Another first sign-in of this person created them first.
            person = User.query.filter_by(google_sub=identity.sub).first()
            if person is None:
                raise UserServiceError("Failed to save the sign-in")

        previous_login_at = person.last_login_at
        UserService._update(person, identity, now)
        workspace = _first_workspace(person) or Workspace(user=person)
        db.session.add(workspace)
        safe_commit("save sign-in", UserServiceError)
        logger.info("Updated existing user %s: login #%d", person.id, person.login_count)
        return SignInResult(workspace=workspace, is_new=False, previous_login_at=previous_login_at)

    @staticmethod
    def _create(identity: GoogleIdentity, now: datetime) -> Optional[Workspace]:
        """Create the person and their first workspace in one transaction.

        Returns None when another sign-in of the same person created them first.
        """
        person = User(
            google_sub=identity.sub,
            display_name=identity.name,
            profile_image_url=identity.picture,
            email=identity.email,
            email_verified=identity.email_verified,
            last_login_at=now,
            login_count=1,
        )
        workspace = Workspace(user=person)
        db.session.add(workspace)
        if not _commit_or_none("save sign-in"):
            return None
        logger.info("Success: save sign-in")
        logger.info("Created new user %s", person.id)

        # Default settings: a failure here does not block the sign-in.
        try:
            from shuffify.services.user_settings_service import (
                UserSettingsService,
            )

            UserSettingsService.get_or_create(workspace.id)
        except Exception as settings_err:
            logger.warning(
                "Failed to create default settings "
                "for workspace %s: %s",
                workspace.id,
                settings_err,
            )
        return workspace

    @staticmethod
    def _update(person: User, identity: GoogleIdentity, now: datetime) -> None:
        if identity.name is not None:
            person.display_name = identity.name
        if identity.picture is not None:
            person.profile_image_url = identity.picture
        if identity.email is not None:
            person.email = identity.email
            person.email_verified = identity.email_verified
        person.last_login_at = now
        person.login_count = (person.login_count or 0) + 1
        person.updated_at = now

    @staticmethod
    def connect_spotify(
        workspace: Workspace,
        profile: Dict[str, Any],
        refresh_token: Optional[str],
    ) -> SpotifyConnection:
        """
        Connect a Spotify account to the workspace, through the site's Spotify app.

        Creates the workspace's one connection, or updates it: the account's
        fields (country and product only when the profile has them), the
        refresh token when there is one, status ok, and a new credential
        generation, so a token issued before this connect is never used.

        Args:
            workspace: The signed-in workspace.
            profile: The Spotify user profile (GET /v1/me).
            refresh_token: The plaintext refresh token the connect received.

        Raises:
            SpotifyAccountRefused: Another workspace's connection holds the
                account, or this workspace's connection holds another one.
                Nothing is changed.
            UserServiceError: If the connection can't be saved.
        """
        spotify_id = profile.get("id")
        if not spotify_id:
            raise UserServiceError("Spotify user data missing 'id' field")
        connection = workspace.spotify_connection
        if connection is not None and connection.spotify_id and connection.spotify_id != spotify_id:
            raise SpotifyAccountRefused("The workspace's Spotify connection holds another account")
        held_elsewhere = SpotifyConnection.query.filter(
            SpotifyConnection.spotify_id == spotify_id, SpotifyConnection.workspace_id != workspace.id
        ).first()
        if held_elsewhere is not None:
            raise SpotifyAccountRefused("Another workspace's Spotify connection holds the account")

        now = datetime.now(timezone.utc)
        if connection is None:
            connection = SpotifyConnection(client_id=credentials_for(None).client_id)
            workspace.spotify_connection = connection
        connection.spotify_id = spotify_id
        connection.spotify_display_name = profile.get("display_name")
        connection.spotify_uri = profile.get("uri")
        # GET /v1/me may omit country and product: keep what is stored then.
        if "country" in profile:
            connection.country = profile["country"]
        if "product" in profile:
            connection.spotify_product = profile["product"]
        stored_token = _encrypted(refresh_token)
        if stored_token is not None:
            connection.encrypted_refresh_token = stored_token
        if connection.status != ConnectionStatus.OK:
            connection.status = ConnectionStatus.OK
            connection.broken_reason = None
            connection.status_changed_at = now
        connection.credential_generation = (connection.credential_generation or 0) + 1
        if not _commit_or_none("connect Spotify"):
            # A connect for the same account in another workspace committed first.
            raise SpotifyAccountRefused("Another workspace's Spotify connection holds the account")
        return connection
