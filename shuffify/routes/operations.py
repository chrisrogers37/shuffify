"""Owner-scoped operation status, independent of Spotify availability."""

from sqlalchemy import select

from shuffify.models.db import JobExecution, db
from shuffify.routes import (
    api_bp,
    get_db_workspace,
    json_error,
    json_success,
    no_store,
    require_auth_and_db,
    require_session_and_db,
    usable_connection,
)
from shuffify.services.workspace_control import read_control


def can_show_spotify_history(workspace):
    return usable_connection(workspace) is not None and not read_control(db.session, workspace.id).blocks_spotify


def local_operation_statuses(workspace_id, *, operation_id=None):
    """Read only the persisted status fields. No provider data or restoration evidence is needed."""
    query = select(
        JobExecution.id, JobExecution.kind, JobExecution.state, JobExecution.started_at, JobExecution.completed_at,
    ).where(
        JobExecution.workspace_id == workspace_id, JobExecution.kind.is_not(None), JobExecution.state.is_not(None),
    )
    if operation_id is None:
        query = query.order_by(JobExecution.started_at.desc(), JobExecution.id.desc()).limit(20)
    else:
        query = query.where(JobExecution.id == operation_id)
    return [{
        "id": row.id, "kind": row.kind, "state": row.state, "targets": [],
        "started_at": row.started_at.isoformat() if row.state != "queued" and row.started_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "progress": {}, "recovery": {"available": False, "action": None, "reason": None},
        "result": {
            "success": False, "category": "error", "error_code": "needs_attention", "retryable": False,
            "target_status": "unknown", "message": "Outcome unknown.",
        } if row.state == "needs_attention" else None,
    } for row in db.session.execute(query)]


@api_bp.get("/operations/<int:operation_id>")
@no_store
def operation_status(operation_id):
    """Return bounded progress and the stored result without private command or journal data."""
    from shuffify import is_db_available
    from shuffify.services.operations.repository import OperationRepository

    if not is_db_available():
        return json_error("Database is unavailable.", 503)
    workspace = get_db_workspace()
    if workspace is None:
        return json_error("Please log in first.", 401)
    if can_show_spotify_history(workspace):
        operation = OperationRepository().get_owned(workspace.id, operation_id)
    else:
        statuses = local_operation_statuses(workspace.id, operation_id=operation_id)
        operation = statuses[0] if statuses else None
    if operation is None:
        return json_error("Operation not found.", 404)
    return json_success("Operation loaded.", operation=operation)


def _restore_error(error):
    from flask import jsonify

    from shuffify.services.api_response import error_payload

    extra = {"operation_id": error.operation_id} if error.operation_id is not None else {}
    return jsonify(
        error_payload(error.message, error.http_status, error_code=error.code, retryable=False, **extra)
    ), error.http_status


def _restore_parent(operation_id, workspace_id):
    from shuffify.services.operations.repository import OperationRepository
    from shuffify.services.operations.restoration import RestoreUnavailable

    parent = OperationRepository().get(operation_id)
    if parent is None or parent.workspace_id != workspace_id:
        raise RestoreUnavailable("operation_not_found", "Operation not found.", 404)
    return parent


@api_bp.get("/operations/<int:operation_id>/restore-context")
@no_store
@require_session_and_db
def operation_restore_context(operation_id, workspace=None):
    """Read fresh authorized comparison facts after the original owner's local check."""
    from shuffify.routes import require_auth
    from shuffify.services.operations.control import propagate_control
    from shuffify.services.operations.restoration import RestoreUnavailable, capture_restore
    from shuffify.services.operations.restore_review import build_context, read_metadata, read_tracks

    try:
        parent = _restore_parent(operation_id, workspace.id)
        captured = capture_restore(parent, workspace.id)
        from sqlalchemy.orm import Session

        from shuffify.services.operations.repository import OperationRepository
        from shuffify.services.operations.restore_attempts import require_no_attempt

        with Session(OperationRepository().engine) as storage:
            require_no_attempt(storage, workspace.id, operation_id)
        api = require_auth()
        if api is None:
            return json_error("Please log in first.", 401)
        context = build_context(
            captured,
            lambda resource: read_tracks(api, workspace, resource),
            lambda resource: read_metadata(api, workspace, resource),
        )
        return json_success("Restoration review loaded.", context=context)
    except RestoreUnavailable as error:
        return _restore_error(error)
    except Exception as error:
        propagate_control(error)
        from flask import jsonify

        from shuffify.services.api_response import error_payload
        from shuffify.services.playlist_service import PlaylistAccessError
        from shuffify.services.workshop_commit_service import IncompletePlaylistRead, UnsupportedPlaylistItems
        from shuffify.spotify.exceptions import SpotifyAuthError, SpotifyRateLimitError

        status, code, message, retryable, extra = (
            502,
            "restore_read_failed",
            "The current playlists could not be read. Try loading the review again.",
            True,
            {},
        )
        if isinstance(error, SpotifyRateLimitError):
            status, code, message = 429, "rate_limited", "Spotify is busy. Load the review again after its retry delay."
            if type(error.retry_after) is int and error.retry_after > 0:
                extra["retry_after"] = error.retry_after
        elif isinstance(error, SpotifyAuthError):
            status, code, message, retryable = 401, "authentication_required", "Please log in again.", False
        elif isinstance(error, PlaylistAccessError):
            status, code, message, retryable = (
                403,
                "restore_access_changed",
                "A reviewed playlist is unavailable or is no longer editable.",
                False,
            )
        elif isinstance(error, UnsupportedPlaylistItems):
            status, code, message, retryable = (
                422,
                "unsupported_playlist_items",
                "A reviewed playlist contains items that cannot be restored safely.",
                False,
            )
        elif isinstance(error, IncompletePlaylistRead):
            status, code, message = (
                409,
                "restore_read_changed",
                "The playlists changed while loading. Load the review again.",
            )

        response = jsonify(error_payload(message, status, error_code=code, retryable=retryable, **extra))
        if "retry_after" in extra:
            response.headers["Retry-After"] = str(extra["retry_after"])
        return response, status


@api_bp.post("/operations/<int:operation_id>/restore")
@no_store
@require_session_and_db
def operation_restore_admit(operation_id, workspace=None):
    """Queue one immutable server-derived restoration; no provider work at admission."""
    from flask import request, session
    from pydantic import ValidationError

    from shuffify.routes.queue import AdmissionRejected, enqueue_command
    from shuffify.services.operations.commands.restore import capture_command
    from shuffify.services.operations.history import HistoryStore, get_history_scope
    from shuffify.services.operations.restoration import RestoreUnavailable
    from shuffify.services.operations.restore_review import RestoreRequest
    from shuffify.services.state_service import PLAYLIST_STATES_KEY

    try:
        _restore_parent(operation_id, workspace.id)
    except RestoreUnavailable as error:
        return _restore_error(error)

    try:
        value = RestoreRequest.model_validate(request.get_json(silent=True))
    except ValidationError:
        return _restore_error(
            RestoreUnavailable(
                "invalid_restore_review", "Load a complete restoration review before confirming it.", 400
            )
        )

    def build(storage):
        try:
            command = capture_command(storage, workspace.id, operation_id, value.reviewed)
        except RestoreUnavailable as error:
            raise AdmissionRejected(_restore_error(error)) from error
        binding = HistoryStore(session=storage).capture(
            workspace.id, get_history_scope(session), command.reserved_targets, legacy=session.get(PLAYLIST_STATES_KEY)
        )
        return command, binding

    return enqueue_command(
        workspace,
        "operation_restore",
        {"operation_id": operation_id, "reviewed": value.reviewed.model_dump(mode="json")},
        build,
    )


@api_bp.route("/playlist/<playlist_id>/operation-review", methods=["GET", "POST"])
@no_store
@require_auth_and_db
def playlist_operation_review(playlist_id, api=None, workspace=None):
    """Review and acknowledge one playlist hold with the current editor's own credential."""
    from flask import request

    from shuffify.routes.playlist_editor import playlist_editor_request_error, read_editor_playlist
    from shuffify.services.operations.repository import OperationRepository

    error = playlist_editor_request_error(playlist_id, workspace)
    if error:
        return error
    applying = request.method == "POST"
    if applying:
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {"review"} or not isinstance(body["review"], dict):
            return json_error("Load a playlist review before acknowledging it.", 400)

    playlist, error = read_editor_playlist(
        api, playlist_id, workspace.spotify_connection.spotify_id, with_snapshot=True
    )
    if error:
        return error
    snapshot = playlist["snapshot_id"]
    repo = OperationRepository()
    if applying:
        if not repo.attention_review(workspace.id, playlist_id, snapshot, confirmation=body["review"]):
            return json_error("This review has changed or expired. Review the playlist again.", 409)
        return json_success("Released the reviewed hold on this playlist.")
    review = repo.attention_review(workspace.id, playlist_id, snapshot)
    return json_success("Playlist review loaded.", review=review)
