"""Read-only routine review and exact-ID activation routes."""

from flask import abort, request
from pydantic import ValidationError

from shuffify.error_handlers import format_validation_error
from shuffify.models.db import db
from shuffify.routes import (
    api_bp,
    context_preflight,
    get_db_workspace,
    json_error,
    json_reply,
    no_store,
    require_auth_and_db,
)
from shuffify.schemas.playlist_setup_requests import is_playlist_id
from shuffify.schemas.routine_requests import (
    RoutineActivateRequest,
    RoutineReviewRequest,
    RoutineStateRequest,
)
from shuffify.services.routine_activation_service import RoutineActivationService
from shuffify.services.routine_starter_eligibility import starter_available, starter_grant
from shuffify.services.routine_starter_preview import starter_preview
from shuffify.services.starter_policy import starter_unavailable


def _navigation():
    """Validate routine deep-link identity and origin before loading playlist context."""
    requested = request.args.get("schedule_id")
    if requested is not None and (
        not requested.isascii() or not requested.isdecimal() or len(requested) > 18 or int(requested) < 1
    ):
        abort(404)
    origin = request.args.get("origin", request.args.get("from", "playlist"))
    if origin not in ("playlist", "routines"):
        abort(404)
    return int(requested) if requested is not None else None, origin


def _body(schema):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, ({"success": False, "error_code": "invalid_request", "message": "Send a JSON object.",
                       "field_errors": [{"path": "body", "message": "Send a JSON object."}]}, 400)
    try:
        return schema.model_validate(data).model_dump(exclude_unset=True), None
    except ValidationError as error:
        fields = [{"path": ".".join(str(part) for part in item["loc"]), "message": item["msg"]}
                  for item in error.errors()]
        return None, ({"success": False, "error_code": "invalid_request",
                       "message": format_validation_error(error), "field_errors": fields}, 400)


def _starter_preview_input():
    if not is_playlist_id(request.view_args["playlist_id"]):
        return None, json_error("Choose a valid playlist.", 400)
    workspace = get_db_workspace()
    grant = starter_grant(workspace)
    if not starter_available(db.session, workspace.id, grant):
        return None, json_reply(starter_unavailable())
    return grant, None


@api_bp.get("/playlist/<playlist_id>/routines/starter-preview")
@no_store
@require_auth_and_db(parse_body=_starter_preview_input)
def routine_starter_preview(playlist_id, api=None, workspace=None, body=None):
    """Illustrate the shuffle on one current, owned playlist."""
    return json_reply(starter_preview(api, workspace, playlist_id, body))


@api_bp.route("/playlist/<playlist_id>/routines/context", methods=["GET"])
@no_store
@require_auth_and_db(on_preflight_error=context_preflight("routine_context"))
def routine_context(playlist_id, api=None, workspace=None):
    requested, origin = _navigation()
    payload, status, *headers = RoutineActivationService.context(api, workspace, playlist_id)
    if status < 400:
        if requested is not None and not any(row["schedule_id"] == requested for row in payload["routines"]):
            abort(404)
        payload = {**payload, "requested_schedule_id": requested, "origin": origin}
    return json_reply((payload, status, *headers))


@api_bp.route("/playlist/<playlist_id>/routines/review", methods=["POST"])
@no_store
@require_auth_and_db(
    on_preflight_error=context_preflight("routine_review"), parse_body=lambda: _body(RoutineReviewRequest),
)
def routine_review(playlist_id, api=None, workspace=None, body=None):
    return json_reply(RoutineActivationService.review(api, workspace, playlist_id, body))


@api_bp.route("/playlist/<playlist_id>/routines/activate", methods=["POST"])
@no_store
@require_auth_and_db(parse_body=lambda: _body(RoutineActivateRequest))
def routine_activate(playlist_id, api=None, workspace=None, body=None):
    return json_reply(RoutineActivationService.activate(api, workspace, playlist_id, body))


@api_bp.route("/routines/<int:schedule_id>/state", methods=["PUT"])
@no_store
@require_auth_and_db
def routine_state(schedule_id, api=None, workspace=None):
    body, error = _body(RoutineStateRequest)
    if error:
        return json_reply(error)
    return json_reply(RoutineActivationService.set_state(api, workspace, schedule_id, body))


@api_bp.get("/playlist/<playlist_id>/routines/activation-receipt")
@no_store
def routine_activation_receipt(playlist_id):
    """Read the original acceptance from local storage without Spotify preflight."""
    from shuffify import is_db_available

    if not is_db_available():
        return json_error("Database is unavailable.", 503)
    workspace = get_db_workspace(allow_paused=True)
    if workspace is None:
        return json_error("Please log in first.", 401)
    key = request.args.get("request_key", "")
    if not 1 <= len(key) <= 128 or len(playlist_id) > 255:
        return json_error("Use the original activation request key and playlist.", 400)
    return json_reply(RoutineActivationService.lookup_receipt(workspace, playlist_id, key))
