"""Prospective consent and verified recipients for owner Activity email."""

from dataclasses import dataclass, field
from datetime import timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe

from sqlalchemy import select, update

from shuffify.models.activity_email import ActivityEmailPreference as Preference
from shuffify.models.activity_email import ActivityEmailRecipient as Recipient
from shuffify.models.db import User, Workspace
from shuffify.services.activity_feed import FEED_TYPES, type_options
from shuffify.services.email_delivery import EmailMessage, EmailTransportError, get_email_transport
from shuffify.services.waitlist import normalize_email

CHALLENGE_TTL = timedelta(minutes=30)
ISSUANCE_WINDOW = timedelta(hours=1)
MAX_ISSUANCE = 5


class ConsentError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class RecipientSnapshot:
    user_id: int
    address: str = field(repr=False)
    recipient_version: int
    preference_version: int


def transport_for_owner(config):
    if config["ACTIVITY_FEED_ENABLED"] and config["ACTIVITY_EMAIL_ENABLED"]:
        try:
            return get_email_transport(config)
        except EmailTransportError:
            return None
    return None


def verified_sign_in(user):
    if user.email_verified and user.activity_email_claim_current:
        return normalize_email(user.email)
    return None


def settings(storage, workspace, available):
    recipient = storage.get(Recipient, workspace.id)
    selected = set(storage.scalars(select(Preference.activity_type).where(
        Preference.workspace_id == workspace.id, Preference.enabled.is_(True))))
    alternate = recipient.alternate if recipient else None
    return {
        "workspace_id": workspace.id,
        "available": available,
        "recipient": alternate or verified_sign_in(workspace.user),
        "alternate": bool(alternate),
        "pending": recipient.pending if recipient else None,
        "types": [{**option, "enabled": option["value"] in selected} for option in type_options()],
    }


def eligible_recipient(storage, workspace_id, activity_type, occurred_at):
    """Read current fences for a source event. Final dispatch checks them under the owner lock."""
    if activity_type not in FEED_TYPES:
        return None
    row = storage.execute(select(User, Recipient, Preference)
        .select_from(Workspace).join(User, User.id == Workspace.user_id)
        .join(Recipient, Recipient.workspace_id == Workspace.id)
        .join(Preference, Preference.workspace_id == Workspace.id)
        .where(Workspace.id == workspace_id, User.is_active.is_(True), Preference.activity_type == activity_type,
               Preference.enabled.is_(True), Recipient.pending.is_(None),
               Recipient.effective_at < occurred_at, Preference.effective_at < occurred_at)
        .execution_options(populate_existing=True)).one_or_none()
    if row is None:
        return None
    user, recipient, preference = row
    address = recipient.alternate or verified_sign_in(user)
    return RecipientSnapshot(user.id, address, recipient.version, preference.version) if address else None


def _recipient(storage, workspace_id, now):
    row = storage.get(Recipient, workspace_id)
    if row is None:
        row = Recipient(workspace_id=workspace_id, version=1, effective_at=now, issuance_count=0)
        storage.add(row)
    return row


def invalidate_recipient(storage, recipient, now):
    """Advance the fence after any change to the effective recipient."""
    recipient.version += 1
    recipient.effective_at = now


def invalidate_sign_in_recipient(storage, user_id, now):
    for row in storage.scalars(select(Recipient).join(Workspace).where(
            Workspace.user_id == user_id, Recipient.alternate.is_(None))):
        invalidate_recipient(storage, row, now)


def set_preference(storage, workspace_id, activity_type, enabled, now):
    if not isinstance(activity_type, str) or activity_type not in FEED_TYPES or type(enabled) is not bool:
        raise ConsentError("Choose an Activity type and email preference.")
    preference = storage.get(Preference, (workspace_id, activity_type))
    if preference is None:
        if enabled:
            _recipient(storage, workspace_id, now)
            storage.add(Preference(workspace_id=workspace_id, activity_type=activity_type,
                                   enabled=True, version=1, effective_at=now))
    elif preference.enabled != enabled:
        preference.enabled = enabled
        preference.version += 1
        preference.effective_at = now


def _clear_challenge(recipient):
    recipient.pending = recipient.expires_at = recipient.challenge_digest = None


def close_enrollment(storage, user_id, now):
    spaces = select(Workspace.id).where(Workspace.user_id == user_id)
    for row in storage.scalars(select(Recipient).where(Recipient.workspace_id.in_(spaces))):
        invalidate_recipient(storage, row, now)
        _clear_challenge(row)
        row.alternate = None
    storage.execute(update(Preference).where(Preference.workspace_id.in_(spaces), Preference.enabled.is_(True))
                    .values(version=Preference.version + 1, effective_at=now, enabled=False))


def request_replacement(storage, workspace_id, address, now):
    address = normalize_email(address)
    if not address:
        raise ConsentError("Enter a valid email address.")
    row = _recipient(storage, workspace_id, now)
    if row.issuance_started_at is None or now >= row.issuance_started_at + ISSUANCE_WINDOW:
        row.issuance_started_at = now
        row.issuance_count = 0
    if row.issuance_count >= MAX_ISSUANCE:
        raise ConsentError("Too many verification requests. Try again in an hour.", 429)
    token = token_urlsafe(32)
    row.issuance_count += 1
    row.pending = address
    row.challenge_digest = sha256(token.encode("ascii")).hexdigest()
    row.expires_at = now + CHALLENGE_TTL
    invalidate_recipient(storage, row, now)
    message = EmailMessage(address, "Confirm your raccoon.fm email address",
                           "Sign in to the raccoon.fm account that requested this change and confirm in Settings. "
                           "This code expires in 30 minutes.\n\n"
                           f"https://raccoon.fm/settings#verify-activity-email={token}\n\n"
                           f"Verification code: {token}\n\nIf you did not request this change, ignore this email.",
                           f"activity-verify-{token_urlsafe(22)}")
    return row.version, message


def change_recipient(storage, workspace_id, action, token, now):
    row = storage.get(Recipient, workspace_id)
    if action == "confirm":
        if not (row and row.pending and row.expires_at and now < row.expires_at and isinstance(token, str)
                and len(token) == 43 and token.isascii()
                and compare_digest(row.challenge_digest, sha256(token.encode("ascii")).hexdigest())):
            raise ConsentError("This verification code is invalid or has expired.")
        row.alternate = row.pending
    elif action == "use_sign_in":
        if not row or not (row.pending or row.alternate):
            return
        row.alternate = None
    elif action == "cancel":
        if not row or not row.pending:
            return
    else:
        raise ConsentError("Unknown Activity email action.")
    _clear_challenge(row)
    invalidate_recipient(storage, row, now)
