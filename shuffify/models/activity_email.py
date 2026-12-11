"""The owner's workspace-scoped Activity email settings."""

from shuffify.models.db import UTCDateTime, db


class ActivityEmailRecipient(db.Model):
    __tablename__ = "activity_email_recipients"
    workspace_id = db.Column(db.Integer, db.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    version = db.Column(db.Integer, nullable=False)
    effective_at = db.Column(UTCDateTime, nullable=False)
    alternate = db.Column(db.String(254))
    pending = db.Column(db.String(254))
    # While pending, a missing digest queues the worker. A digest fences its one submission.
    challenge_digest = db.Column(db.String(64))
    expires_at = db.Column(UTCDateTime)
    issuance_started_at = db.Column(UTCDateTime)
    issuance_count = db.Column(db.Integer, nullable=False, default=0)


class ActivityEmailPreference(db.Model):
    __tablename__ = "activity_email_preferences"
    workspace_id = db.Column(db.Integer, db.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    activity_type = db.Column(db.String(50), primary_key=True)
    enabled = db.Column(db.Boolean, nullable=False)
    version = db.Column(db.Integer, nullable=False)
    effective_at = db.Column(UTCDateTime, nullable=False)
