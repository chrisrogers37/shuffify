"""Owner Activity reads use the current login even when Spotify is unavailable."""

from functools import wraps

from flask import current_app, request, session
from sqlalchemy import select

from shuffify.enums import ConnectionStatus
from shuffify.models.db import SpotifyConnection, User, Workspace, db
from shuffify.models.workspace_control import WorkspaceControl
from shuffify.routes import api_bp, get_db_workspace, json_error, json_success, no_store
from shuffify.routes.proof_scope import proof_read_scope_error, proof_scope_mismatch
from shuffify.services import DashboardService, activity_feed
from shuffify.services.routine_starter_eligibility import starter_browser_scope


def _access(workspace_id):
    # Read scalar columns so a previously loaded connection cannot supply the grant.
    return db.session.execute(
        select(Workspace.id, Workspace.user_id, SpotifyConnection.id.label("connection_id"),
               SpotifyConnection.status, SpotifyConnection.credential_generation, SpotifyConnection.control_generation,
               WorkspaceControl.state, WorkspaceControl.generation)
        .select_from(Workspace).join(User, Workspace.user_id == User.id)
        .outerjoin(SpotifyConnection, SpotifyConnection.workspace_id == Workspace.id)
        .outerjoin(WorkspaceControl, WorkspaceControl.workspace_id == Workspace.id)
        .where(Workspace.id == workspace_id, User.is_active.is_(True))
    ).one_or_none()


def _show_history(access):
    return access.status == ConnectionStatus.OK and access.state not in ("withdrawn", "disconnected")


def _feed_reader(view):
    @wraps(view)
    def read(**params):
        from shuffify import is_db_available

        if not current_app.config["ACTIVITY_FEED_ENABLED"]:
            return json_error("Activity feed unavailable.", 404)
        if not is_db_available():
            return json_error("Database is unavailable.", 503)
        workspace = get_db_workspace(allow_paused=True)
        if workspace is None:
            return json_error("Please log in first.", 401)
        access = _access(workspace.id)
        if access is None:
            return json_error("Activity is unavailable for this account.", 403)
        show_history = _show_history(access)
        if "X-Spotify-Grant-Scope" in request.headers:
            grant = (access.connection_id, access.credential_generation, access.control_generation)
            sid = getattr(session, "sid", None)
            expected = starter_browser_scope(access, grant, sid) if show_history and sid else None
            if proof_scope_mismatch(expected):
                return proof_read_scope_error()
        payload = view(workspace.id, show_history, **params)
        if not isinstance(payload, dict):
            return payload
        if access != _access(workspace.id):
            return proof_read_scope_error()
        return json_success("Activity loaded.", workspace_id=access.id, show_spotify_history=show_history,
                            grant_generation=access.control_generation or 0, **payload)

    return no_store(read)


@api_bp.get("/activity/feed")
@_feed_reader
def owner_feed(workspace_id, show_spotify):
    try:
        page = activity_feed.list_entries(
            db.session, workspace_id, show_spotify=show_spotify, activity_type=request.args.get("type"),
            state=request.args.get("state"), origin=request.args.get("origin"), cursor=request.args.get("cursor"),
            limit=int(request.args.get("limit", 25)),
        )
    except ValueError:
        return json_error("Choose a valid Activity filter or page.", 400)
    if show_spotify and not any(request.args.get(key) for key in ("type", "state", "origin", "cursor")):
        page["stats"] = DashboardService.get_quick_stats(workspace_id)
    return page


@api_bp.get("/activity/feed/<int:entry_id>")
@api_bp.get("/activity/feed/run/<int:run_id>")
@_feed_reader
def owner_feed_entry(workspace_id, show_spotify, entry_id=None, run_id=None):
    entry = None
    if 0 < (entry_id or run_id or 0) <= 2_147_483_647:
        entry = activity_feed.lookup_entry(
            db.session, workspace_id, show_spotify=show_spotify, entry_id=entry_id, run_id=run_id,
        )
    return {"entry": entry}
