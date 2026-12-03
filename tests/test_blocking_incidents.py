"""Exercise P5 with anonymous requests and a synthetic outbox."""

import json
import logging
from unittest.mock import Mock

from flask import Flask

from shuffify.services.blocking_incidents import (
    BlockingIncident,
    register_blocking_incident_transport,
    register_blocking_incidents,
    report_blocking_incident,
)


class FakeRedis:
    def __init__(self):
        self.until = {}
        self.now = 0

    def set(self, key, value, *, nx, ex):
        assert nx is True
        assert value == b"1"
        if self.until.get(key, 0) > self.now:
            return None
        self.until[key] = self.now + ex
        return True


def incident_app(redis, enqueue, *, enabled=True):
    app = Flask(__name__)
    app.config["BLOCKING_INCIDENT_ALERTS_ENABLED"] = enabled
    register_blocking_incidents(app, redis)
    register_blocking_incident_transport(app, enqueue)

    @app.get("/public/<private>")
    def public(private):
        return "", 503

    @app.get("/sign-in")
    def sign_in():
        report_blocking_incident(BlockingIncident.SIGN_IN_UNAVAILABLE)
        return "", 503

    return app


def events(caplog):
    return [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "shuffify.services.blocking_incidents"
    ]


def test_anonymous_first_blocker_is_safe_and_shared(caplog):
    caplog.set_level(logging.INFO)
    redis = FakeRedis()
    enqueue = Mock()
    first = incident_app(redis, enqueue)
    other = incident_app(redis, enqueue)

    for app in (first, other):
        response = app.test_client().get(
            "/public/private@example.test?token=secret", headers={"Authorization": "Bearer secret"}
        )
        assert response.status_code == 503

    event = {"event": "blocking_incident", "incident_code": "server_failure"}
    enqueue.assert_called_once_with(event)
    assert events(caplog) == [{**event, "alert_outcome": "observed"}]
    assert redis.until == {"shuffify:incident:v1:server_failure": 900}

    redis.now = 900
    assert other.test_client().get("/public/another").status_code == 503
    assert enqueue.call_count == 2


def test_disabled_signal_logs_locally_without_io(caplog):
    caplog.set_level(logging.INFO)
    redis, enqueue = Mock(), Mock()
    app = incident_app(redis, enqueue, enabled=False)
    with app.app_context():
        report_blocking_incident("private@example.test")
        report_blocking_incident(BlockingIncident.WAITLIST_UNAVAILABLE)
        report_blocking_incident(BlockingIncident.WAITLIST_UNAVAILABLE)

    redis.set.assert_not_called()
    enqueue.assert_not_called()
    assert events(caplog) == [{
        "event": "blocking_incident",
        "incident_code": "waitlist_unavailable",
        "alert_outcome": "observed",
    }]


def test_explicit_incident_replaces_generic_fallback():
    enqueue = Mock()
    client = incident_app(FakeRedis(), enqueue).test_client()
    assert client.get("/sign-in").status_code == 503
    assert client.get("/sign-in").status_code == 503
    assert client.get("/missing").status_code == 404
    enqueue.assert_called_once_with({
        "event": "blocking_incident", "incident_code": "sign_in_unavailable"
    })


def test_enqueue_failure_keeps_claim_and_preserves_response(caplog):
    caplog.set_level(logging.INFO)
    enqueue = Mock(side_effect=RuntimeError("operator@example.test secret"))
    client = incident_app(FakeRedis(), enqueue).test_client()
    for _ in range(2):
        assert client.get("/public/private").status_code == 503
    assert enqueue.call_count == 1
    assert [event["alert_outcome"] for event in events(caplog)] == ["observed", "enqueue_failed"]
    assert "operator@example.test" not in caplog.text
    assert "secret" not in caplog.text


def test_dedupe_failure_suppresses_enqueue_and_preserves_response(caplog):
    caplog.set_level(logging.INFO)
    redis = Mock()
    redis.set.side_effect = RuntimeError("redis://private")
    enqueue = Mock()
    client = incident_app(redis, enqueue).test_client()
    for _ in range(2):
        assert client.get("/public/private").status_code == 503
    enqueue.assert_not_called()
    assert events(caplog) == [{
        "event": "blocking_incident",
        "incident_code": "server_failure",
        "alert_outcome": "dedupe_unavailable",
    }]
    assert "redis://private" not in caplog.text


def test_app_factory_observes_normalized_public_api_failure(app, caplog):
    caplog.set_level(logging.INFO)
    app.add_url_rule("/api/public/<private>", view_func=lambda private: "unexpected body")
    response = app.test_client().get("/api/public/private@example.test")
    assert response.status_code == 500
    assert response.json["success"] is False
    assert events(caplog) == [{
        "event": "blocking_incident",
        "incident_code": "server_failure",
        "alert_outcome": "observed",
    }]


def test_enabled_without_adapter_records_safe_failure(caplog):
    caplog.set_level(logging.INFO)
    app = Flask(__name__)
    app.config["BLOCKING_INCIDENT_ALERTS_ENABLED"] = True
    register_blocking_incidents(app, FakeRedis())
    with app.app_context():
        report_blocking_incident(BlockingIncident.OPERATION_OUTCOME_UNKNOWN)

    assert [event["alert_outcome"] for event in events(caplog)] == [
        "observed", "transport_unavailable"
    ]
