"""Dispatch durable operator alerts through the shared email adapter."""

from flask import current_app
from sqlalchemy import select
from sqlalchemy.orm import Session

from shuffify.models.db import BlockingIncidentAlert, db
from shuffify.services.base import begin_sqlite_write
from shuffify.services.blocking_incidents import BlockingIncident, log_incident
from shuffify.services.email_delivery import EmailMessage, get_email_transport
from shuffify.services.waitlist import normalize_email


def drain_incident_alerts(limit):
    """Try a bounded number of pending alerts and return counts by outcome."""
    counts = {"sent": 0, "unknown": 0}
    if not current_app.config.get("BLOCKING_INCIDENT_ALERTS_ENABLED"):
        return counts
    recipient = normalize_email(current_app.config.get("BLOCKING_INCIDENT_OPERATOR_EMAIL"))
    if not recipient:
        return counts
    transport = get_email_transport()
    if transport is None:
        return counts

    for _ in range(limit):
        claimed = _claim()
        if claimed is None:
            break
        alert_id, incident = claimed
        message = EmailMessage(
            recipient=recipient,
            subject="Raccoon blocking incident",
            body=f"Raccoon recorded a blocking incident: {incident.value}.",
            delivery_id=f"blocking-incident-{alert_id}",
        )
        try:
            transport(message)
            with Session(db.engine) as storage, storage.begin():
                storage.get(BlockingIncidentAlert, alert_id).state = "sent"
        except Exception:
            # The durable claim is already unknown. Never automatically replay
            # it, including when the provider accepted but the receipt write failed.
            counts["unknown"] += 1
            log_incident(incident, "delivery_unconfirmed")
        else:
            counts["sent"] += 1
    return counts


def _claim():
    with Session(db.engine) as storage, storage.begin():
        statement = select(BlockingIncidentAlert).where(
            BlockingIncidentAlert.state == "pending"
        ).order_by(BlockingIncidentAlert.id).limit(1)
        if db.engine.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)
        else:
            begin_sqlite_write(storage)
        row = storage.scalar(statement)
        if row is None:
            return None
        claim = row.id, BlockingIncident(row.incident_code)
        row.state = "unknown"
    return claim
