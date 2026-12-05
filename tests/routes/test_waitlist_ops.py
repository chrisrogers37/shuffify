from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from shuffify.models.db import InvitationEmailOutbox, WaitlistEntry, db
from shuffify.services import email_delivery, invitations, waitlist_telegram
from tests.workspaces import saved_workspace, session_values


def test_operator_can_review_and_queue_once(app, client):
    app.config.update(WAITLIST_ENABLED=True, WAITLIST_INVITATIONS_ENABLED=True)
    uri = "/api/ops/waitlist"
    assert client.post("/api/waitlist", json={"email": "listener@example.test"}).status_code == 202
    assert client.get(uri).status_code == 401
    with app.app_context():
        workspace = saved_workspace()
        subject, identity = workspace.user.google_sub, session_values(workspace)
        entry_id = db.session.scalar(db.select(WaitlistEntry.id))
    with client.session_transaction() as sess:
        sess.update(identity)
    action = f"{uri}/{entry_id}/admit"
    assert client.post(action).status_code == 403
    app.config.update(WAITLIST_OPERATOR_SUBJECTS={subject})
    page = client.get(uri)
    assert page.headers["Cache-Control"] == "no-store"
    assert page.json["entries"][0]["state"] == "waiting"
    assert client.post(action).status_code == 200
    assert client.post(action).status_code == 409
    assert client.get(uri).json["entries"][0]["delivery"] == "pending"


def test_telegram_operator_only_and_duplicate_safe(app, client, monkeypatch):
    config = dict(WAITLIST_ENABLED=True, WAITLIST_INVITATIONS_ENABLED=True, WAITLIST_TELEGRAM_BOT_TOKEN="test",
                  WAITLIST_TELEGRAM_OPERATOR_ID="42", WAITLIST_TELEGRAM_WEBHOOK_SECRET="secret")
    app.config.update(config)
    notify, answer = Mock(), Mock()
    monkeypatch.setattr(waitlist_telegram, "notify", notify)
    monkeypatch.setattr(waitlist_telegram, "answer", answer)
    for _ in range(2):
        assert client.post("/api/waitlist", json={"email": "listener@example.test"}).status_code == 202
    notify.assert_called_once()
    entry = notify.call_args.args[1]
    callback = {"id": "cb", "from": {"id": 42}, "message": {"chat": {"type": "group", "id": 42}},
                "data": f"raccoon-admit:{entry}"}
    headers = {"X-Telegram-Bot-Api-Secret-Token": "secret"}
    uri = "/api/ops/telegram/waitlist"
    body = {"callback_query": callback}
    assert client.post(uri, json=body).status_code == 403
    assert client.post(uri, headers=headers, json=body).status_code == 403
    callback["message"]["chat"]["type"] = "private"
    callback["from"]["id"] = 43
    assert client.post(uri, headers=headers, json=body).status_code == 403
    callback["from"]["id"] = 42
    for _ in range(2):
        assert client.post(uri, headers=headers, json=body).status_code == 200
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(InvitationEmailOutbox)) == 1


@pytest.mark.parametrize("status,receipt,expected", [(200, {"id": "msg"}, "sent"), (200, {}, "uncertain"),
                                                     (429, {}, "uncertain"), (307, {}, "uncertain")])
def test_resend_records_only_acknowledged_delivery(app, client, monkeypatch, status, receipt, expected):
    app.config.update(WAITLIST_ENABLED=True, WAITLIST_INVITATIONS_ENABLED=True, EMAIL_TRANSPORT_BACKEND="resend",
                      EMAIL_FROM="invites@mail.example.test", RESEND_API_KEY="fake", PUBLIC_ORIGIN="https://example.test")
    client.post("/api/waitlist", json={"email": "test@example.test"})
    send = Mock(return_value=SimpleNamespace(status_code=status, json=lambda: receipt))
    monkeypatch.setattr(email_delivery.requests, "post", send)
    with app.app_context():
        invite_id = invitations.issue(db.session.scalar(db.select(WaitlistEntry.id)))
        assert invitations.dispatch(1)[expected] == 1
        assert db.session.get(InvitationEmailOutbox, invite_id).status == expected
    opts = send.call_args.kwargs
    assert opts["headers"]["Idempotency-Key"] == f"raccoon-invite-{invite_id}"
    assert opts["json"]["to"] == ["test@example.test"]
    assert opts["allow_redirects"] is False
