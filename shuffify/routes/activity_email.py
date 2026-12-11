"""Owner Settings controls for Activity email; reads never confirm an address."""

from flask import current_app, jsonify, request, session
from sqlalchemy.exc import SQLAlchemyError

from shuffify.models.activity_email import ActivityEmailRecipient
from shuffify.models.db import db
from shuffify.routes import api_bp, get_db_workspace, json_error, no_store
from shuffify.services import account_closure
from shuffify.services import activity_email as consent
from shuffify.services.base import begin_sqlite_write


def _lock_owner(workspace):
    if db.session.get_bind().dialect.name == "sqlite":
        begin_sqlite_write(db.session)
    owner = account_closure.lock_account(db.session, workspace.user_id)
    lifecycle = account_closure.lifecycle_for(db.session, workspace.user_id)
    session_epoch = session.get(account_closure.SESSION_EPOCH_KEY)
    if not owner or not owner.is_active or session_epoch != account_closure.epoch_of(lifecycle):
        raise consent.ConsentError("This account cannot change Activity email settings.", 409)


@api_bp.route("/activity/email", methods=["GET", "POST"])
@no_store
def activity_email_settings():
    workspace = get_db_workspace()
    if workspace is None:
        return json_error("Please sign in to an active account.", 401)
    if not current_app.config["ACTIVITY_FEED_ENABLED"]:
        return json_error("Activity email settings are unavailable.", 404)
    transport = consent.transport_for_owner(current_app.config)
    if request.method == "POST":
        payload = request.get_json(silent=True)
        requested_workspace = payload.get("workspace_id") if isinstance(payload, dict) else None
        if type(requested_workspace) is not int or requested_workspace != workspace.id:
            return json_error("Reload Settings for the current workspace.", 409)
        try:
            _lock_owner(workspace)
            now = account_closure.utcnow()
            action = payload.get("action")
            if action == "preference":
                consent.set_preference(db.session, workspace.id, payload.get("type"), payload.get("enabled"), now)
            elif action == "replace":
                if transport is None:
                    raise consent.ConsentError("Verification email is currently unavailable.", 503)
                version, message = consent.request_replacement(db.session, workspace.id, payload.get("address"), now)
                # Persist the pause and issuance limit even if provider acceptance is unknown.
                db.session.commit()
                _lock_owner(workspace)
                row = db.session.get(ActivityEmailRecipient, workspace.id, populate_existing=True)
                if not row or row.version != version or row.pending != message.recipient:
                    raise consent.ConsentError("This verification request is no longer current.", 409)
                try:
                    transport(message)
                except Exception:
                    raise consent.ConsentError("Verification delivery is uncertain. Check your inbox.", 503) from None
            else:
                consent.change_recipient(db.session, workspace.id, action, payload.get("token"), now)
            db.session.commit()
        except consent.ConsentError as error:
            db.session.rollback()
            return json_error(str(error), error.status)
        except SQLAlchemyError:
            db.session.rollback()
            return json_error("The change could not be confirmed. Reload Settings.", 503)
    return jsonify(consent.settings(db.session, workspace, transport is not None))
