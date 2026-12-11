"""The operator report checks canonical sources and the export respects current grant visibility."""

import json
from datetime import datetime, timezone

from sqlalchemy import delete, select

from shuffify.models.activity_email import ActivityEmailDelivery as Delivery
from shuffify.models.activity_feed import WorkspaceFeedEvent as Event
from shuffify.models.db import ActivityLog, JobExecution, db
from shuffify.services.activity_audit import activity_audit
from tests.workspaces import make_workspace


def report(runner, name, owner, *args):
    result = runner.invoke(args=[name, "--workspace", str(owner), *args])
    assert result.exit_code == 0, result.exception
    return [json.loads(line) for line in result.output.splitlines()]


def test_report_finds_missing_canonical_sources_before_replay_and_scopes_export(db_app):
    owner, other = make_workspace("audit-owner"), make_workspace("other-audit-owner")
    now = datetime.now(timezone.utc)
    missing = ActivityLog(workspace_id=owner.id, activity_type="shuffle", description="Verified shuffle")
    foreign = ActivityLog(workspace_id=other.id, activity_type="shuffle", description="Other workspace private shuffle")
    run = JobExecution(workspace_id=owner.id, kind="shuffle", state="succeeded", status="success", started_at=now)
    db.session.add_all([missing, foreign, run])
    db.session.commit()
    db.session.execute(delete(Event).where(Event.workspace_id == owner.id))
    db.session.commit()
    runner = db_app.test_cli_runner()
    first, = report(runner, "audit-activity", owner.id, "--page-size", "1")
    assert first["dry_run"] and first["sources"]["activity"]["missing_sample"] == [missing.id]
    assert first["sources"]["execution"]["missing_sample"] == [run.id]
    assert db.session.scalar(select(Event.id).where(Event.workspace_id == owner.id)) is None
    assert db.session.scalar(select(Event.id).where(Event.workspace_id == other.id)) is not None
    report(runner, "backfill-activity", owner.id, "--page-size", "1")
    second = activity_audit(db.session, owner.id, page_size=1)
    for kind in ("activity", "execution"):
        assert second["sources"][kind]["expected"] == second["sources"][kind]["represented"] == 1
        assert second["sources"][kind]["missing_sample"] == []
    assert second["pending_email_checks"] == 0 and second["deliveries"] == []
    exported = report(runner, "export-activity", owner.id)
    assert len(exported) == 3 and "Verified shuffle" in str(exported)
    assert "Other workspace" not in str(exported)
    owner.spotify_connection.status, owner.spotify_connection.broken_reason = "broken", "access_revoked"
    db.session.commit()
    assert [r["record"] for r in report(runner, "export-activity", owner.id)] == ["email_settings"]


def test_pause_cancels_only_unsubmitted_work_and_preserves_unknown_for_inspection(db_app):
    owner, other = make_workspace("paused-sends"), make_workspace("keep-sends")
    now = datetime.now(timezone.utc)
    ids = {}
    for workspace, state in ((owner, "pending"), (owner, "unknown"), (other, "retryable")):
        activity = ActivityLog(workspace_id=workspace.id, activity_type="shuffle", description="Shuffled")
        db.session.add(activity)
        db.session.flush()
        event = db.session.scalar(select(Event).where(Event.activity_id == activity.id))
        event.email_pending = True
        row = Delivery(workspace_id=workspace.id, event_id=event.id, activity_type=event.type,
                       recipient_version=1, preference_version=1, delivery_key=f"activity-{event.id}",
                       request_hash="a" * 64, state=state, attempts=int(state != "pending"),
                       available_at=now, created_at=now)
        db.session.add(row)
        db.session.flush()
        ids[state] = row.id
    db.session.commit()
    runner = db_app.test_cli_runner()
    assert report(runner, "pause-activity-email", owner.id)[0]["pending_email_checks"] == 2
    assert report(runner, "pause-activity-email", owner.id, "--cancel-backlog") == [
        {"canceled": 1, "cleared_feed_markers": 2, "cleared_slot_markers": 0}]
    db.session.expire_all()
    assert [db.session.get(Delivery, ids[key]).state for key in ("pending", "unknown", "retryable")] == [
        "canceled", "unknown", "retryable"]
    inspected, = report(runner, "inspect-activity-delivery", owner.id, "--delivery", str(ids["unknown"]))
    assert inspected["state"] == "unknown" and inspected["attempts"] == 1 and inspected["key"].startswith("activity-")
    denied = runner.invoke(args=["inspect-activity-delivery", "--workspace", str(other.id),
                                 "--delivery", str(ids["unknown"])])
    assert denied.exit_code == 1 and inspected["key"] not in denied.output

    args = ["reconcile-activity-delivery", "--workspace", str(owner.id), "--delivery", str(ids["unknown"]),
            "--provider", "smtp", "--outcome", "accepted", "--receipt", "smtp-relay-52", "--submission-key"]
    assert runner.invoke(args=[*args, "wrong-submission"]).exit_code == 1
    fixed = runner.invoke(args=[*args, inspected["key"]])
    assert fixed.exit_code == 0 and json.loads(fixed.output) == {"state": "accepted", "attempts_dispatched": 0}
    assert runner.invoke(args=[*args, inspected["key"]]).exit_code == 1
    after, = report(runner, "inspect-activity-delivery", owner.id, "--delivery", str(ids["unknown"]))
    assert after["state"] == "accepted" and after["attempts"] == 1 and after["receipt"] == "smtp-relay-52"
