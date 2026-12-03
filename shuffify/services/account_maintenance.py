"""Run account housekeeping independently of browser sessions and routine schedules."""

import logging
import threading
from contextlib import contextmanager

from flask import current_app

from shuffify.models.db import db
from shuffify.services.blocking_incidents import BlockingIncident, report_blocking_incident
from shuffify.services.grant_probe import probe_one

logger = logging.getLogger(__name__)
TICK_SECONDS = 30


def _run_task(callback):
    try:
        return callback()
    except Exception as exc:
        db.session.rollback()
        # Provider and SQL exception messages can contain personal information.
        logger.warning("Account maintenance step failed (%s)", type(exc).__name__)
        report_blocking_incident(BlockingIncident.SERVER_FAILURE)


def advance(closure_cursor=0):
    from shuffify.services.account_closure import maintain_page
    from shuffify.services.incident_email import drain_incident_alerts
    from shuffify.services.invitations import dispatch

    result = _run_task(lambda: maintain_page(db.session, after_id=closure_cursor, limit=25))
    _run_task(probe_one)
    config = current_app.config
    if config.get("EMAIL_TRANSPORT_BACKEND") != "disabled" or callable(config.get("EMAIL_TRANSPORT")):
        _run_task(lambda: dispatch(limit=5))
        if config.get("BLOCKING_INCIDENT_ALERTS_ENABLED"):
            _run_task(lambda: drain_incident_alerts(limit=5))
    return (result.get("next_after_id") or 0) if result else closure_cursor


@contextmanager
def account_maintenance(app):
    stop = threading.Event()

    def run():
        cursor = 0
        while not stop.is_set():
            with app.app_context():
                cursor = advance(cursor)
            stop.wait(TICK_SECONDS)

    thread = threading.Thread(target=run, name="account-maintenance", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=20)
