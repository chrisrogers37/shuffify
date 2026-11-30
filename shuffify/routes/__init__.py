"""
Flask routes package for Shuffify.

This module handles HTTP requests and responses only.
All business logic is delegated to the services layer.

Feature modules register JSON endpoints on ``api_bp``, OAuth endpoints
on ``auth_bp``, and health on ``site_bp``.
"""

import functools
import logging

from flask import (
    Blueprint,
    jsonify,
    request,
    session,
)
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from shuffify.error_handlers import (
    format_validation_error,
    json_error_response,
)
from shuffify.routes.spotify_reads import run_with_read_limit
from shuffify.services import (
    AuthenticationError,
    AuthService,
    UserService,
)
from shuffify.services.credential_refresher import refresh_unavailable
from shuffify.services.live_operation_service import preflight_error_code
from shuffify.services.live_review_context import context_rejected
from shuffify.spotify.credentials import credentials_for
from shuffify.spotify.exceptions import SpotifyAppUnavailable

logger = logging.getLogger(__name__)
api_bp = Blueprint("api", __name__, url_prefix="/api")
auth_bp = Blueprint("auth", __name__)
site_bp = Blueprint("site", __name__)


# =============================================================================
# Helper Functions (shared across all route modules)
# =============================================================================


# The keys a session token carries a refresh token under, plaintext or encrypted. The session keeps none.
_SESSION_REFRESH_KEYS = frozenset({"refresh_token", "encrypted_refresh_token"})


def is_authenticated() -> bool:
    """Check if the user has a valid session token.

    The session keeps the access token and its expiry, a cache; the Spotify
    connection is the refresh token's only home. Every signed-in request
    passes this check, so a live session that still carries a refresh token,
    plaintext or encrypted, has it dropped here.
    """
    token = session.get("spotify_token")
    if isinstance(token, dict) and not _SESSION_REFRESH_KEYS.isdisjoint(token):
        token = {key: value for key, value in token.items() if key not in _SESSION_REFRESH_KEYS}
        session["spotify_token"] = token
    return AuthService.validate_session_token(token)


def _signed_in_connection():
    """The Spotify connection of the session's workspace, or None when there is none.

    Looked up as ``get_db_workspace`` does, so the workspace's id is cached in
    the session.
    """
    workspace = get_db_workspace()
    return workspace.spotify_connection if workspace is not None else None


def _signed_in_connection_id():
    connection = _signed_in_connection()
    return connection.id if connection is not None else None


def require_auth():
    """
    Get an authenticated Spotify API client, or None.

    The client refreshes from the refresh token stored on the workspace's
    Spotify connection. The session's access token is a cache: a session that
    names its account and holds no access token gets one from the stored
    refresh token, and without a stored token it is signed out before any
    client is built. When the stored token can't be reached just now,
    ``SpotifyRefreshUnavailable`` passes through: it is not "signed out".

    Returns:
        SpotifyAPI if authenticated, None otherwise.
    """
    connection_id = _signed_in_connection_id
    if not is_authenticated():
        try:
            connection = _signed_in_connection()
        except SQLAlchemyError as error:
            # Finding the row is the refresh's first step, here as in the refresher.
            raise refresh_unavailable(error, None) from error
        if connection is None or not connection.encrypted_refresh_token:
            return None
        connection_id = connection.id
    try:
        return AuthService.get_authenticated_api(
            credentials_for(None),
            session.get("spotify_token"),
            connection_id=connection_id,
            authenticated_user_id=(session.get("user_data") or {}).get("id"),
        )
    except (AuthenticationError, SpotifyAppUnavailable):
        return None


def json_error(message: str, status_code: int = 400) -> tuple:
    """Return a JSON error response.

    Delegates to `error_handlers.json_error_response` so the error envelope
    is constructed in exactly one place. Both names exist because they
    serve different layers -- routes default to 400, the global handlers
    always know their status -- but the payload shape is defined once.
    """
    return json_error_response(message, status_code)


def json_success(message: str, **extra) -> dict:
    """Return a JSON success response."""
    return jsonify({
        "success": True,
        "message": message,
        "category": "success",
        **extra,
    })


def validate_json(schema_class):
    """
    Parse and validate the JSON request body against a Pydantic schema.

    Returns:
        (parsed_model, None) on success.
        (None, error_response_tuple) on failure.

    Usage::

        parsed, err = validate_json(MySchema)
        if err:
            return err
        # use parsed.field ...
    """
    data = request.get_json(silent=True)
    if not data:
        return None, json_error(
            "Request body must be JSON.", 400
        )

    try:
        return schema_class(**data), None
    except ValidationError as e:
        return None, json_error(
            f"Validation error: {format_validation_error(e)}",
            400,
        )


def require_auth_and_db(f=None, *, on_preflight_error=None, parse_body=None):
    """
    Decorator that enforces authentication and database availability.

    Checks performed in order:
    1. require_auth() -- returns 401 if not authenticated
    2. is_db_available() -- returns 503 if DB is down
    3. get_db_workspace() -- returns 401 if the workspace is not found in DB

    An optional ``parse_body`` returns (body, error response). Check it for a
    signed-in session before constructing the client, which may refresh a
    Spotify token over the network. Pass the accepted body to the view.

    Injects ``api`` (SpotifyAPI) and ``workspace`` (Workspace model)
    as keyword arguments to the wrapped function.

    ``on_preflight_error(message, status_code)`` optionally formats these
    gate failures and a refused Spotify data read.

    Usage::

        @api_bp.route("/endpoint")
        @require_auth_and_db
        def my_route(api=None, workspace=None):
            # api and workspace are guaranteed non-None here
            ...
    """
    if f is None:
        return functools.partial(
            require_auth_and_db, on_preflight_error=on_preflight_error, parse_body=parse_body
        )
    preflight_error = on_preflight_error or json_error

    @functools.wraps(f)
    def decorated_function(*args, **kwargs):
        if parse_body is not None:
            if not AuthService.validate_session_token(session.get("spotify_token")):
                return preflight_error("Please log in first.", 401)
            body, error = parse_body()
            if error is not None:
                return error
            kwargs["body"] = body

        api = require_auth()
        if not api:
            return preflight_error("Please log in first.", 401)

        from shuffify import is_db_available
        if not is_db_available():
            return preflight_error(
                "Database is unavailable.", 503
            )

        workspace = get_db_workspace()
        if not workspace:
            return preflight_error("User not found.", 401)

        kwargs["api"] = api
        kwargs["workspace"] = workspace
        return run_with_read_limit(f, preflight_error, *args, **kwargs)

    return decorated_function


def require_session_and_db(view=None, *, on_preflight_error=None):
    """Authorize queue requests from the session and database without Spotify I/O."""
    if view is None:
        return functools.partial(require_session_and_db, on_preflight_error=on_preflight_error)
    preflight_error = on_preflight_error or json_error

    @functools.wraps(view)
    def authorized(*args, **kwargs):
        if not is_authenticated():
            return preflight_error("Please log in first.", 401)
        from shuffify import is_db_available

        if not is_db_available():
            return preflight_error("Database is unavailable.", 503)
        workspace = get_db_workspace()
        if workspace is None:
            return preflight_error("User not found.", 401)
        return run_with_read_limit(view, preflight_error, *args, workspace=workspace, **kwargs)

    return authorized


def json_reply(reply):
    """A service's ``(payload, status)`` or ``(payload, status, headers)`` reply as a JSON response."""
    payload, status_code, *headers = reply
    return (jsonify(payload), status_code, *headers)


def context_preflight(kind="live_context"):
    """``on_preflight_error`` for a read-only review: it changed nothing and may be loaded again."""

    def preflight(message, status_code):
        return json_reply(context_rejected(
            preflight_error_code(status_code), status_code, message,
            retryable=status_code in (401, 429, 503), kind=kind,
        ))

    return preflight


def no_store(view):
    """Mark a view whose every response, errors included, must not be cached.

    The app's after_request hook sends ``Cache-Control: no-store`` for marked
    views, so CSRF, oversize, preflight and unexpected failures are covered too.
    Apply it between ``@api_bp.route`` and the view's other decorators.
    """
    view.no_store = True
    return view


def get_db_workspace():
    """
    Get the database Workspace of the session's Spotify account.

    The Spotify account in ``session["user_data"]`` finds its connection,
    and so its workspace. The workspace's PK is cached in the session
    (``_db_workspace_id``), and a cached workspace is used only while its
    connection is still the session's account.

    Returns:
        Workspace model instance or None if not found.
    """
    from sqlalchemy.orm import joinedload

    from shuffify.models.db import Workspace, db

    user_data = session.get("user_data")
    if not user_data or "id" not in user_data:
        return None
    spotify_id = user_data["id"]

    # Fast path: the cached workspace, while it belongs to the session's account.
    # A second call in the same request finds it in the identity map.
    cached_id = session.get("_db_workspace_id")
    if cached_id:
        workspace = db.session.get(
            Workspace, cached_id, options=[joinedload(Workspace.spotify_connection)]
        )
        connection = workspace.spotify_connection if workspace is not None else None
        if connection is not None and connection.spotify_id == spotify_id:
            return workspace
        session.pop("_db_workspace_id", None)
        session.modified = True

    # Slow path: lookup by the account's spotify_id
    workspace = UserService.get_workspace(spotify_id)
    if workspace is not None:
        session["_db_workspace_id"] = workspace.id
        session.modified = True
    return workspace


def log_activity(
    workspace_id: int,
    activity_type,
    description: str,
    **kwargs,
) -> None:
    """
    Log a user activity. Never raises -- failures are logged as warnings.

    This is a convenience wrapper around ActivityLogService.log() that
    silences exceptions so activity logging never disrupts route handlers.

    Args:
        workspace_id: The internal database workspace ID.
        activity_type: An ActivityType enum value.
        description: Human-readable description of the action.
        **kwargs: Additional keyword args passed to ActivityLogService.log()
            (e.g., playlist_id, playlist_name, metadata).
    """
    try:
        from shuffify.services.activity_log_service import (
            ActivityLogService,
        )
        ActivityLogService.log(
            workspace_id=workspace_id,
            activity_type=activity_type,
            description=description,
            **kwargs,
        )
    except Exception as e:
        logger.warning("Activity logging failed: %s", e)


def load_schedule_context(workspace):
    """
    Load upstream sources and playlist pairs for schedule forms.

    Returns (upstream_sources_map, pairs_by_playlist) with graceful
    fallback to empty dicts if DB queries fail.
    """
    from shuffify.services import (
        PlaylistPairService,
        UpstreamSourceService,
    )

    upstream_sources_map = {}
    try:
        sources = (
            UpstreamSourceService
            .list_all_sources_for_workspace(
                workspace.id
            )
        )
        for src in sources:
            tid = src.target_playlist_id
            if tid not in upstream_sources_map:
                upstream_sources_map[tid] = []
            upstream_sources_map[tid].append(
                src.to_dict()
            )
    except Exception as e:
        logger.warning(
            "Could not load upstream sources: %s",
            e,
        )

    pairs_by_playlist = {}
    try:
        pairs = PlaylistPairService.get_pairs_for_workspace(
            workspace.id
        )
        pairs_by_playlist = {
            p.production_playlist_id: p.to_dict()
            for p in pairs
        }
    except Exception as e:
        logger.warning(
            "Could not load playlist pairs: %s",
            e,
        )

    return upstream_sources_map, pairs_by_playlist


# =============================================================================
# Import route modules to register their routes on the Blueprint.
# These must be at the bottom to avoid circular imports.
# =============================================================================

from shuffify.routes import (  # noqa: E402, F401
    contexts,
    core,
    operations,
    playlist_pairs,
    playlist_preferences,
    playlist_setup,
    playlists,
    raid_panel,
    routines,
    schedules,
    settings,
    shuffle,
    snapshots,
    track_locks,
    workshop,
)
