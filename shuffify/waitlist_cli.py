"""Operator access to waitlist records."""

import click

from shuffify.models.db import WaitlistEntry, db


def register_waitlist_cli(app):
    @app.cli.group("waitlist")
    def waitlist_group():
        """Review the signup waitlist."""

    @waitlist_group.command("review")
    @click.option("--after", type=click.IntRange(min=0), default=0)
    @click.option("--limit", type=click.IntRange(1, 500), default=50)
    def review(after, limit):
        """List entries by ID starting after the given cursor."""
        entries = db.session.scalars(
            db.select(WaitlistEntry)
            .where(WaitlistEntry.id > after)
            .order_by(WaitlistEntry.id)
            .limit(limit)
        )
        for entry in entries:
            click.echo(f"{entry.id}\t{entry.created_at.isoformat()}\t{entry.email}")

    return waitlist_group
