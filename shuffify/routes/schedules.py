"""
Routine management: exact deletion, execution and history JSON endpoints.
"""

import logging

from flask import (
    jsonify,
    request,
)

from shuffify.enums import ActivityType
from shuffify.routes import (
    api_bp,
    context_preflight,
    json_reply,
    json_success,
    log_activity,
    no_store,
    require_auth_and_db,
    require_session_and_db,
)
from shuffify.routes.proof_scope import proof_read_scope_changed, proof_read_scope_error
from shuffify.routes.routine_queue import admit_schedule
from shuffify.services.api_response import busy_error
from shuffify.services.live_executor_context_service import (
    LiveExecutorContextService,
)
from shuffify.services.live_operation_service import (
    error_status,
    normalized_operation,
    preflight_error_code,
    rejected_result,
)
from shuffify.services.live_review_bindings import (
    DIGEST,
    ReviewBindingError,
    invalid_binding_result,
    request_binding,
    review_message,
)
from shuffify.services.live_review_context import context_unavailable
from shuffify.services.scheduler_service import (
    ScheduleBusyError,
    SchedulerService,
)

logger = logging.getLogger(__name__)


@api_bp.route("/schedules/latest-results", methods=["GET"])
@no_store
@require_auth_and_db
def latest_schedule_results(api=None, workspace=None):
    """Read each owned routine's latest execution in one bounded batch."""
    if proof_read_scope_changed(workspace):
        return proof_read_scope_error()
    return json_success(
        "Latest routine results loaded",
        results=SchedulerService.get_latest_executions(workspace.id, request.args.get("playlist_id")),
    )


@api_bp.route(
    "/schedules/<int:schedule_id>", methods=["DELETE"]
)
@require_auth_and_db
def delete_schedule(
    schedule_id, api=None, workspace=None
):
    """Delete a schedule."""
    # Worker refresh removes the memory registration after the DB delete commits,
    # so a failed delete can't orphan a live job.
    try:
        SchedulerService.delete_schedule(
            schedule_id, workspace.id
        )
    except ScheduleBusyError as error:
        return json_reply(busy_error(str(error)))

    logger.info(f"Deleted schedule {schedule_id}")

    log_activity(
        workspace_id=workspace.id,
        activity_type=ActivityType.SCHEDULE_DELETE,
        description=(
            f"Deleted schedule {schedule_id}"
        ),
        metadata={"schedule_id": schedule_id},
    )

    return json_success("Schedule deleted successfully.")


def _run_result_response(result, *, message=None):
    """Keep the legacy result envelope and one common operation payload.

    An incomplete run keeps ``message``, else a reviewed rejection's own copy,
    else the generic copy for its outcome.
    """
    payload = {key: value for key, value in result.items()
               if key not in {"operation", "http_status", "message", "error"}}
    operation = normalized_operation(result, "schedule")
    if operation.get("aggregate_status") == "complete":
        tracks = payload.get("tracks_total")
        message = (
            f"Executed successfully — {tracks} tracks processed."
            if tracks else "Executed but no tracks were processed."
        )
        return json_success(message, result=payload, operation=operation)
    message = message or review_message(result) or (
        "This run could not be verified. Review the playlist results "
        "before running it again."
        if operation.get("aggregate_status") == "unknown"
        else "This run did not finish. Review the playlist results "
             "before running it again."
    )
    return jsonify({
        "success": False, "category": "error", "message": message,
        "error": message,
        "result": payload, "operation": operation,
    }), error_status(result)


def _run_preflight_error(message, status_code):
    return _run_result_response(
        rejected_result(
            "schedule", error_code=preflight_error_code(status_code),
            http_status=status_code,
        ),
        message=message,
    )


@api_bp.route(
    "/schedules/<int:schedule_id>/run", methods=["POST"]
)
@require_session_and_db(on_preflight_error=_run_preflight_error)
def run_schedule_now(schedule_id, api=None, workspace=None):
    """Accept one owned routine without authenticating or calling Spotify."""
    # An optional reviewed binding; a malformed one is refused before any read.
    try:
        binding = request_binding(request, "schedule")
        body = request.get_json(silent=True)
        starter_scope = None
        if "starter_session_scope" in request.args or "starter_session_scope" in request.form:
            raise ReviewBindingError("Starter scope outside the request body")
        if isinstance(body, dict) and "starter_session_scope" in body:
            starter_scope = body["starter_session_scope"]
            if binding is None or not isinstance(starter_scope, str) or not DIGEST.fullmatch(starter_scope):
                raise ReviewBindingError("Invalid starter scope")
    except ReviewBindingError:
        return _run_result_response(invalid_binding_result("schedule"))
    return admit_schedule(
        workspace, schedule_id, reviewed=binding, starter_scope=starter_scope, on_rejection=_run_preflight_error,
    )


@api_bp.route(
    "/schedules/<int:schedule_id>/run-context", methods=["GET"]
)
@no_store
@require_auth_and_db(on_preflight_error=context_preflight("schedule"))
def run_schedule_context(schedule_id, api=None, workspace=None):
    """Read-only review of running one owned routine now; changes nothing."""
    if proof_read_scope_changed(workspace):
        return proof_read_scope_error()
    try:
        reply = LiveExecutorContextService(api).schedule(schedule_id, workspace)
    except Exception:
        logger.exception("Routine review unavailable for %s", schedule_id)
        reply = context_unavailable("schedule")
    return json_reply(reply)


@api_bp.route("/schedules/<int:schedule_id>/history")
@no_store
@require_auth_and_db
def schedule_history(
    schedule_id, api=None, workspace=None
):
    """Get execution history for a schedule."""
    if proof_read_scope_changed(workspace):
        return proof_read_scope_error()
    history = SchedulerService.get_execution_history(
        schedule_id, workspace.id, limit=10
    )

    return jsonify({"success": True, "history": history})
