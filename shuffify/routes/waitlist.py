"""Public JSON waitlist endpoints."""

from flask import abort, current_app, jsonify, request, session
from sqlalchemy.exc import SQLAlchemyError

from shuffify.models.db import db
from shuffify.routes import api_bp
from shuffify.services import invitations, waitlist
from shuffify.services.blocking_incidents import BlockingIncident, report_blocking_incident

MAX_WAITLIST_BODY = 1024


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
    request.max_content_length = MAX_WAITLIST_BODY
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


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
            db.session.rollback()
            current_app.logger.warning("Waitlist insert failed")
            report_blocking_incident(BlockingIncident.WAITLIST_UNAVAILABLE)
            abort(503)
    return jsonify(accepted=True), 202


@api_bp.post("/waitlist/claim")
def claim_waitlist_invitation():
    if not current_app.config["WAITLIST_INVITATIONS_ENABLED"]:
        abort(404)
    token = public_json().get("token")
    try:
        valid = invitations.probe(token)
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.warning("Invitation lookup failed")
        report_blocking_incident(BlockingIncident.WAITLIST_UNAVAILABLE)
        abort(503)
    if not valid:
        session.pop("pending_invitation_token", None)
        return jsonify(accepted=False), 400, {"Cache-Control": "no-store"}
    session["pending_invitation_token"] = token
    return jsonify(accepted=True), 200, {"Cache-Control": "no-store"}
