"""
Sign-in, Spotify connect, logout and process health routes.
"""

import hmac
import logging
import secrets
from datetime import datetime, timezone

from flask import (
    current_app,
    jsonify,
    redirect,
    request,
    session,
)

from shuffify.enums import ActivityType
from shuffify.routes import (
    auth_bp,
    get_db_workspace,
    log_activity,
    site_bp,
    spotify_redirect_url,
)
from shuffify.services import (
    AuthenticationError,
    AuthService,
    LoginHistoryService,
    UserService,
    UserServiceError,
    google_oidc,
)
from shuffify.services.auth_notice import GOOGLE_SIGN_IN, SPOTIFY_CONNECT, stored_notice
from shuffify.services.auth_service import session_token, token_binding
from shuffify.services.user_service import SpotifyAccountRefused
from shuffify.spotify.auth import TokenInfo, code_challenge, new_code_verifier
from shuffify.spotify.credentials import credentials_for
from shuffify.spotify.exceptions import SpotifyAppUnavailable

logger = logging.getLogger(__name__)


def _auth_notice(code, flow):
    """Store one authored notice of a flow for the session API."""
    notice = stored_notice(code, flow)
    if notice is not None:
        session["auth_notice"] = notice


def _state_matches(stored, returned):
    """Whether the state a provider returned is the one stored, compared as UTF-8 bytes.

    compare_digest raises TypeError on a str that is not ASCII, so any value,
    however odd, is a refusal and never a 500.
    """
    return (
        isinstance(stored, str)
        and bool(stored)
        and hmac.compare_digest(stored.encode(), (returned or "").encode())
    )


def _connect_redirect_url():
    """The Spotify callback URL that the authorize URL and the code exchange send.

    Raises:
        SpotifyAppUnavailable: If the site has no public origin, so there is
            no callback for Spotify to send the browser back to.
    """
    redirect_uri = spotify_redirect_url()
    if redirect_uri is None:
        raise SpotifyAppUnavailable("No public origin is set for the Spotify callback")
    return redirect_uri


def _callback_refusal(flow):
    """The refusal for an error or a missing code that a provider returned, or None."""
    error = request.args.get("error")
    if error:
        logger.warning("%s returned an OAuth error: %r", flow, error[:100])
        return "access_denied" if error == "access_denied" else "oauth_failed"
    if not request.args.get("code"):
        logger.error("No authorization code in the %s callback", flow)
        return "missing_code"
    return None


# =============================================================================
# Process Health
# =============================================================================


@site_bp.route("/health")
def health():
    """Health check for Docker, Railway's deploy check and monitoring.

    Answers 200 when the database answers a query and 503 when it does not.
    """
    from shuffify import is_db_available

    db_healthy = is_db_available()

    return (
        jsonify(
            {
                "status": "healthy" if db_healthy else "degraded",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        ),
        200 if db_healthy else 503,
    )


# =============================================================================
# Sign-in with Google
# =============================================================================


@auth_bp.route("/login")
def login():
    """Start Google sign-in.

    Signing in replaces the session, so, as with logout, another site must not
    start it: a request marked Sec-Fetch-Site: cross-site goes back to the home
    page and leaves the session unchanged. The state is kept under its own
    session key, ``google_state``, and the nonce is derived from it, so the
    Spotify connect flow can neither consume nor overwrite it.
    """
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return redirect("/")
    if not request.args.get("legal_consent"):
        _auth_notice("consent_required", GOOGLE_SIGN_IN)
        return redirect("/")
    client_id = current_app.config.get("GOOGLE_CLIENT_ID")
    redirect_uri = current_app.config.get("GOOGLE_REDIRECT_URI")
    if not client_id or not redirect_uri:
        logger.error("Login error: Google sign-in is not configured")
        _auth_notice("login_failed", GOOGLE_SIGN_IN)
        return redirect("/")

    state = secrets.token_urlsafe(32)
    session["google_state"] = state
    logger.debug("Redirecting to Google")
    return redirect(
        google_oidc.authorization_url(
            client_id=client_id, redirect_uri=redirect_uri, state=state
        )
    )


@auth_bp.route("/auth/google/callback")
def google_callback():
    """Finish Google sign-in.

    ``google_state`` is taken out of the session first, whatever the outcome:
    a state is used once. The person is found by their Google subject, or
    created with a first workspace, in a transaction that commits before the
    session changes, so a failed sign-in leaves the session as it was. Then
    the session id is regenerated, the session cleared, and the person, their
    Google subject and their first workspace written to it. Login history and
    activity are best effort, and name the person by internal id only.
    """
    stored_state = session.pop("google_state", None)
    session.modified = True
    refusal = _callback_refusal("Google")
    if refusal is not None:
        _auth_notice(refusal, GOOGLE_SIGN_IN)
        return redirect("/")
    if not _state_matches(stored_state, request.args.get("state")):
        logger.error("Google sign-in state mismatch: possible CSRF attack")
        _auth_notice("invalid_state", GOOGLE_SIGN_IN)
        return redirect("/")

    config = current_app.config
    try:
        id_token = google_oidc.exchange_code(
            code=request.args["code"],
            redirect_uri=config.get("GOOGLE_REDIRECT_URI"),
            client_id=config.get("GOOGLE_CLIENT_ID"),
            client_secret=config.get("GOOGLE_CLIENT_SECRET"),
        )
        identity = google_oidc.verify_id_token(
            google_oidc.decode_id_token(id_token),
            client_id=config.get("GOOGLE_CLIENT_ID"),
            nonce=google_oidc.nonce_for(stored_state),
        )
    except google_oidc.GoogleSignInRefused as refused:
        logger.warning("Google sign-in refused: %s", refused.reason)
        _auth_notice("oauth_failed", GOOGLE_SIGN_IN)
        return redirect("/")

    try:
        result = UserService.sign_in_with_google(identity)
    except UserServiceError as error:
        logger.error("Failed to save the sign-in: %s", type(error).__name__)
        _auth_notice("authentication_failed", GOOGLE_SIGN_IN)
        return redirect("/")
    workspace = result.workspace
    person = workspace.user

    # Regenerate the session ID to prevent session fixation attacks.
    # Flask-Session's regenerate() deletes the old server-side record,
    # issues a new SID, and marks the session modified. Pre-sign-in data is
    # cleared before the identity is written.
    current_app.session_interface.regenerate(session)
    session.clear()
    session["user_id"] = person.id
    session["google_sub"] = person.google_sub
    session["workspace_id"] = workspace.id
    previous = result.previous_login_at
    session["previous_login_at"] = previous.isoformat() if previous else None
    session["is_new_user"] = result.is_new

    try:
        LoginHistoryService.record_login(
            user_id=person.id,
            request=request,
            session_id=getattr(session, "sid", None),
            login_type="oauth_initial",
        )
    except Exception as e:
        # Login history failure should NOT block login
        logger.warning(
            "Failed to record login history: %s. Login continues without history tracking.",
            e,
        )

    log_activity(
        workspace_id=workspace.id,
        activity_type=ActivityType.LOGIN,
        description="Signed in with Google",
    )
    logger.info("User %s authenticated successfully", person.id)
    return redirect("/")


# =============================================================================
# Connecting Spotify, through the workspace's own Spotify app
# =============================================================================


@auth_bp.route("/spotify/connect")
def spotify_connect():
    """Start connecting the signed-in workspace's Spotify account, through the
    Spotify app the workspace saved.

    Another site must not start it: a request marked Sec-Fetch-Site:
    cross-site goes back to the home page with the session unchanged. A
    workspace that has saved no app goes to the setup step that saves one.
    The state and the PKCE verifier are kept with the workspace they are for,
    under their own session key, ``spotify_connect``, so Google sign-in can
    neither consume nor overwrite them. Only the verifier's challenge leaves
    the server.
    """
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return redirect("/")
    workspace = get_db_workspace()
    if workspace is None:
        return redirect("/")
    connection = workspace.spotify_connection
    if connection is None:
        return redirect("/setup/3")
    state = secrets.token_urlsafe(32)
    verifier = new_code_verifier()
    try:
        auth_url = AuthService.get_auth_url(
            credentials_for(connection),
            state=state,
            code_challenge=code_challenge(verifier),
            redirect_uri=_connect_redirect_url(),
        )
    except (AuthenticationError, SpotifyAppUnavailable) as e:
        logger.error("Spotify connect could not start: %s", e)
        _auth_notice("login_failed", SPOTIFY_CONNECT)
        return redirect("/")
    session["spotify_connect"] = {
        "state": state,
        "verifier": verifier,
        "workspace_id": workspace.id,
    }
    logger.debug("Redirecting to Spotify")
    return redirect(auth_url)


@auth_bp.route("/spotify/callback")
def spotify_callback():
    """Finish connecting Spotify to the signed-in workspace.

    ``spotify_connect`` is taken out of the session first, whatever the
    outcome: its state and verifier are used once. It must name the session's
    workspace, so a sign-in as someone else in between gets invalid_state, and
    the workspace must still have its saved app. The verifier goes to Spotify
    once, in the code exchange, made as that app. The workspace's connection
    is updated (``UserService.connect_spotify``), and the session's access
    token is bound to it. The session is never cleared: a signed-in person
    stays signed in, and only ``spotify_connect`` and the Spotify token change.
    """
    pending = session.pop("spotify_connect", None)
    session.modified = True
    workspace = get_db_workspace()
    if workspace is None:
        return redirect("/")
    refusal = _callback_refusal("Spotify")
    if refusal is not None:
        _auth_notice(refusal, SPOTIFY_CONNECT)
        return redirect("/")
    connection = workspace.spotify_connection
    if not (
        connection is not None
        and isinstance(pending, dict)
        and pending.get("workspace_id") == workspace.id
        and isinstance(pending.get("verifier"), str)
        and _state_matches(pending.get("state"), request.args.get("state"))
    ):
        logger.error("Spotify connect state mismatch: possible CSRF attack")
        _auth_notice("invalid_state", SPOTIFY_CONNECT)
        return redirect("/")

    try:
        credentials = credentials_for(connection)
        token_data = AuthService.exchange_code_for_token(
            credentials,
            request.args["code"],
            code_verifier=pending["verifier"],
            redirect_uri=_connect_redirect_url(),
        )
        _, profile = AuthService.authenticate_and_get_user(credentials, token_data)
    except (AuthenticationError, SpotifyAppUnavailable) as e:
        logger.warning("Spotify connect failed: %s", e)
        _auth_notice("authentication_failed", SPOTIFY_CONNECT)
        return redirect("/")

    try:
        connection = UserService.connect_spotify(
            workspace, profile, token_data.get("refresh_token")
        )
    except SpotifyAccountRefused as refused:
        logger.warning(
            "Spotify connect refused for workspace %s: %s", workspace.id, refused
        )
        _auth_notice("oauth_failed", SPOTIFY_CONNECT)
        return redirect("/")
    except UserServiceError as error:
        logger.error("Failed to save the Spotify connection: %s", type(error).__name__)
        _auth_notice("authentication_failed", SPOTIFY_CONNECT)
        return redirect("/")

    session["spotify_token"] = session_token(
        TokenInfo.from_dict(token_data), token_binding(connection)
    )
    if connection.encrypted_refresh_token and token_data.get("refresh_token"):
        logger.debug("Stored encrypted refresh token for connection %s", connection.id)
    logger.info("Connected Spotify to workspace %s", workspace.id)
    return redirect("/")


# =============================================================================
# Logout
# =============================================================================


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """Clear session and log out.

    POST-only and CSRF-protected (via the app-wide CSRFProtect): logout is a
    state-changing operation, so a GET link or cross-site `<img src>` must not
    be able to force-logout users. A Spotify access token in the session is
    revoked best effort, as the workspace's saved app; Google sign-in keeps no
    Google token to revoke.
    """
    # Best-effort token revocation (fire-and-forget)
    try:
        access_token = (session.get("spotify_token") or {}).get("access_token")
        workspace = get_db_workspace() if access_token else None
        connection = workspace.spotify_connection if workspace else None
        if connection is not None:
            AuthService.revoke_access_token(credentials_for(connection), access_token)
    except Exception as e:
        logger.warning("Token revocation failed during logout: %s", e)

    # Record logout event and activity before clearing session
    try:
        workspace = get_db_workspace()
        if workspace:
            flask_session_id = getattr(session, "sid", None)
            LoginHistoryService.record_logout(
                user_id=workspace.user_id,
                session_id=flask_session_id,
            )
            log_activity(
                workspace_id=workspace.id,
                activity_type=ActivityType.LOGOUT,
                description="Logged out",
            )
    except Exception as e:
        logger.warning("Failed to record logout: %s", e)

    session.clear()
    return redirect("/")
