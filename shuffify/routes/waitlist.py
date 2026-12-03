"""Public JSON waitlist endpoints."""

from flask import abort, current_app, jsonify, request
from sqlalchemy.exc import SQLAlchemyError

from shuffify.models.db import db
from shuffify.routes import api_bp
from shuffify.services import waitlist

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
            abort(503)
    return jsonify(accepted=True), 202
