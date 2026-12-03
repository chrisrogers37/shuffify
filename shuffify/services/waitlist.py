"""Normalized, duplicate-safe waitlist intake."""

import re
import secrets
from datetime import datetime, timezone

from flask import current_app
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from shuffify.models.db import WaitlistEntry, WaitlistOperatorEmailOutbox, db

_LOCAL = re.compile(r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def normalize_email(value):
    if not isinstance(value, str) or not value.isascii():
        return None
    email = value.strip().lower()
    local, _, domain = email.partition("@")
    labels = domain.split(".")
    if (
        len(email) <= 254
        and len(local) <= 64
        and _LOCAL.fullmatch(local)
        and len(labels) >= 2
        and all(_LABEL.fullmatch(label) for label in labels)
    ):
        return email
    return None


def join(email):
    insert = postgres_insert if db.engine.dialect.name == "postgresql" else sqlite_insert
    now = datetime.now(timezone.utc)
    configured = current_app.config["WAITLIST_OPERATOR_EMAIL"]
    recipient = normalize_email(configured)
    if configured and not recipient:
        current_app.logger.warning("Waitlist operator email configuration is invalid")
    statement = insert(WaitlistEntry).values(email=email, created_at=now)
    statement = statement.on_conflict_do_nothing(index_elements=[WaitlistEntry.email])
    if recipient:
        entry_id = db.session.scalar(statement.returning(WaitlistEntry.id))
        if entry_id is not None:
            db.session.add(
                WaitlistOperatorEmailOutbox(
                    id=secrets.token_hex(16), entry_id=entry_id, recipient=recipient, status="pending", updated_at=now
                )
            )
    else:
        db.session.execute(statement)
    db.session.commit()
