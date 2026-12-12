"""Project live feed events and deliver the selected owner mail independently of playlist work."""

from contextlib import ExitStack
from datetime import timedelta
from hashlib import sha256
from json import dumps
from uuid import uuid4

from flask import current_app
from sqlalchemy import select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from shuffify.models.activity_email import UNSUBMITTED
from shuffify.models.activity_email import ActivityEmailDelivery as Delivery
from shuffify.models.activity_email import cancel_deliveries as cancel_deliveries
from shuffify.models.activity_feed import WorkspaceFeedEvent as Event
from shuffify.models.db import Workspace, db
from shuffify.services.account_closure import lock_account, utcnow
from shuffify.services.activity_email import eligible_recipient, transport_for_owner
from shuffify.services.activity_email_message import render_activity_message
from shuffify.services.activity_feed import lookup_entry
from shuffify.services.activity_mail_fence import mail_lock_busy, try_mail_submission
from shuffify.services.base import begin_sqlite_write
from shuffify.services.email_delivery import EmailAcceptance, PermanentEmailRefusal, TransientEmailRefusal
from shuffify.services.workspace_control import lock_control

MAX_ATTEMPTS = 3
RESERVATION = timedelta(seconds=30)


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
        # A crashed or contended preparation can be reclaimed. available_at is
        # also the reservation's compare-and-swap token.
        row.available_at = now + RESERVATION
        return row.workspace_id, row.event_id, row.delivery_key, row.available_at


def _checked_message(storage, owner_id, event_id, key, reservation=None):
    active = _owner_lock(storage, owner_id)
    event = storage.scalar(select(Event).where(Event.workspace_id == owner_id, Event.id == event_id)
                           .with_for_update(read=True))
    if event is not None:
        _lock_opening_root(storage, event)
    query = select(Delivery).where(Delivery.workspace_id == owner_id, Delivery.event_id == event_id,
                                   Delivery.delivery_key == key)
    if reservation is not None:
        query = query.where(Delivery.state.in_(UNSUBMITTED), Delivery.available_at == reservation)
    row = storage.scalar(query.with_for_update())
    if row is None:
        return None, None
    result = _message(storage, event, key) if active and event else None
    if result is not None:
        recipient, message, digest = result
        if (row.activity_type == event.type and row.request_hash == digest
                and row.preference_version == recipient.preference_version
                and row.recipient_version == recipient.recipient_version):
            return row, message
    return row, None


def _deliver(claim):
    owner_id, event_id, key, reservation = claim
    with ExitStack() as submission:
        with Session(db.engine) as storage, storage.begin():
            row, msg = _checked_message(storage, owner_id, event_id, key, reservation)
            if row is None:
                return "canceled"
            transport = transport_for_owner(current_app.config)
            if msg is None or transport is None:
                row.state = "canceled"
                return row.state
            if not submission.enter_context(try_mail_submission(owner_id)):
                return None
            row.state = "unknown"
            row.attempts += 1
            row.submitted_at = utcnow()
            attempt = row.attempts
        # The uncertainty fence is durable. Only the mail fence spans I/O.
        try:
            receipt = transport(msg)
        except TransientEmailRefusal:
            state = "refused" if attempt >= MAX_ATTEMPTS else "retryable"
        except PermanentEmailRefusal:
            state = "refused"
        except Exception:
            return "unknown"
        else:
            if not isinstance(receipt, EmailAcceptance):
                return "unknown"
            state = "accepted"

    # A change or erasure can win the race after the provider responds. Never
    # resurrect an erased row or make an ineligible refusal retryable.
    try:
        with Session(db.engine) as storage, storage.begin():
            if state == "retryable":
                row, msg = _checked_message(storage, owner_id, event_id, key)
                if msg is None or transport_for_owner(current_app.config) is None:
                    state = "canceled"
            else:
                row = storage.scalar(select(Delivery).where(Delivery.workspace_id == owner_id,
                                                            Delivery.delivery_key == key).with_for_update())
            if row is None or row.state != "unknown" or row.attempts != attempt:
                return "canceled"
            row.state = state
            if state == "retryable":
                row.available_at = utcnow() + timedelta(minutes=2 ** (attempt - 1))
            elif state == "accepted":
                row.accepted_at = utcnow()
                row.provider, row.provider_receipt = receipt.provider, receipt.receipt_id
        return state
    except Exception:
        # Failed receipt commit after provider contact. Keep the durable fence.
        return "unknown"


def drain_activity_deliveries(*, limit=5):
    """Try up to limit eligible submissions. Unknown acceptance always awaits reconciliation."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid Activity email dispatch limit")
    counts = dict.fromkeys(("accepted", "unknown", "retryable", "canceled", "refused"), 0)
    if transport_for_owner(current_app.config) is None:
        return counts
    for _ in range(limit):
        claim = None
        try:
            claim = _claim()
            if claim is None:
                break
            result = _deliver(claim)
        except OperationalError as error:
            if not mail_lock_busy(error):
                raise
            if claim is None:
                break  # The queue itself is busy. Try again next tick.
            continue  # This preparation's reservation expires without an attempt.
        if result is not None:
            counts[result] += 1
    return counts
