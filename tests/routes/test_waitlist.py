from shuffify.models.db import WaitlistEntry, db


def test_waitlist_flag_and_duplicate_acknowledgement(app, client):
    app.config["WAITLIST_ENABLED"] = False
    assert client.post("/api/waitlist", json={"email": "a@example.test"}).status_code == 404
    app.config["WAITLIST_ENABLED"] = True
    app.config["WTF_CSRF_ENABLED"] = True

    first = client.post("/api/waitlist", json={"email": " A@Example.Test "})
    second = client.post("/api/waitlist", json={"email": "a@example.test"})
    assert first.status_code == second.status_code == 202
    assert first.json == second.json == {"accepted": True, "success": True}
    with app.app_context():
        assert [entry.email for entry in db.session.scalars(db.select(WaitlistEntry))] == ["a@example.test"]
    review = app.test_cli_runner().invoke(args=["waitlist", "review"])
    assert review.exit_code == 0
    assert "a@example.test" in review.output


def test_waitlist_rejects_invalid_payloads_before_storage(app, client):
    app.config["WAITLIST_ENABLED"] = True

    assert client.post("/api/waitlist", json={"email": "a..b@example.test"}).status_code == 400
    assert client.post("/api/waitlist", json={"email": "a\ud800@example.test"}).status_code == 400
    assert client.post("/api/waitlist", data={"email": "a@example.test"}).status_code == 415
    assert client.post("/api/waitlist", json={"email": "a" * 1024}).status_code == 413
    assert client.post(
        "/api/waitlist", json={"email": "a@example.test"}, headers={"Origin": "https://elsewhere.test"}
    ).status_code == 403
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count()).select_from(WaitlistEntry)) == 0


def test_waitlist_rate_limits_duplicate_submissions(app, client):
    app.config["WAITLIST_ENABLED"] = True
    for _ in range(5):
        assert client.post("/api/waitlist", json={"email": "a@example.test"}).status_code == 202
    assert client.post("/api/waitlist", json={"email": "a@example.test"}).status_code == 429
