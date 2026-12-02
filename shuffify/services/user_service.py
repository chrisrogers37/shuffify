"""
User service for the people who sign in and the workspaces they own.

A person signs in with Google. Their first sign-in creates them and a first
workspace. Saving a Spotify app creates the workspace's Spotify connection,
and connecting fills in its account.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from shuffify.enums import ConnectionStatus
from shuffify.models.db import SpotifyConnection, User, Workspace, db
from shuffify.services.base import commit_failure, safe_commit
from shuffify.services.credential_refresher import bound_lock_wait
from shuffify.services.google_oidc import GoogleIdentity
from shuffify.services.spotify_connection_health import SpotifyConnectionHealth

logger = logging.getLogger(__name__)


class UserServiceError(Exception):
    """Base exception for user service operations."""

    pass


class UserNotFoundError(UserServiceError):
    """Raised when a user cannot be found."""

    pass


class SpotifyConnectionChanged(UserServiceError):
    """A connect the workspace's connection has moved on from: its app was
    replaced, or another connect finished first, since this one started.
    Nothing was changed."""


class WrongSpotifyAccount(UserServiceError):
    """A Spotify account the workspace can't connect: its connection holds
    another one. Nothing was changed."""


class SpotifyAccountInUse(UserServiceError):
    """A Spotify account the workspace can't connect: another workspace's
    connection holds it. Nothing was changed."""


class SpotifyAppInUse(UserServiceError):
    """A Spotify app the workspace can't save: another workspace's connection
    has it. Nothing was changed."""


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


def _refuse_app_held_elsewhere(workspace: Workspace, client_id: str) -> None:
    """Raise ``SpotifyAppInUse`` when another workspace's connection has this app."""
    held = (
        db.session.query(SpotifyConnection.id)
        .filter(SpotifyConnection.client_id == client_id, SpotifyConnection.workspace_id != workspace.id)
        .first()
    )
    if held is not None:
        raise SpotifyAppInUse("Another workspace's Spotify connection has the app")


def _refuse_account_held_elsewhere(workspace: Workspace, spotify_id: str) -> None:
    """Raise ``SpotifyAccountInUse`` when another workspace's connection holds this account."""
    held = (
        db.session.query(SpotifyConnection.id)
        .filter(SpotifyConnection.spotify_id == spotify_id, SpotifyConnection.workspace_id != workspace.id)
        .first()
    )
    if held is not None:
        raise SpotifyAccountInUse("Another workspace's Spotify connection holds the account")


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


def _commit_or_refuse(recheck: Callable[[], None]) -> None:
    """Commit. When a unique constraint refuses it, roll back and run
    ``recheck``, which raises the refusal another workspace's row explains;
    else raise the database's error. The refusal is raised outside the
    handler, so it carries no database error. Any other database error is
    rolled back and raised.
    """
    try:
        db.session.commit()
        return
    except IntegrityError as error:
        db.session.rollback()
        refused = error
    except SQLAlchemyError:
        db.session.rollback()
        raise
    recheck()
    raise refused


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
    def save_spotify_app(workspace: Workspace, client_id: str) -> SpotifyConnection:
        """
        Save the Spotify app the workspace connects through, by its client ID.

        The client ID the connection already has changes nothing, so saving it
        again never needs a new connect. Any other creates the workspace's
        connection, or replaces its app in one transaction under the row's
        lock, the lock a refresh takes: status unchecked, no broken reason, no
        refresh token, and a new credential generation, so nothing issued
        through the old app is used again. The connected account stays, so the
        next connect must be the same Spotify account.

        Args:
            workspace: The signed-in workspace.
            client_id: The app's client ID, normalised: 32 lowercase
                hexadecimal characters.

        Raises:
            SpotifyAppInUse: Another workspace's connection has the app.
                Nothing is changed.
            SQLAlchemyError: The row's lock or the database couldn't be had
                just now, or the write was refused. Nothing is changed.
        """
        connection = workspace.spotify_connection
        if connection is not None and connection.client_id == client_id:
            return connection
        _refuse_app_held_elsewhere(workspace, client_id)
        try:
            bound_lock_wait(db.session)
            if connection is None:
                connection = SpotifyConnection(client_id=client_id)
                workspace.spotify_connection = connection
            else:
                db.session.refresh(connection, with_for_update={"key_share": True})
                # A concurrent save of the same app may have landed while this one waited for the lock.
                if connection.client_id != client_id:
                    connection.client_id = client_id
                    connection.status = ConnectionStatus.UNCHECKED
                    connection.broken_reason = None
                    connection.status_changed_at = datetime.now(timezone.utc)
                    connection.encrypted_refresh_token = None
                    connection.credential_generation += 1
        except SQLAlchemyError:
            db.session.rollback()
            raise
        # Another workspace may have saved the same app after the check above.
        _commit_or_refuse(lambda: _refuse_app_held_elsewhere(workspace, client_id))
        return connection

    @staticmethod
    def connect_spotify(
        workspace: Workspace,
        profile: Dict[str, Any],
        refresh_token: Optional[str],
        *,
        client_id: str,
        credential_generation: int,
    ) -> SpotifyConnection:
        """
        Connect a Spotify account to the workspace, through the Spotify app it saved.

        Updates the workspace's one connection, which saving the app created,
        in one transaction under the row's lock, the lock a refresh and a save
        take. The connection must still be as the connect found it: the app
        the code was exchanged as, at the credential generation the connect
        started from. Then it takes the account's fields (country and product
        only when the profile has them) and the refresh token when there is
        one, is marked ok, and gets a new credential generation, so a token
        issued before this connect is never used.

        Args:
            workspace: The signed-in workspace.
            profile: The Spotify user profile (GET /v1/me).
            refresh_token: The plaintext refresh token the connect received.
            client_id: The client ID of the app the code was exchanged as.
            credential_generation: The connection's credential generation
                when the connect started.

        Raises:
            SpotifyConnectionChanged: The connection's app or credential
                generation is no longer the connect's. Nothing is changed.
            WrongSpotifyAccount: The workspace's connection holds another
                account. Nothing is changed.
            SpotifyAccountInUse: Another workspace's connection holds the
                account. Nothing is changed.
            UserServiceError: The workspace has saved no app, or there is no
                refresh token to keep (none came and none is stored). Nothing
                is changed.
            SQLAlchemyError: The row's lock or the database couldn't be had
                just now, or the write was refused. Nothing is changed.
        """
        spotify_id = profile.get("id")
        if not spotify_id:
            raise UserServiceError("Spotify user data missing 'id' field")
        connection = workspace.spotify_connection
        if connection is None:
            raise UserServiceError("The workspace has no Spotify app saved")
        stored_token = _encrypted(refresh_token)
        try:
            bound_lock_wait(db.session)
            db.session.refresh(connection, with_for_update={"key_share": True})
            if (connection.client_id, connection.credential_generation) != (client_id, credential_generation):
                raise SpotifyConnectionChanged("The Spotify connection changed since the connect started")
            if connection.spotify_id and connection.spotify_id != spotify_id:
                raise WrongSpotifyAccount("The workspace's Spotify connection holds another account")
            _refuse_account_held_elsewhere(workspace, spotify_id)
            # Status ok means the connection can act, which takes a stored refresh token.
            if stored_token is None and not connection.encrypted_refresh_token:
                raise UserServiceError("There is no refresh token to store")
        except (UserServiceError, SQLAlchemyError):
            db.session.rollback()
            raise

        connection.spotify_id = spotify_id
        connection.spotify_display_name = profile.get("display_name")
        connection.spotify_uri = profile.get("uri")
        # GET /v1/me may omit country and product: keep what is stored then.
        if "country" in profile:
            connection.country = profile["country"]
        if "product" in profile:
            connection.spotify_product = profile["product"]
        if stored_token is not None:
            connection.encrypted_refresh_token = stored_token
        SpotifyConnectionHealth.mark_ok(connection)
        connection.credential_generation += 1
        # Another workspace may have connected the same account after the check above.
        _commit_or_refuse(lambda: _refuse_account_held_elsewhere(workspace, spotify_id))
        return connection
