"""The Spotify app a workspace connects through: saving its client ID."""

import logging
import re

from flask import request, session
from sqlalchemy.exc import SQLAlchemyError

from shuffify.error_handlers import json_error_response
from shuffify.routes import api_bp, get_db_workspace, json_error, json_success
from shuffify.services import UserService
from shuffify.services.auth_notice import CONNECT_NOTICE
from shuffify.services.credential_refresher import LOCK_TIMEOUT_SECONDS
from shuffify.services.user_service import SpotifyAppInUse

logger = logging.getLogger(__name__)

# A Spotify client ID: 32 hexadecimal characters, nothing around them.
_CLIENT_ID = re.compile(r"[0-9A-Fa-f]{32}")


def _client_id(body):
    """The client ID a save names, lowercased, or None unless the body is
    exactly ``{"client_id": <32 hexadecimal characters>}``."""
    if not isinstance(body, dict) or body.keys() != {"client_id"}:
        return None
    value = body["client_id"]
    if not isinstance(value, str) or _CLIENT_ID.fullmatch(value) is None:
        return None
    return value.lower()


@api_bp.route("/workspace/spotify-app", methods=["PUT"])
def save_spotify_app():
    """Save the Spotify app the signed-in workspace connects through.

    Only the signed-in person and their workspace are checked, never the
    Spotify connection, so a workspace can save or replace its app in any
    status. The body is ``{"client_id": ...}``. Answers the saved client ID
    and the connection's status, and removes the last connect's notice. A
    refusal never repeats what was sent, and no log line names a client ID:
    they name the connection.
    """
    workspace = get_db_workspace()
    if workspace is None:
        return json_error("Please log in first.", 401)
    client_id = _client_id(request.get_json(silent=True))
    if client_id is None:
        logger.info("Refused a Spotify app for workspace %s: not a client ID", workspace.id)
        return json_error_response(
            "A Spotify client ID is 32 characters, digits and the letters a to f. "
            "Copy it from your app's page in the Spotify Developer Dashboard.",
            400,
            error_code="invalid_client_id",
            retryable=False,
        )
    try:
        connection = UserService.save_spotify_app(workspace, client_id)
    except SpotifyAppInUse:
        logger.info("Refused a Spotify app for workspace %s: another workspace has it", workspace.id)
        return json_error_response(
            "This app is already used by another workspace.", 409, error_code="app_in_use_elsewhere", retryable=False
        )
    except SQLAlchemyError as error:
        # The type only: a database error's text carries the values it was sent.
        logger.warning("Saving the Spotify app of workspace %s failed (%s)", workspace.id, type(error).__name__)
        response, status = json_error_response(
            "The Spotify app could not be saved just now. Try again.", 503, retryable=True
        )
        response.headers["Retry-After"] = str(LOCK_TIMEOUT_SECONDS)
        return response, status
    logger.info("Saved the Spotify app of connection %s", connection.id)
    session.pop(CONNECT_NOTICE, None)
    return json_success("Spotify app saved.", client_id=connection.client_id, status=connection.status)
