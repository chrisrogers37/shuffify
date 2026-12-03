from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from urllib.parse import parse_qs, urlsplit

import pytest

from shuffify.models.db import InvitationEmailOutbox, User, WaitlistEntry, WaitlistInvitation, Workspace, db
from shuffify.services import google_oidc, invitations, waitlist
from shuffify.services.google_oidc import GoogleIdentity
from shuffify.services.user_service import GoogleInvitationRequired, UserService, UserServiceError
from tests.google_sign_in import unsigned_id_token
from tests.routes.test_spotify_app import postgres_app as postgres_app
from tests.routes.test_spotify_app import postgres_repository as postgres_repository

EMAIL = "person@example.com"
CLAIM = "/api/waitlist/claim"


@pytest.fixture
def invitations_enabled(app):
    app.config.update(WAITLIST_INVITATIONS_ENABLED=True, PUBLIC_ORIGIN="http://localhost")
    with app.app_context():
        waitlist.join(EMAIL)
        return db.session.scalar(db.select(WaitlistEntry.id))


def _cli(app, *args):
    return app.test_cli_runner().invoke(args=["waitlist", *args])


def _deliver(app):
    messages = []
    app.config["EMAIL_TRANSPORT"] = messages.append
    result = _cli(app, "dispatch")
    assert result.exit_code == 0, result.output
    assert len(messages) == 1
    url = next(line for line in messages[0].body.splitlines() if line.startswith("http"))
    assert urlsplit(url).path == "/invite"
    return parse_qs(urlsplit(url).fragment)["token"][0]


def _google_signup(app, monkeypatch, token, **claims):
    client = app.test_client()
    assert client.post(CLAIM, json={"token": token}).status_code == 200
    response = client.get("/login?legal_consent=1")
    state = parse_qs(urlsplit(response.location).query)["state"][0]
    monkeypatch.setattr(google_oidc, "exchange_code", lambda **_: unsigned_id_token(state, **claims))
    return client.get("/auth/google/callback", query_string={"code": "synthetic", "state": state})


def test_operator_admission_has_no_side_effects_until_opt_in_dispatch(app, invitations_enabled):
    entry_id = str(invitations_enabled)
    assert _cli(app, "admit", entry_id).exit_code == 0
    assert _cli(app, "admit", entry_id).exit_code == 1
    assert "active/pending" in _cli(app, "review").output
    assert "transport is disabled" in _cli(app, "dispatch").output
    first = _deliver(app)
    assert _cli(app, "resend", entry_id).exit_code == 0
    second = _deliver(app)
    assert first != second
    with app.test_client() as client:
        app.config["WTF_CSRF_ENABLED"] = True
        assert client.post(
            CLAIM, json={"token": second}, headers={"Origin": "https://elsewhere.test"}
        ).status_code == 403
        assert client.post(CLAIM, json={"token": first}).status_code == 400
        assert client.post(CLAIM, json={"token": second + "x"}).status_code == 400
        response = client.post(CLAIM, json={"token": second}, headers={"Origin": "http://localhost"})
        assert response.status_code == 200
        assert response.json == {"accepted": True, "success": True}
        assert response.headers["Cache-Control"] == "no-store"
    with app.app_context():
        assert {row.status for row in db.session.scalars(db.select(InvitationEmailOutbox))} == {"sent"}


def test_verified_google_signup_consumes_link_and_erasure_follows_consumed_user(
    app, invitations_enabled, monkeypatch
):
    assert _cli(app, "admit", str(invitations_enabled)).exit_code == 0
    token = _deliver(app)
    assert _google_signup(app, monkeypatch, token, email_verified=False).location == "/"
    assert _google_signup(app, monkeypatch, token, email="wrong@example.test").location == "/"
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(User)) == 0
    assert _google_signup(app, monkeypatch, token).location == "/"
    assert app.test_client().post(CLAIM, json={"token": token}).status_code == 400

    with app.app_context():
        person = db.session.scalars(db.select(User)).one()
        workspace = db.session.scalars(db.select(Workspace)).one()
        invitation = db.session.scalars(db.select(WaitlistInvitation)).one()
        assert workspace.user_id == invitation.consumed_user_id == person.id
        assert invitation.consumed_at is not None
        waitlist.join("changed@example.test")
        waitlist.join("keep@example.test")
        invitations.erase_waitlist_data(person.id, "changed@example.test")
        db.session.commit()
        assert db.session.scalars(db.select(WaitlistEntry.email)).all() == ["keep@example.test"]
        assert db.session.scalars(db.select(WaitlistInvitation)).all() == []
        assert db.session.scalars(db.select(InvitationEmailOutbox)).all() == []


def test_expired_and_ambiguous_delivery_do_not_retry_automatically(app, invitations_enabled, monkeypatch):
    with app.app_context():
        invitations.issue(invitations_enabled)
    attempted = []

    def uncertain(message):
        attempted.append(message.delivery_id)
        raise TimeoutError("synthetic receipt lost")

    app.config["EMAIL_TRANSPORT"] = uncertain
    assert "uncertain=1" in _cli(app, "dispatch").output
    assert "uncertain=0" in _cli(app, "dispatch").output
    assert len(attempted) == 1
    assert _cli(app, "resend", str(invitations_enabled)).exit_code == 0
    token = _deliver(app)
    after_expiry = invitations.now_utc() + timedelta(days=8)
    monkeypatch.setattr(invitations, "now_utc", lambda: after_expiry)
    assert app.test_client().post(CLAIM, json={"token": token}).status_code == 400


def test_signup_commit_failure_leaves_invitation_unconsumed(app, invitations_enabled, monkeypatch):
    assert _cli(app, "admit", str(invitations_enabled)).exit_code == 0
    token = _deliver(app)
    with app.app_context():
        identity = GoogleIdentity("test-sub", EMAIL, True, None, None)

        def fail_commit():
            raise RuntimeError("synthetic commit failure")

        with monkeypatch.context() as patched:
            patched.setattr(db.session, "commit", fail_commit)
            with pytest.raises(UserServiceError):
                UserService.sign_in_with_google(identity, invitation_token=token)
        assert db.session.scalar(db.select(db.func.count()).select_from(User)) == 0
        assert db.session.scalar(db.select(db.func.count()).select_from(Workspace)) == 0
        assert invitations.probe(token)
        assert UserService.sign_in_with_google(identity, invitation_token=token).is_new


@pytest.mark.integration
def test_postgres_parallel_claims_can_create_only_one_workspace(postgres_app):
    postgres_app.config.update(WAITLIST_INVITATIONS_ENABLED=True, PUBLIC_ORIGIN="http://localhost")
    with postgres_app.app_context():
        waitlist.join(EMAIL)
        invitations.issue(db.session.scalar(db.select(WaitlistEntry.id)))
    token = _deliver(postgres_app)
    simultaneous = Barrier(2)

    def sign_up(subject):
        with postgres_app.app_context():
            simultaneous.wait(timeout=10)
            try:
                identity = GoogleIdentity(subject, EMAIL, True, None, None)
                UserService.sign_in_with_google(identity, invitation_token=token)
            except GoogleInvitationRequired:
                return False
            return True

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(sign_up, "synthetic-first")
        second = pool.submit(sign_up, "synthetic-second")
        assert sorted([first.result(timeout=15), second.result(timeout=15)]) == [False, True]
    with postgres_app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(User)) == 1
        assert db.session.scalar(db.select(db.func.count()).select_from(Workspace)) == 1


def test_operator_notice_is_durable_and_deduplicated_without_enabling_invitations(app, client):
    from shuffify.models.db import WaitlistOperatorEmailOutbox

    app.config.update(WAITLIST_ENABLED=True, WAITLIST_OPERATOR_EMAIL=" Operator@example.test ")
    for email in [EMAIL, EMAIL.upper()]:
        assert client.post("/api/waitlist", json={"email": email}).status_code == 202
    assert "transport is disabled" in _cli(app, "dispatch").output
    with app.app_context():
        entry = db.session.scalars(db.select(WaitlistEntry)).one()
        notice = db.session.scalars(db.select(WaitlistOperatorEmailOutbox)).one()
        assert (notice.entry_id, notice.status, notice.recipient) == (entry.id, "pending", "operator@example.test")
    assert "operator/pending" in _cli(app, "review").output
    sent = []
    app.config["EMAIL_TRANSPORT"] = sent.append
    assert "sent=1" in _cli(app, "dispatch").output
    assert "sent=0" in _cli(app, "dispatch").output
    assert len(sent) == 1
    assert sent[0].recipient == "operator@example.test"
    assert EMAIL not in sent[0].body

    with app.app_context():
        invitations.erase_waitlist_data(999, EMAIL)
        db.session.commit()
        assert db.session.scalars(db.select(WaitlistOperatorEmailOutbox)).all() == []
