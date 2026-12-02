"""Stage a Spotify Developer Dashboard app URL in the signed-in session."""

import logging
import re
import time

from flask import request, session

from shuffify.error_handlers import json_error_response
from shuffify.routes import api_bp, get_db_workspace, json_error, json_success
from shuffify.services.auth_notice import CONNECT_NOTICE

logger = logging.getLogger(__name__)

# A bare client secret has the same shape as a client ID. Require the URL
# copied from the app's Dashboard page, and keep only its public ID.
_DASHBOARD_APP = re.compile(r"https://developer\.spotify\.com/dashboard/([0-9a-fA-F]{32})(?:/settings)?/?")
CANDIDATE_KEY = "spotify_app_candidate"
CANDIDATE_TTL_SECONDS = 15 * 60


def candidate_for(workspace):
    """Read an unexpired candidate only in the workspace that staged it."""
    candidate = session.get(CANDIDATE_KEY)
    if not candidate:
        return None
    if candidate["workspace_id"] != workspace.id or candidate["expires_at"] <= time.time():
        session.pop(CANDIDATE_KEY, None)
        return None
    return candidate["client_id"]


@api_bp.route("/workspace/spotify-app", methods=["PUT"])
def save_spotify_app():
    """Stage the dashboard app for PKCE. Only a completed connect claims it."""
    workspace = get_db_workspace()
    if workspace is None:
        return json_error("Please log in first.", 401)
    body = request.get_json(silent=True)
    url = body["dashboard_url"] if isinstance(body, dict) and body.keys() == {"dashboard_url"} else None
    match = _DASHBOARD_APP.fullmatch(url) if isinstance(url, str) else None
    if match is None:
        logger.info("Refused a Spotify Dashboard URL for workspace %s", workspace.id)
        return json_error_response(
            "Copy the app page URL from your browser's address bar in the Spotify Developer Dashboard.",
            400,
            error_code="invalid_dashboard_url",
            retryable=False,
        )
    session[CANDIDATE_KEY] = {
        "workspace_id": workspace.id,
        "client_id": match[1].lower(),
        "expires_at": time.time() + CANDIDATE_TTL_SECONDS,
    }
    # Staging again invalidates an outstanding authorization, even for the same ID.
    session.pop("spotify_connect", None)
    session.pop(CONNECT_NOTICE, None)
    logger.info("Staged a Spotify app for workspace %s", workspace.id)
    return json_success("Spotify app ready to connect.", status="unchecked")
