"""Public JSON waitlist endpoints."""

from flask import abort, current_app, jsonify, request
from sqlalchemy.exc import SQLAlchemyError

from shuffify.models.db import db
from shuffify.routes import api_bp, no_store
from shuffify.services import invitations, waitlist
from shuffify.services.blocking_incidents import BlockingIncident, report_blocking_incident

MAX_WAITLIST_BODY = 1024
INVITATION_COOKIE = "shuffify_invitation"
INVITATION_COOKIE_PATH = "/login"
INVITATION_COOKIE_AGE = 600


def invitation_cookie_options():
    return {
        "path": INVITATION_COOKIE_PATH,
        "httponly": True,
        "secure": current_app.config["SESSION_COOKIE_SECURE"],
        "samesite": "Strict",
    }


def public_json():
    """Require JSON and refuse cross-origin browser requests."""
    public_origin = current_app.config.get("PUBLIC_ORIGIN") or request.host_url
    origin = request.headers.get("Origin")
    if request.headers.get("Sec-Fetch-Site") == "cross-site" or (
        origin is not None and origin != public_origin.rstrip("/")
    ):
        abort(403)
    if request.mimetype != "application/json":
        abort(415)
    if request.content_length is not None and request.content_length > MAX_WAITLIST_BODY:
        abort(413)
    # For chunked input, a capped read can end on a complete JSON object.
    # Read one extra byte to distinguish that prefix from a whole body.
    request.max_content_length = MAX_WAITLIST_BODY + 1
    data = request.get_data(cache=False)
    if len(data) > MAX_WAITLIST_BODY:
        abort(413)
    try:
        body = current_app.json.loads(data)
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _unavailable(message):
    """Report a storage failure and answer 503."""
    db.session.rollback()
    current_app.logger.warning(message)
    report_blocking_incident(BlockingIncident.WAITLIST_UNAVAILABLE)
    abort(503)


@api_bp.get("/waitlist")
def waitlist_status():
    return jsonify(open=current_app.config["WAITLIST_ENABLED"])


@api_bp.post("/waitlist")
def join_waitlist():
    if not current_app.config["WAITLIST_ENABLED"]:
        abort(404)
    email = waitlist.normalize_email(public_json().get("email"))
    if email is None:
        return jsonify(accepted=False), 400
    with current_app.extensions["waitlist_global_limit"]:
        try:
            waitlist.join(email)
        except SQLAlchemyError:
            _unavailable("Waitlist insert failed")
    return jsonify(accepted=True), 202


@api_bp.post("/waitlist/claim")
@no_store
def claim_waitlist_invitation():
    if not current_app.config["WAITLIST_INVITATIONS_ENABLED"]:
        abort(404)
    token = public_json().get("token")
    try:
        valid = invitations.probe(token)
    except SQLAlchemyError:
        _unavailable("Invitation lookup failed")
    response = jsonify(accepted=valid)
    if valid:
        response.set_cookie(INVITATION_COOKIE, token, max_age=INVITATION_COOKIE_AGE, **invitation_cookie_options())
    else:
        response.delete_cookie(INVITATION_COOKIE, **invitation_cookie_options())
        response.status_code = 400
    return response
