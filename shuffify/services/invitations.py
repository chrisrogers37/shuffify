"""Issue, deliver and atomically redeem signup invitations."""

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from flask import current_app
from itsdangerous import BadData, URLSafeSerializer
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError

from shuffify.models.db import InvitationEmailOutbox, WaitlistEntry, WaitlistInvitation, WaitlistOperatorEmailOutbox, db
from shuffify.services.blocking_incidents import BlockingIncident, report_blocking_incident
from shuffify.services.email_delivery import EmailMessage, get_email_transport
from shuffify.services.waitlist import normalize_email

INVITATION_LIFETIME = timedelta(days=7)
ADMIT_BATCH_LIMIT = 10
RESEND_LIMIT = 3
RESEND_WINDOW = timedelta(days=1)
RESEND_COOLDOWN = timedelta(hours=1)
_INVITATION_ID = re.compile(r"[a-f0-9]{32}")


class InvitationRefused(Exception):
    """An invitation action could not proceed."""


def now_utc():
    return datetime.now(timezone.utc)


def _signer():
    return URLSafeSerializer(
        current_app.secret_key, salt="shuffify-waitlist-invitation-v1", signer_kwargs={"digest_method": hashlib.sha256}
    )


def _read_token(token):
    if not isinstance(token, str) or not 1 <= len(token) <= 256:
        return None
    try:
        invitation_id = _signer().loads(token)
    except BadData:
        return None
    return invitation_id if isinstance(invitation_id, str) and _INVITATION_ID.fullmatch(invitation_id) else None


def invitation_state(invitation, now):
    if invitation.consumed_at is not None:
        return "redeemed"
    if invitation.revoked_at is not None:
        return "revoked"
    return "expired" if invitation.expires_at <= now else "active"


def _live(invitation, now):
    return invitation is not None and invitation_state(invitation, now) == "active"


def probe(token):
    """Check a link without redeeming it or returning its recipient."""
    invitation_id = _read_token(token)
    return invitation_id is not None and _live(db.session.get(WaitlistInvitation, invitation_id), now_utc())


def _lock_entry(entry_id):
    # Take a writer lock on both supported engines before making decisions.
    return db.session.execute(
        db.update(WaitlistEntry).where(WaitlistEntry.id == entry_id).values(id=WaitlistEntry.id)
    ).rowcount == 1


def _cancel_pending(invitation_id, now):
    db.session.execute(
        db.update(InvitationEmailOutbox)
        .where(
            InvitationEmailOutbox.invitation_id == invitation_id,
            InvitationEmailOutbox.status == "pending",
        )
        .values(status="cancelled", updated_at=now)
    )


def issue(entry_id, *, resend=False):
    """Commit one invitation and its pending message together."""
    return _issue_batch((entry_id,), resend=resend)[0]


def admit_batch(entry_ids):
    """Admit a bounded set of explicit waitlist IDs in one transaction."""
    return _issue_batch(entry_ids, resend=False)


def _issue_batch(entry_ids, *, resend):
    if not current_app.config["WAITLIST_INVITATIONS_ENABLED"]:
        raise InvitationRefused("Waitlist invitations are disabled")
    if not 1 <= len(entry_ids) <= ADMIT_BATCH_LIMIT:
        raise InvitationRefused(f"Provide between 1 and {ADMIT_BATCH_LIMIT} waitlist entry IDs")
    if len(set(entry_ids)) != len(entry_ids):
        raise InvitationRefused("Waitlist entry IDs must be distinct")
    try:
        # Acquire overlapping batches in a consistent order.
        invitation_ids = [_issue_one(entry_id, resend=resend) for entry_id in sorted(entry_ids)]
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return invitation_ids


def _issue_one(entry_id, *, resend):
    if not _lock_entry(entry_id):
        raise InvitationRefused(f"Waitlist entry {entry_id} does not exist")
    now = now_utc()
    current = db.session.scalar(
        db.select(WaitlistInvitation)
        .where(WaitlistInvitation.entry_id == entry_id, WaitlistInvitation.revoked_at.is_(None))
        .limit(1)
    )
    if current is not None and current.consumed_at is not None:
        raise InvitationRefused("Waitlist entry is already redeemed")
    if resend != (current is not None):
        raise InvitationRefused("Use resend for an existing invitation and admit for a new one")
    if current is not None:
        recent = db.session.scalars(
            db.select(WaitlistInvitation.revoked_at)
            .where(
                WaitlistInvitation.entry_id == entry_id,
                WaitlistInvitation.revoked_at > now - RESEND_WINDOW,
            )
            .order_by(WaitlistInvitation.revoked_at.desc())
            .limit(RESEND_LIMIT)
        ).all()
        if len(recent) == RESEND_LIMIT:
            raise InvitationRefused("At most three resends are allowed in a rolling 24 hours")
        if recent and recent[0] > now - RESEND_COOLDOWN:
            raise InvitationRefused("Wait one hour between resends")
        _cancel_pending(current.id, now)
        current.revoked_at = now

    invitation_id = secrets.token_hex(16)
    db.session.add(WaitlistInvitation(id=invitation_id, entry_id=entry_id, expires_at=now + INVITATION_LIFETIME))
    db.session.flush()
    db.session.add(InvitationEmailOutbox(invitation_id=invitation_id, status="pending", updated_at=now))
    return invitation_id


def redeem(token, identity, person):
    """Attach a claim to a new person in the caller's signup transaction."""
    invitation_id = _read_token(token)
    email = normalize_email(identity.email) if identity.email_verified is True else None
    if invitation_id is None or email is None:
        raise InvitationRefused("Invitation required")
    # Acquire the entry lock before reading invitation state, with the same
    # lock order as issue and delivery. The scalar subquery is part of the write.
    entry_id = db.select(WaitlistInvitation.entry_id).where(WaitlistInvitation.id == invitation_id).scalar_subquery()
    if not _lock_entry(entry_id):
        raise InvitationRefused("Invitation required")
    now = now_utc()
    invitation = db.session.get(WaitlistInvitation, invitation_id, populate_existing=True)
    entry = db.session.get(WaitlistEntry, invitation.entry_id)
    if not _live(invitation, now) or entry.email != email:
        raise InvitationRefused("Invitation required")
    db.session.flush()
    invitation.consumed_at = now
    invitation.consumed_user_id = person.id
    _cancel_pending(invitation_id, now)


def erase_waitlist_data(user_id, verified_email):
    """Erase waitlist PII in the caller's closure transaction before user deletion.

    Pass the current email only if verified. Redeemed entries follow their
    consuming user ID even when Google reassigns the email.
    """
    redeemed = db.select(WaitlistInvitation.entry_id).where(WaitlistInvitation.consumed_user_id == user_id)
    email = normalize_email(verified_email)
    criteria = WaitlistEntry.id.in_(redeemed)
    if email is not None:
        criteria = or_(criteria, WaitlistEntry.email == email)
    # Also works on SQLite connections where foreign keys are disabled.
    entry_ids = db.session.scalars(
        db.update(WaitlistEntry).where(criteria).values(id=WaitlistEntry.id).returning(WaitlistEntry.id)
    ).all()
    # A redemption may have committed while the email match waited on its
    # entry lock. Recheck ownership with a fresh statement under that lock.
    claimed_by_other = db.select(WaitlistInvitation.id).where(
        WaitlistInvitation.entry_id == WaitlistEntry.id,
        WaitlistInvitation.consumed_user_id != user_id,
    ).exists()
    entry_ids = db.session.scalars(
        db.select(WaitlistEntry.id).where(WaitlistEntry.id.in_(entry_ids), ~claimed_by_other)
    ).all()
    if not entry_ids:
        return
    entries = WaitlistInvitation.entry_id.in_(entry_ids)
    invitation_ids = db.select(WaitlistInvitation.id).where(entries)
    db.session.execute(
        db.delete(InvitationEmailOutbox).where(InvitationEmailOutbox.invitation_id.in_(invitation_ids))
    )
    db.session.execute(db.delete(WaitlistInvitation).where(entries))
    db.session.execute(db.delete(WaitlistOperatorEmailOutbox).where(WaitlistOperatorEmailOutbox.entry_id.in_(entry_ids)))
    db.session.execute(db.delete(WaitlistEntry).where(WaitlistEntry.id.in_(entry_ids)))


def dispatch(limit):
    """Attempt pending mail once. A lost receipt remains available for review."""
    transport = get_email_transport()
    if transport is None:
        raise InvitationRefused("Email transport is disabled")

    counts = {"sent": 0, "uncertain": 0, "cancelled": 0}
    origin = current_app.config["PUBLIC_ORIGIN"].rstrip("/")
    _dispatch_pending(WaitlistOperatorEmailOutbox, WaitlistOperatorEmailOutbox.id, limit, origin, transport, counts)
    if current_app.config["WAITLIST_INVITATIONS_ENABLED"]:
        if not origin:
            raise InvitationRefused("PUBLIC_ORIGIN is required to dispatch invitations")
        _dispatch_pending(InvitationEmailOutbox, InvitationEmailOutbox.invitation_id, limit, origin, transport, counts)
    if counts["uncertain"]:
        report_blocking_incident(BlockingIncident.WAITLIST_UNAVAILABLE)
    return counts


def _dispatch_pending(model, key, limit, origin, transport, counts):
    pending = db.session.scalars(
        db.select(key).where(model.status == "pending").order_by(model.updated_at, key).limit(limit)
    ).all()
    for row_id in pending:
        claimed = db.session.execute(
            db.update(model)
            .where(key == row_id, model.status == "pending")
            .values(status="sending", updated_at=now_utc())
        ).rowcount
        db.session.commit()
        if claimed:
            status = _deliver(model, row_id, origin, transport)
            counts[status] += 1


def _deliver(model, row_id, origin, transport):
    # Recheck after the durable dispatch marker. Holding the entry lock
    # through transport keeps resend and erasure ordered with this attempt.
    parent = WaitlistOperatorEmailOutbox if model is WaitlistOperatorEmailOutbox else WaitlistInvitation
    entry_id = db.select(parent.entry_id).where(parent.id == row_id).scalar_subquery()
    if not _lock_entry(entry_id):
        db.session.rollback()
        return "cancelled"

    delivery = db.session.get(model, row_id)
    if model is WaitlistOperatorEmailOutbox:
        message = EmailMessage(
            recipient=delivery.recipient,
            subject="New Raccoon waitlist entry",
            body=f"Waitlist entry {delivery.entry_id} is ready for review. Run flask waitlist review to see it.",
            delivery_id=f"raccoon-waitlist-{row_id}",
        )
    else:
        message = _invitation_email(row_id, origin)

    status = "cancelled"
    if message is not None:
        try:
            transport(message)
        except Exception:
            current_app.logger.warning("Waitlist email delivery outcome is uncertain")
            status = "uncertain"
        else:
            status = "sent"
    delivery.status = status
    delivery.updated_at = now_utc()
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        if message is None:
            raise
        # The committed "sending" claim survives a failed receipt write and
        # stays out of future dispatches while the operator reconciles it.
        current_app.logger.warning("Waitlist email receipt could not be recorded")
        return "uncertain"
    return status


def _invitation_email(invitation_id, origin):
    invitation = db.session.get(WaitlistInvitation, invitation_id)
    if not _live(invitation, now_utc()):
        return None
    entry = db.session.get(WaitlistEntry, invitation.entry_id)
    url = f"{origin}/invite#token={_signer().dumps(invitation_id)}"
    return EmailMessage(
        recipient=entry.email,
        subject="Your Raccoon workspace invitation",
        body=f"Set up your first workspace using this link and the Google account matching this email:\n\n{url}\n",
        delivery_id=f"raccoon-invite-{invitation_id}",
    )
