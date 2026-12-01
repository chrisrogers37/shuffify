"""
Authentication service for Spotify OAuth flow.

Handles OAuth URL generation, token exchange, validation, and session management.
"""

import functools
import logging
from typing import Any, Dict, Optional, Tuple

from shuffify.services.credential_refresher import CredentialRefresher, expired_token
from shuffify.spotify.api import SpotifyAPI
from shuffify.spotify.auth import SpotifyAuthManager, TokenInfo
from shuffify.spotify.credentials import SpotifyCredentials
from shuffify.spotify.deadline import SpotifyDeadlineError, remaining_seconds
from shuffify.spotify.exceptions import SpotifyRateLimitError, SpotifyRefreshUnavailable, SpotifyTokenError

logger = logging.getLogger(__name__)


class AuthenticationError(Exception):
    """Raised when authentication fails.

    ``cause`` is the failure that triggered it, if any, so the Spotify
    failure behind it can be found (``spotify_failure_of``).
    """

    def __init__(self, message: str, *, cause: Optional[BaseException] = None):
        super().__init__(message)
        self.cause = cause


class TokenValidationError(AuthenticationError):
    """Raised when token validation fails."""

    pass


class SpotifyNotConnected(Exception):
    """The signed-in workspace has no Spotify connection that can act."""


def token_binding(connection) -> Dict[str, Any]:
    """What a session token records about the Spotify connection it was issued for.

    The connection's credential generation rises whenever its credentials are
    replaced, so a token issued before then no longer matches.
    """
    return {
        "connection_id": connection.id,
        "credential_generation": connection.credential_generation,
        "spotify_id": connection.spotify_id,
    }


def session_token(token_info: TokenInfo, binding: Dict[str, Any]) -> Dict[str, Any]:
    """A token as the session keeps it: the access token, its type and its
    expiry, and the connection it was issued for (``token_binding``).

    The refresh token is stored on the Spotify connection only.
    """
    return {
        "access_token": token_info.access_token,
        "token_type": token_info.token_type,
        "expires_at": token_info.expires_at,
        **binding,
    }


def bound_session_token(token: Any, connection) -> Optional[Dict[str, Any]]:
    """The session's token while it was issued for ``connection``'s account and
    current credentials, else None, so a reconnect never serves the old
    account's token."""
    if not AuthService.validate_session_token(token):
        return None
    binding = token_binding(connection)
    return token if all(token.get(key) == value for key, value in binding.items()) else None


class AuthService:
    """Service for managing Spotify OAuth authentication."""

    @staticmethod
    def _auth_manager(credentials: SpotifyCredentials) -> SpotifyAuthManager:
        """Build an auth manager against the given credentials."""
        return SpotifyAuthManager(credentials)

    @staticmethod
    def get_auth_url(credentials: SpotifyCredentials, *, state: str, code_challenge: str, redirect_uri: str) -> str:
        """
        Generate the Spotify authorization URL.

        Args:
            credentials: The app's credentials, from ``credentials_for``.
            state: The state the callback must return.
            code_challenge: The PKCE challenge of the verifier the exchange will send.
            redirect_uri: The site's Spotify callback (``public_url``).

        Returns:
            The authorization URL to redirect users to.

        Raises:
            AuthenticationError: If URL generation fails.
        """
        try:
            return AuthService._auth_manager(credentials).get_auth_url(
                state=state, code_challenge=code_challenge, redirect_uri=redirect_uri
            )
        except Exception as e:
            logger.error(f"Failed to generate auth URL: {e}", exc_info=True)
            raise AuthenticationError(f"Failed to generate authorization URL: {e}", cause=e) from e

    @staticmethod
    def exchange_code_for_token(
        credentials: SpotifyCredentials, code: str, *, code_verifier: str, redirect_uri: str
    ) -> Dict[str, Any]:
        """
        Exchange an authorization code for an access token.

        Args:
            credentials: The app's credentials, from ``credentials_for``.
            code: The authorization code from Spotify callback.
            code_verifier: The PKCE verifier whose challenge the authorize URL carried.
            redirect_uri: The callback the authorize URL named.

        Returns:
            Token data dictionary with access_token, refresh_token, etc.

        Raises:
            AuthenticationError: If token exchange fails.
            TokenValidationError: If token structure is invalid.
        """
        if not code:
            raise AuthenticationError("No authorization code provided")

        try:
            manager = AuthService._auth_manager(credentials)
            token_data = manager.exchange_code(code, code_verifier=code_verifier, redirect_uri=redirect_uri).to_dict()

            # Validate token structure
            AuthService._validate_token_structure(token_data)

            logger.debug("Successfully exchanged code for token")
            return token_data

        except (SpotifyDeadlineError, TokenValidationError):
            raise
        except SpotifyRateLimitError as error:
            if remaining_seconds() is not None:
                raise
            raise AuthenticationError(f"Failed to exchange code for token: {error}", cause=error) from error
        except Exception as e:
            logger.error(f"Token exchange failed: {e}", exc_info=True)
            raise AuthenticationError(f"Failed to exchange code for token: {e}", cause=e) from e

    @staticmethod
    def _validate_token_structure(token_data: Any) -> None:
        """
        Validate that token data has the required structure.

        Args:
            token_data: The token data to validate.

        Raises:
            TokenValidationError: If token structure is invalid.
        """
        if not isinstance(token_data, dict):
            raise TokenValidationError(
                f"Token data is not a dictionary: {type(token_data)}"
            )

        required_keys = ["access_token", "token_type"]
        missing_keys = [key for key in required_keys if key not in token_data]

        if missing_keys:
            raise TokenValidationError(f"Token missing required keys: {missing_keys}")

    @staticmethod
    def validate_session_token(token: Optional[Dict[str, Any]]) -> bool:
        """
        Check if a session token exists and has valid structure.

        Args:
            token: The token from session, or None.

        Returns:
            True if token is valid, False otherwise.
        """
        if not token:
            return False

        try:
            AuthService._validate_token_structure(token)
            return True
        except TokenValidationError:
            return False

    @staticmethod
    def get_authenticated_api(
        credentials: SpotifyCredentials,
        token: Optional[Dict[str, Any]],
        *,
        connection,
    ) -> SpotifyAPI:
        """
        Build an authenticated SpotifyAPI that refreshes from the stored refresh token.

        Args:
            credentials: The app's credentials, from ``credentials_for``.
            token: The session's access token, a cache. It is used only while
                it was issued for ``connection``'s account and current
                credentials (``bound_session_token``); otherwise the client
                refreshes before its first call.
            connection: The Spotify connection whose stored refresh token
                every refresh uses, and whose account the client acts as. A
                refreshed token is kept in the session, bound to it. None for
                a token just exchanged, which is used as given: it needs no
                refresh and has no stored refresh token to refresh with.

        Returns:
            An authenticated SpotifyAPI instance.

        Raises:
            AuthenticationError: If construction fails.
            SpotifyRefreshUnavailable: If the stored refresh token can't be
                reached just now. It is transient, not "signed out".
        """
        try:
            # Inject the Redis cache so responses are actually cached in
            # production (returns None when Redis is unavailable).
            from shuffify import get_spotify_cache

            if connection is None:
                usable, binding = (token if AuthService.validate_session_token(token) else None), None
            else:
                usable, binding = bound_session_token(token, connection), token_binding(connection)
            # Expiry is deliberately not pre-validated here. SpotifyAPI with
            # auto_refresh=True refreshes an expired token on construction and
            # on 401 retries, from the refresh token stored on the connection.
            token_info = TokenInfo.from_dict(usable) if usable else expired_token()
            return SpotifyAPI(
                token_info,
                CredentialRefresher(AuthService._auth_manager(credentials), binding and binding["connection_id"]),
                auto_refresh=True,
                cache=get_spotify_cache(),
                authenticated_user_id=binding and binding["spotify_id"],
                on_token_refresh=binding and functools.partial(AuthService._persist_token_to_session, binding=binding),
            )
        except (SpotifyDeadlineError, SpotifyRefreshUnavailable):
            raise
        except SpotifyRateLimitError as error:
            if remaining_seconds() is not None:
                raise
            raise AuthenticationError(f"Failed to create Spotify client: {error}", cause=error) from error
        except SpotifyTokenError as e:
            logger.error("Token initialization failed: %s", e)
            raise AuthenticationError(f"Invalid or expired token: {e}", cause=e) from e
        except Exception as e:
            logger.error(f"Failed to create Spotify API client: {e}", exc_info=True)
            raise AuthenticationError(f"Failed to create Spotify client: {e}", cause=e) from e

    @staticmethod
    def _persist_token_to_session(token_info: "TokenInfo", *, binding: Dict[str, Any]) -> None:
        """
        Write a refreshed access token and its expiry back to the Flask session.

        Wired as SpotifyAPI's ``on_token_refresh`` callback so a token refreshed
        mid-request is reused by subsequent requests instead of being
        discarded. The token is bound to the connection it was refreshed for.
        The refresh token is not written: the refresher has
        already stored a rotated one. No-ops outside a request context -- background
        scheduled jobs have no session to update, so they simply skip this.

        Best-effort: failures are logged and swallowed so token persistence can
        never break the request that triggered the refresh.

        Args:
            token_info: The freshly refreshed TokenInfo.
            binding: The connection it was refreshed for (``token_binding``).
        """
        from flask import has_request_context, session

        if not has_request_context():
            return

        try:
            session["spotify_token"] = session_token(token_info, binding)
            session.modified = True
            logger.debug("Persisted refreshed Spotify token to session")
        except Exception as e:
            logger.warning("Failed to persist refreshed token to session: %s", e)

    @staticmethod
    def get_user_data(api: SpotifyAPI) -> Dict[str, Any]:
        """
        Fetch the current user's profile data.

        Args:
            api: An authenticated SpotifyAPI.

        Returns:
            User profile data dictionary.

        Raises:
            AuthenticationError: If fetching user data fails.
        """
        try:
            return api.get_current_user()
        except SpotifyDeadlineError:
            raise
        except SpotifyRateLimitError as error:
            if remaining_seconds() is not None:
                raise
            raise AuthenticationError(f"Failed to fetch user profile: {error}", cause=error) from error
        except Exception as e:
            logger.error(f"Failed to get user data: {e}", exc_info=True)
            raise AuthenticationError(f"Failed to fetch user profile: {e}", cause=e) from e

    @staticmethod
    def revoke_access_token(credentials: SpotifyCredentials, access_token: str) -> bool:
        """
        Best-effort revocation of a Spotify access token.

        Fire-and-forget: failures are logged at DEBUG and swallowed
        so the logout flow is never blocked.

        Args:
            credentials: The app's credentials, from ``credentials_for``.
            access_token: The access token to revoke.

        Returns:
            True if the provider accepted the revocation.
        """
        try:
            return AuthService._auth_manager(credentials).revoke_token(access_token)
        except Exception as e:
            logger.debug("Token revocation skipped: %s", e)
            return False

    @staticmethod
    def authenticate_and_get_user(
        credentials: SpotifyCredentials,
        token: Dict[str, Any],
    ) -> Tuple[SpotifyAPI, Dict[str, Any]]:
        """
        Authenticate with a token and retrieve user data in one operation.

        The profile names the Spotify connection, which may not exist yet, so
        this client has no stored refresh token to refresh with: a token just
        exchanged needs none.

        Args:
            credentials: The app's credentials, from ``credentials_for``.
            token: Valid token data dictionary.

        Returns:
            Tuple of (SpotifyAPI, user_data).

        Raises:
            AuthenticationError: If authentication or user fetch fails.
        """
        api = AuthService.get_authenticated_api(credentials, token, connection=None)
        user_data = AuthService.get_user_data(api)
        return api, user_data
