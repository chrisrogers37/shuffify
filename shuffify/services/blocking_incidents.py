"""Privacy-safe operator signals for user-blocking failures."""

import json
import logging
from datetime import datetime, timedelta, timezone
from enum import Enum
from threading import Lock
from time import monotonic

from flask import current_app, has_app_context, has_request_context, request
from sqlalchemy import create_engine, delete, func, or_, select, text
from sqlalchemy.orm import Session

from shuffify.models.db import BlockingIncidentAlert, db
from shuffify.services.base import begin_sqlite_write

logger = logging.getLogger(__name__)
_EXTENSION = "blocking_incidents"
_DATABASE_WAIT_SECONDS = 2
_WINDOW_SECONDS = 900
ALERT_RETENTION = timedelta(days=30)
_PRUNE_LIMIT = 100
_REQUEST_INCIDENT = "shuffify.blocking_incident"


class BlockingIncident(str, Enum):
    SERVER_FAILURE = "server_failure"
    SIGN_IN_UNAVAILABLE = "sign_in_unavailable"
    WAITLIST_UNAVAILABLE = "waitlist_unavailable"
    SPOTIFY_UNAVAILABLE = "spotify_unavailable"
    OPERATION_UNAVAILABLE = "operation_unavailable"
    OPERATION_OUTCOME_UNKNOWN = "operation_outcome_unknown"


class _Reporter:
    def __init__(self):
        self.local_until = {}
        self.lock = Lock()
        self.postgres_engine = None

    def enqueue_engine(self):
        engine = db.engine
        if engine.dialect.name != "postgresql":
            return engine
        with self.lock:
            if self.postgres_engine is None:
                # Request teardown may still hold the last slot in the application pool.
                # One separate connection bounds concurrent alert work per process.
                options = current_app.config.get("SQLALCHEMY_ENGINE_OPTIONS", {})
                self.postgres_engine = create_engine(
                    engine.url, pool_size=1, max_overflow=0, pool_timeout=_DATABASE_WAIT_SECONDS,
                    pool_recycle=options.get("pool_recycle", -1), hide_parameters=True,
                    execution_options=engine.get_execution_options(),
                    connect_args={**options.get("connect_args", {}), "connect_timeout": _DATABASE_WAIT_SECONDS},
                )
            return self.postgres_engine

    def log_once(self, incident, outcome):
        with self.lock:
            now = monotonic()
            key = incident, outcome
            if now < self.local_until.get(key, 0):
                return
            self.local_until[key] = now + _WINDOW_SECONDS
        log_incident(incident, outcome)

    def report(self, incident, *, request_finished=False):
        if not current_app.config.get("BLOCKING_INCIDENT_ALERTS_ENABLED"):
            self.log_once(incident, "observed")
            return

        try:
            if request_finished and db.engine.dialect.name == "sqlite":
                # Finish Flask's scoped DB work before opening the alert transaction.
                # File SQLite allows one writer. In-memory SQLite shares the connection.
                db.session.remove()
            if _enqueue(incident, self.enqueue_engine()):
                log_incident(incident, "queued")
        except Exception:
            # A failed or uncertain commit never changes the caller's outcome.
            # The next report checks durable state before making another intent.
            self.log_once(incident, "enqueue_failed")


def _enqueue(incident, engine):
    postgres = engine.dialect.name == "postgresql"
    with Session(engine) as storage, storage.begin():
        if postgres:
            # Local to this transaction, so a pooled connection keeps neither setting.
            storage.execute(
                text("SELECT set_config('lock_timeout', :wait, true), set_config('statement_timeout', :wait, true)"),
                {"wait": f"{_DATABASE_WAIT_SECONDS}s"},
            )
            storage.execute(
                text("SELECT pg_advisory_xact_lock(12305, hashtext(:code))"),
                {"code": incident.value},
            )
        else:
            begin_sqlite_write(storage)
        now = alert_queue_time(storage)
        recent = storage.scalar(select(BlockingIncidentAlert.id).where(
            BlockingIncidentAlert.incident_code == incident.value,
            BlockingIncidentAlert.created_at > now - ALERT_RETENTION,
            or_(
                BlockingIncidentAlert.state == "pending",
                BlockingIncidentAlert.created_at > now - timedelta(seconds=_WINDOW_SECONDS),
            ),
        ).limit(1))
        if recent is not None:
            return False
        prune_expired_alerts(storage, now)
        storage.add(BlockingIncidentAlert(
            incident_code=incident.value, created_at=now, state="pending",
        ))
    return True


def alert_queue_time(storage):
    if storage.get_bind().dialect.name == "postgresql":
        return storage.scalar(select(func.clock_timestamp()))
    return datetime.now(timezone.utc)


def prune_expired_alerts(storage, now):
    """Delete a bounded page of expired intents, including unconfirmed receipts."""
    expired = select(BlockingIncidentAlert.id).where(
        BlockingIncidentAlert.created_at <= now - ALERT_RETENTION,
    ).order_by(BlockingIncidentAlert.id).limit(_PRUNE_LIMIT)
    if storage.get_bind().dialect.name == "postgresql":
        expired = expired.with_for_update(skip_locked=True)
    storage.execute(delete(BlockingIncidentAlert).where(
        BlockingIncidentAlert.id.in_(expired),
    ).execution_options(synchronize_session=False))


def log_incident(incident, outcome, *, alert_id=None):
    """Log a fixed incident code and outcome with optional queue row ID."""
    event = {"event": "blocking_incident", "incident_code": incident.value, "alert_outcome": outcome}
    if alert_id is not None:
        event["alert_id"] = alert_id
    logger.info(json.dumps(event))


def register_blocking_incidents(app):
    app.extensions[_EXTENSION] = _Reporter()
    app.after_request(_record_server_failure)
    app.teardown_request(_report_request_incident)


def report_blocking_incident(incident: BlockingIncident) -> None:
    """Record a known blocker from a request or worker with an app context."""
    if type(incident) is not BlockingIncident or not has_app_context():
        return
    reporter = current_app.extensions.get(_EXTENSION)
    if reporter is None:
        return
    if has_request_context():
        request.environ.setdefault(_REQUEST_INCIDENT, incident)
    else:
        reporter.report(incident)


def _record_server_failure(response):
    if 500 <= response.status_code < 600:
        report_blocking_incident(BlockingIncident.SERVER_FAILURE)
    return response


def _report_request_incident(error):
    incident = request.environ.pop(_REQUEST_INCIDENT, None)
    if incident is None and error is not None:
        incident = BlockingIncident.SERVER_FAILURE
    if incident is not None:
        current_app.extensions[_EXTENSION].report(incident, request_finished=True)
