"""
User service for the people who sign in and the workspaces they own.

Handles a Spotify sign-in: the person, their workspace and its Spotify
connection, created at the account's first sign-in and updated at each one.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import contains_eager

from shuffify.enums import ConnectionStatus
from shuffify.models.db import SpotifyConnection, User, Workspace, db
from shuffify.services.base import commit_failure, safe_commit
from shuffify.spotify.credentials import credentials_for

logger = logging.getLogger(__name__)


class UserServiceError(Exception):
    """Base exception for user service operations."""

    pass


class UserNotFoundError(UserServiceError):
    """Raised when a user cannot be found."""

    pass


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


class UserService:
    """Service for the people who sign in and the workspaces they own."""

    @staticmethod
    def sign_in_from_spotify(
        user_data: Dict[str, Any],
        refresh_token: Optional[str] = None,
    ) -> SignInResult:
        """
        Save a Spotify sign-in: the person, their workspace and its connection.

        The Spotify account's connection finds the workspace. At the
        account's first sign-in the person, the workspace and the
        connection are created in one transaction, then the workspace's
        default settings. Every later sign-in updates the connection's
        account fields (country and product only when the profile has
        them) and the person's profile, and counts the login. Each stores
        the refresh token when there is one.

        Two first sign-ins of one account at once: the second finds the
        connection the first created and updates it.

        Args:
            user_data: The Spotify user profile dictionary.
                Expected keys:
                - 'id' (str): Spotify user ID (REQUIRED)
                - 'display_name' (str): Display name
                - 'images' (list): Image dicts with 'url' key
                - 'country' (str): ISO 3166-1 alpha-2 code
                - 'product' (str): Spotify subscription level
                - 'uri' (str): Spotify URI for the user
            refresh_token: The plaintext refresh token the sign-in received.

        Returns:
            SignInResult with the Workspace and whether it is new.

        Raises:
            UserServiceError: If the sign-in can't be saved.
        """
        spotify_id = user_data.get("id")
        if not spotify_id:
            raise UserServiceError(
                "Spotify user data missing 'id' field"
            )

        now = datetime.now(timezone.utc)
        stored_token = _encrypted(refresh_token)

        workspace = UserService.get_workspace(spotify_id)
        if workspace is None:
            workspace = UserService._create(user_data, stored_token, now)
            if workspace is not None:
                return SignInResult(workspace=workspace, is_new=True)
            # Another first sign-in of this account created it first.
            workspace = UserService.get_workspace(spotify_id)
            if workspace is None:
                raise UserServiceError("Failed to save the sign-in")

        person = workspace.user
        previous_login_at = person.last_login_at
        UserService._update(workspace, user_data, stored_token, now)
        safe_commit("save sign-in", UserServiceError)
        logger.info(
            "Updated existing user %s: login #%d",
            person.id,
            person.login_count,
        )
        return SignInResult(
            workspace=workspace, is_new=False, previous_login_at=previous_login_at
        )

    @staticmethod
    def _create(
        user_data: Dict[str, Any],
        stored_token: Optional[str],
        now: datetime,
    ) -> Optional[Workspace]:
        """Create the person, the workspace and the connection in one transaction.

        Returns None when another sign-in of the account has created its
        connection first.
        """
        person = User(
            display_name=user_data.get("display_name"),
            profile_image_url=_profile_image_url(user_data),
            last_login_at=now,
            login_count=1,
        )
        workspace = Workspace(user=person)
        workspace.spotify_connection = SpotifyConnection(
            client_id=credentials_for(None).client_id,
            spotify_id=user_data["id"],
            spotify_display_name=user_data.get("display_name"),
            country=user_data.get("country"),
            spotify_product=user_data.get("product"),
            spotify_uri=user_data.get("uri"),
            encrypted_refresh_token=stored_token,
            status=ConnectionStatus.OK,
            status_changed_at=now,
        )
        db.session.add(workspace)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return None
        except Exception as error:
            db.session.rollback()
            logger.error("Failed to save sign-in: %s", error, exc_info=True)
            raise commit_failure(UserServiceError, "save sign-in") from error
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
    def _update(
        workspace: Workspace,
        user_data: Dict[str, Any],
        stored_token: Optional[str],
        now: datetime,
    ) -> None:
        connection = workspace.spotify_connection
        connection.spotify_display_name = user_data.get("display_name")
        connection.spotify_uri = user_data.get("uri")
        # GET /v1/me may omit country and product: keep what is stored then.
        if "country" in user_data:
            connection.country = user_data["country"]
        if "product" in user_data:
            connection.spotify_product = user_data["product"]
        if stored_token is not None:
            connection.encrypted_refresh_token = stored_token

        person = workspace.user
        person.display_name = user_data.get("display_name")
        person.profile_image_url = _profile_image_url(user_data)
        person.last_login_at = now
        person.login_count = (person.login_count or 0) + 1
        person.updated_at = now

    @staticmethod
    def get_workspace(
        spotify_id: str,
        *,
        workspace_id: Optional[int] = None,
    ) -> Optional[Workspace]:
        """
        Look up the workspace a Spotify account is connected to.

        Args:
            spotify_id: The Spotify user ID.
            workspace_id: When given, the workspace with this ID, only
                while it is the one connected to ``spotify_id``.

        Returns:
            Workspace instance, its connection loaded, if found; None otherwise.
        """
        if not spotify_id:
            return None
        query = (
            Workspace.query.join(Workspace.spotify_connection)
            .options(contains_eager(Workspace.spotify_connection))
            .filter(SpotifyConnection.spotify_id == spotify_id)
        )
        if workspace_id is not None:
            query = query.filter(Workspace.id == workspace_id)
        return query.first()


def _profile_image_url(user_data: Dict[str, Any]) -> Optional[str]:
    """The profile's first image, if it has one."""
    images = user_data.get("images", [])
    return images[0].get("url") if images else None
