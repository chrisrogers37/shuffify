"""Privacy-safe operator signals for user-blocking failures."""

import json
import logging
from enum import Enum
from threading import Lock
from time import monotonic

from flask import current_app, has_app_context, has_request_context, request


logger = logging.getLogger(__name__)
_EXTENSION = "blocking_incidents"
_WINDOW_SECONDS = 900
_REQUEST_REPORTED = "shuffify.blocking_incident_reported"


class BlockingIncident(str, Enum):
    SERVER_FAILURE = "server_failure"
    SIGN_IN_UNAVAILABLE = "sign_in_unavailable"
    WAITLIST_UNAVAILABLE = "waitlist_unavailable"
    SPOTIFY_UNAVAILABLE = "spotify_unavailable"
    OPERATION_UNAVAILABLE = "operation_unavailable"
    OPERATION_OUTCOME_UNKNOWN = "operation_outcome_unknown"


class _Reporter:
    def __init__(self, redis_client):
        self.redis = redis_client
        self.local_until = {}
        self.lock = Lock()
        self.enqueue = None

    def first_local(self, incident):
        with self.lock:
            now = monotonic()
            if now < self.local_until.get(incident, 0):
                return False
            self.local_until[incident] = now + _WINDOW_SECONDS
            return True

    def report(self, incident, enabled):
        event = {"event": "blocking_incident", "incident_code": incident.value}
        if not enabled:
            if self.first_local(incident):
                _log(event)
            return

        try:
            if self.redis is None:
                raise RuntimeError("Shared incident dedupe unavailable")
            claimed = self.redis.set(
                f"shuffify:incident:v1:{incident.value}", b"1", nx=True, ex=_WINDOW_SECONDS
            )
        except Exception:
            if self.first_local(incident):
                _log(event, "dedupe_unavailable")
            return

        if not claimed:
            return
        _log(event)
        try:
            if self.enqueue is None:
                _log(event, "transport_unavailable")
                return
            self.enqueue(event.copy())
        except Exception:
            # Keep the claim. A failed enqueue may already have committed.
            _log(event, "enqueue_failed")


def _log(event, outcome="observed"):
    logger.info(json.dumps({**event, "alert_outcome": outcome}))


def register_blocking_incidents(app, redis_client):
    app.extensions[_EXTENSION] = _Reporter(redis_client)
    app.after_request(_report_server_failure)


def register_blocking_incident_transport(app, enqueue):
    """Register the existing outbox adapter that queues a sanitized incident."""
    app.extensions[_EXTENSION].enqueue = enqueue


def report_blocking_incident(incident: BlockingIncident) -> None:
    """Record a known blocker from a request or worker with an app context."""
    if type(incident) is not BlockingIncident or not has_app_context():
        return
    reporter = current_app.extensions.get(_EXTENSION)
    if reporter is None:
        return
    if has_request_context():
        request.environ[_REQUEST_REPORTED] = True
    reporter.report(incident, current_app.config.get("BLOCKING_INCIDENT_ALERTS_ENABLED", False))


def _report_server_failure(response):
    if 500 <= response.status_code < 600 and not request.environ.get(_REQUEST_REPORTED):
        report_blocking_incident(BlockingIncident.SERVER_FAILURE)
    return response
