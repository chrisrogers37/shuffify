"""Operator access to waitlist records."""

import click
from sqlalchemy.exc import SQLAlchemyError

from shuffify.models.db import InvitationEmailOutbox, WaitlistEntry, WaitlistInvitation, WaitlistOperatorEmailOutbox, db
from shuffify.services import invitations
from shuffify.services.email_delivery import EmailTransportError


def register_waitlist_cli(app):
    @app.cli.group("waitlist")
    def waitlist_group():
        """Review and admit waitlist entries, and dispatch invitation mail."""

    @waitlist_group.command("review")
    @click.option("--after", type=click.IntRange(min=0), default=0)
    @click.option("--limit", type=click.IntRange(1, 500), default=50)
    def review(after, limit):
        """List entries after the given ID, with invitation and delivery state."""
        from flask import current_app

        entries = db.session.scalars(
            db.select(WaitlistEntry)
            .where(WaitlistEntry.id > after)
            .order_by(WaitlistEntry.id)
            .limit(limit)
        ).all()
        for entry in entries:
            fields = [str(entry.id), entry.created_at.isoformat(), entry.email]
            notice = db.session.scalar(
                db.select(WaitlistOperatorEmailOutbox.status).where(WaitlistOperatorEmailOutbox.entry_id == entry.id)
            )
            if notice:
                fields.append(f"operator/{notice}")
            if current_app.config["WAITLIST_INVITATIONS_ENABLED"]:
                history = db.session.execute(
                    db.select(WaitlistInvitation, InvitationEmailOutbox.status)
                    .join(InvitationEmailOutbox)
                    .where(WaitlistInvitation.entry_id == entry.id)
                    .order_by(InvitationEmailOutbox.updated_at.desc(), WaitlistInvitation.id)
                )
                for invitation, delivery in history:
                    status = "redeemed" if invitation.consumed_at is not None else (
                        "revoked" if invitation.revoked_at is not None else (
                            "expired" if invitation.expires_at <= invitations.now_utc() else "active"
                        )
                    )
                    fields.append(f"{status}/{delivery}")
            click.echo("\t".join(fields))

    def queue(issue):
        try:
            issued = issue()
        except invitations.InvitationRefused as error:
            raise click.ClickException(str(error)) from None
        except SQLAlchemyError:
            raise click.ClickException("Invitation write failed") from None
        click.echo(f"Invitations queued: {len(issued)}.")

    @waitlist_group.command("admit")
    @click.argument("entry_ids", nargs=-1, required=True, type=click.IntRange(min=1))
    def admit(entry_ids):
        """Queue first invitations for up to 10 explicit entry IDs atomically."""
        queue(lambda: invitations.admit_batch(entry_ids))

    @waitlist_group.command("resend")
    @click.argument("entry_id", type=click.IntRange(min=1))
    def resend(entry_id):
        """Revoke the old link and queue a replacement invitation."""
        queue(lambda: [invitations.issue(entry_id, resend=True)])

    @waitlist_group.command("dispatch")
    @click.option("--limit", type=click.IntRange(1, 100), default=10)
    def dispatch(limit):
        """Deliver pending messages, up to LIMIT per email category."""
        try:
            counts = invitations.dispatch(limit)
        except (invitations.InvitationRefused, EmailTransportError) as error:
            raise click.ClickException(str(error)) from None
        except SQLAlchemyError:
            db.session.rollback()
            raise click.ClickException("Invitation dispatch database operation failed") from None
        click.echo(" ".join(f"{status}={count}" for status, count in counts.items()))
        if counts["uncertain"]:
            raise click.ClickException("Review uncertain deliveries before taking further action.")
