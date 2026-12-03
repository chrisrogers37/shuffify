"""The opt-in email transport shared by services that own their own outboxes."""

import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage as SMTPMessage

from flask import current_app

from shuffify.services.waitlist import normalize_email


@dataclass(frozen=True)
class EmailMessage:
    recipient: str = field(repr=False)
    subject: str
    body: str = field(repr=False)
    delivery_id: str


class EmailTransportError(Exception):
    """Email transport configuration is unusable."""


def get_email_transport():
    """Return a callable or None. SMTP uses TLS from connection setup."""
    config = current_app.config
    injected = config.get("EMAIL_TRANSPORT")
    if callable(injected):
        return injected
    backend = config["EMAIL_TRANSPORT_BACKEND"]
    if backend == "disabled":
        return None
    if backend != "smtp":
        raise EmailTransportError("Unknown email transport backend")
    sender = normalize_email(config["EMAIL_FROM"])
    host = config["EMAIL_SMTP_HOST"]
    username = config["EMAIL_SMTP_USERNAME"]
    password = config["EMAIL_SMTP_PASSWORD"]
    try:
        port = int(config["EMAIL_SMTP_PORT"])
    except (TypeError, ValueError):
        port = 0
    if not sender or not host or not 1 <= port <= 65535 or bool(username) != bool(password):
        raise EmailTransportError("Invalid SMTP configuration")

    def deliver(message: EmailMessage):
        mail = SMTPMessage()
        mail["From"] = sender
        mail["To"] = message.recipient
        mail["Subject"] = message.subject
        mail["Message-ID"] = f"<{message.delivery_id}@{sender.rsplit('@', 1)[1]}>"
        mail.set_content(message.body)
        accepted = False
        try:
            with smtplib.SMTP_SSL(host, port, timeout=10, context=ssl.create_default_context()) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(mail, from_addr=sender, to_addrs=[message.recipient])
                accepted = True
        except OSError:
            # send_message has already obtained the SMTP acceptance reply
            # for our sole recipient. A subsequent QUIT failure can't undo it.
            if not accepted:
                raise

    return deliver
