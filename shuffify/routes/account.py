"""Google-session account lifecycle endpoints."""

from flask import jsonify, session

from shuffify.models.db import db
from shuffify.routes import api_bp, get_db_workspace, json_error, no_store
from shuffify.services import account_closure


@api_bp.get("/account/status")
@no_store
def account_status():
    workspace = get_db_workspace(allow_paused=True)
    if workspace is None:
        return json_error("Please sign in with Google.", 401)
    lifecycle = account_closure.lifecycle_for(db.session, workspace.user_id)
    return jsonify(account_closure.status(db.session, workspace, lifecycle))


def _change(change):
    workspace = get_db_workspace(allow_paused=True)
    if workspace is None:
        return json_error("Please sign in with Google.", 401)
    key = account_closure.SESSION_EPOCH_KEY
    try:
        lifecycle = change(db.session, workspace.user_id, session.get(key))
        epoch = lifecycle.session_epoch if lifecycle else None
        db.session.commit()
    except account_closure.AccountConflict:
        db.session.rollback()
        return json_error("The account cannot make this change in its current state.", 409)
    if epoch is not None:
        session[key] = epoch
    session.pop("spotify_token", None)
    session.pop("google_state", None)
    return jsonify(account_closure.status(db.session, workspace, lifecycle))


@api_bp.post("/account/close")
@no_store
def close_account():
    return _change(account_closure.request_close)


@api_bp.post("/account/restore")
@no_store
def restore_account():
    return _change(account_closure.restore)
