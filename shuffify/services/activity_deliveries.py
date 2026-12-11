"""Project live feed events and deliver the selected owner mail independently of playlist work."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps
from uuid import uuid4

from flask import current_app
from sqlalchemy import select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from shuffify.models.activity_email import ActivityEmailDelivery as Delivery
from shuffify.models.activity_feed import WorkspaceFeedEvent as Event
from shuffify.models.db import Workspace, db
from shuffify.services.account_closure import lock_account
from shuffify.services.activity_email import eligible_recipient, transport_for_owner
from shuffify.services.activity_feed import lookup_entry
from shuffify.services.base import begin_sqlite_write
from shuffify.services.workspace_control import lock_control

UNSUBMITTED = ("pending", "retryable")
MAX_ATTEMPTS = 3


def utcnow():
    return datetime.now(timezone.utc)


def cancel_deliveries(storage, workspace_id, *, activity_type=None, event_ids=None):
    query = update(Delivery).where(Delivery.workspace_id == workspace_id, Delivery.state.in_(UNSUBMITTED))
    if activity_type is not None:
        query = query.where(Delivery.activity_type == activity_type)
    if event_ids is not None:
        query = query.where(Delivery.event_id.in_(event_ids))
    return storage.execute(query.values(state="canceled").execution_options(synchronize_session=False)).rowcount


def _owner_lock(storage, workspace_id):
    # All consent, account lifecycle, and grant writers take these locks in this order.
    if storage.get_bind().dialect.name == "sqlite":
        begin_sqlite_write(storage)
    user_id = storage.scalar(select(Workspace.user_id).where(Workspace.id == workspace_id))
    if user_id is None:
        return False
    user = lock_account(storage, user_id)
    if user is None or not user.is_active:
        return False
    lock_control(storage, workspace_id, shared=True)
    return True


def _lock_opening_root(storage, event):
    if event.root_id is not None:
        storage.execute(select(Event.id).where(Event.workspace_id == event.workspace_id, Event.id == event.root_id)
                        .with_for_update(read=True))


def _message(storage, event, key):
    from shuffify.services.activity_email_message import render_activity_message

    if event.historical:
        return None
    if event.transition == "opened":
        root_id = event.root_id or event.id
        corrected = select(Event.id).where(Event.workspace_id == event.workspace_id,
                                          Event.root_id == root_id, Event.transition == "corrected")
        if storage.scalar(corrected.limit(1)) is not None:
            return None
    elif event.transition == "recorded" and event.root_id is None and event.state is None:
        root_id = event.id
        if event.execution_id is not None and storage.scalar(select(Event.id).where(
            Event.workspace_id == event.workspace_id, Event.execution_id == event.execution_id,
            Event.source_kind == "routine_incident", Event.transition.in_(("repeat", "held", "opened")),
        ).limit(1)) is not None:
            return None
    else:
        return None
    recipient = eligible_recipient(storage, event.workspace_id, event.type, event.occurred_at)
    if recipient is None:
        return None
    entry = lookup_entry(storage, event.workspace_id, entry_id=root_id, show_spotify=True)
    if entry is None or entry["type"] != event.type:
        return None
    msg = render_activity_message(entry, recipient.address, key)
    config = current_app.config
    backend = config.get("EMAIL_TRANSPORT_BACKEND", "disabled")
    sender = (config.get("EMAIL_FROM") or "").strip().lower()
    smtp_endpoint = [config.get("EMAIL_SMTP_HOST"), str(config.get("EMAIL_SMTP_PORT")),
                     config.get("EMAIL_SMTP_USERNAME")] if backend == "smtp" else []
    payload = [key, backend, sender, smtp_endpoint, msg.recipient, msg.subject, msg.body]
    digest = sha256(dumps(payload, separators=(",", ":")).encode("utf-8")).hexdigest()
    return recipient, msg, digest


def discard_paused_deliveries(*, limit=100):
    """Cancel one page of unsubmitted intents during an independent mail rollback."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid Activity email cancellation limit")
    with Session(db.engine) as storage, storage.begin():
        if db.engine.dialect.name == "sqlite":
            begin_sqlite_write(storage)
        page = select(Delivery.id).where(Delivery.state.in_(UNSUBMITTED)).order_by(Delivery.id).limit(limit)
        page = page.with_for_update(skip_locked=True)
        return storage.execute(update(Delivery).where(Delivery.id.in_(page), Delivery.state.in_(UNSUBMITTED))
                               .values(state="canceled").execution_options(synchronize_session=False)).rowcount


def reconcile_activity_email(*, limit=100):
    """Consume bounded per-event markers. Late commits never fall behind a watermark."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid Activity email reconciliation limit")
    enabled = transport_for_owner(current_app.config) is not None
    if not enabled:
        discard_paused_deliveries(limit=limit)
        with Session(db.engine) as storage, storage.begin():
            page = select(Event.id).where(Event.email_pending.is_(True)).order_by(Event.id).limit(limit)
            storage.execute(update(Event).where(Event.id.in_(page.with_for_update(skip_locked=True)))
                            .values(email_pending=False).execution_options(synchronize_session=False))
        return 0
    with Session(db.engine) as storage:
        events = storage.execute(select(Event.workspace_id, Event.id).where(Event.email_pending.is_(True))
                                 .order_by(Event.id).limit(limit)).all()
    enrolled = 0
    for owner_id, event_id in events:
        with Session(db.engine) as storage, storage.begin():
            active = _owner_lock(storage, owner_id)
            event = storage.scalar(select(Event).where(Event.workspace_id == owner_id, Event.id == event_id,
                                                       Event.email_pending.is_(True)).with_for_update(skip_locked=True))
            if event is None:
                continue
            event.email_pending = False
            if not active:
                continue
            _lock_opening_root(storage, event)
            key = "activity-" + uuid4().hex
            result = _message(storage, event, key)
            if result is None:
                continue
            recipient, _, digest = result
            now = utcnow()
            insert = postgresql.insert if storage.get_bind().dialect.name == "postgresql" else sqlite.insert
            enrolled += storage.execute(insert(Delivery.__table__).values(
                workspace_id=owner_id, event_id=event_id, activity_type=event.type, delivery_key=key,
                request_hash=digest, recipient_version=recipient.recipient_version,
                preference_version=recipient.preference_version, state="pending", attempts=0,
                created_at=now, available_at=now,
            ).on_conflict_do_nothing(index_elements=["workspace_id", "event_id"])).rowcount
    return enrolled


def _claim():
    with Session(db.engine) as storage, storage.begin():
        if db.engine.dialect.name == "sqlite":
            begin_sqlite_write(storage)
        now = utcnow()
        row = storage.scalar(select(Delivery).where(Delivery.state.in_(UNSUBMITTED), Delivery.available_at <= now)
                             .order_by(Delivery.available_at, Delivery.id).limit(1).with_for_update(skip_locked=True))
        if row is None:
            return None
        # Durably fence the attempt before provider contact, including a worker
        # death between this commit and the first byte submitted to the provider.
        row.state = "unknown"
        row.attempts += 1
        row.submitted_at = now
        return row.workspace_id, row.event_id, row.id, row.attempts


def _deliver(claim):
    from shuffify.services.email_delivery import EmailAcceptance, TransientEmailRefusal

    owner_id, event_id, delivery_id, attempt = claim
    with Session(db.engine) as storage, storage.begin():
        active = _owner_lock(storage, owner_id)
        event = storage.scalar(select(Event).where(Event.workspace_id == owner_id, Event.id == event_id)
                               .with_for_update(read=True))
        if event is not None:
            _lock_opening_root(storage, event)
        row = storage.scalar(select(Delivery).where(Delivery.id == delivery_id, Delivery.workspace_id == owner_id,
                                                    Delivery.event_id == event_id, Delivery.attempts == attempt,
                                                    Delivery.state == "unknown").with_for_update())
        if row is None:
            return "canceled"
        transport = transport_for_owner(current_app.config)
        result = _message(storage, event, row.delivery_key) if active and event and transport else None
        if result is None:
            row.state = "canceled"
        else:
            recipient, msg, digest = result
            if (row.activity_type != event.type or row.request_hash != digest
                    or row.preference_version != recipient.preference_version
                    or row.recipient_version != recipient.recipient_version):
                row.state = "canceled"
            else:
                # Hold owner/permission fences through the first external submission.
                # A subsequent opt-out cannot recall mail already accepted.
                try:
                    receipt = transport(msg)
                except TransientEmailRefusal:
                    row.state = "refused" if attempt >= MAX_ATTEMPTS else "retryable"
                    row.available_at = utcnow() + timedelta(minutes=2 ** (attempt - 1))
                except Exception:
                    return "unknown"
                else:
                    if isinstance(receipt, EmailAcceptance):
                        row.state, row.accepted_at = "accepted", utcnow()
                        row.provider, row.provider_receipt = receipt.provider, receipt.receipt_id
        return row.state


def drain_activity_deliveries(*, limit=5):
    """Try up to limit eligible submissions. Unknown acceptance always awaits reconciliation."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid Activity email dispatch limit")
    counts = dict.fromkeys(("accepted", "unknown", "retryable", "canceled", "refused"), 0)
    if transport_for_owner(current_app.config) is None:
        return counts
    for _ in range(limit):
        claim = _claim()
        if claim is None:
            break
        try:
            result = _deliver(claim)
        except Exception:
            # A commit/receipt write can fail after provider acceptance. The
            # prior transaction left an observable unknown, excluded from claims.
            result = "unknown"
        counts[result] += 1
    return counts
