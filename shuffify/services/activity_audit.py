"""Read-only, workspace-scoped checks against retained Activity sources."""

from datetime import datetime, timezone

from sqlalchemy import func, or_, select

from shuffify.models.activity_feed import OPERATION_TYPES, WorkspaceFeedEvent, is_routine_run
from shuffify.models.db import ActivityLog, JobExecution, SpotifyGrantErasure
from shuffify.services.activity_feed import backfill_watermarks

Event = WorkspaceFeedEvent


def _activity_coverage(storage, owner, page):
    ids = [row.id for row in page]
    rows = storage.execute(select(Event.activity_id, Event.summary_activity_id).where(
        Event.workspace_id == owner, or_(Event.activity_id.in_(ids), Event.summary_activity_id.in_(ids)),
    ))
    covered = {key for row in rows for key in row if key is not None}
    # Earlier summaries can share a single execution root. The live index keeps
    # its most recent receipt; match older logs using their original producer link.
    links = {}
    for activity in page:
        if activity.id in covered:
            continue
        metadata = activity.metadata_json if isinstance(activity.metadata_json, dict) else {}
        routine_log = activity.activity_type in ("schedule_run", "schedule_run_rolled_back")
        key = "execution_id" if routine_log else "operation_id"
        operation = metadata.get(key)
        if type(operation) is int and 0 < operation <= 2_147_483_647:
            links[activity.id] = operation
    if links:
        commands = {row.id: row for row in storage.execute(select(
            JobExecution.id, JobExecution.kind, JobExecution.schedule_id,
        ).join(Event, Event.execution_id == JobExecution.id).where(
            JobExecution.workspace_id == owner, JobExecution.id.in_(links.values()), Event.workspace_id == owner,
            Event.source_kind == "execution", Event.transition == "recorded", Event.root_id.is_(None),
            Event.summary_activity_id.is_not(None),
        ))}
        for activity in page:
            command = commands.get(links.get(activity.id))
            if command is None:
                continue
            routine_summary = activity.activity_type in ("schedule_run", "schedule_run_rolled_back") and (
                is_routine_run(command) or command.kind in ("raid_now", "drip_now", "raid_and_drip")
            )
            if routine_summary or OPERATION_TYPES.get(command.kind) == activity.activity_type:
                covered.add(activity.id)
    return covered


def _inspect_sources(storage, owner, kind, watermark, page_size):
    if kind == "execution":
        model, key = JobExecution, JobExecution.id
        source = select(key, JobExecution.kind, JobExecution.schedule_id).where(or_(
            JobExecution.kind.in_(OPERATION_TYPES), JobExecution.kind.is_(None) & JobExecution.schedule_id.is_not(None),
        ))
    elif kind == "withdrawal":
        model, key = SpotifyGrantErasure, SpotifyGrantErasure.generation
        source = select(key)
    else:
        model, key = ActivityLog, ActivityLog.id
        source = select(key, ActivityLog.metadata_json, ActivityLog.activity_type)
    source = source.where(model.workspace_id == owner, key <= watermark).order_by(key)
    result = {"watermark": watermark, "expected": 0, "represented": 0, "missing": 0, "missing_sample": []}
    after = 0
    while after < watermark:
        page = storage.execute(source.where(key > after).limit(page_size)).all()
        if not page:
            break
        ids = [row[0] for row in page]
        if kind == "activity":
            covered = _activity_coverage(storage, owner, page)
        else:
            covered = {int(value) for value in storage.scalars(select(Event.source_id).where(
                Event.workspace_id == owner, Event.source_kind == kind, Event.transition == "recorded",
                Event.source_id.in_(list(map(str, ids))),
            ))}
        missing = [key for key in ids if key not in covered]
        result["expected"] += len(page)
        result["missing"] += len(missing)
        result["represented"] += len(page) - len(missing)
        result["missing_sample"].extend(missing[:10 - len(result["missing_sample"])])
        after = ids[-1]
    return result


def activity_audit(storage, owner, *, page_size=100):
    from shuffify.models.activity_email import ActivityEmailDelivery as Delivery
    from shuffify.models.routine_slot_fact import RoutineSlotFact as Slot

    bounds = backfill_watermarks(storage, owner)
    sources = {kind: _inspect_sources(storage, owner, kind, end, page_size) for kind, end in bounds.items()}
    roots = func.coalesce(Event.root_id, Event.id)
    duplicate_roots = select(roots).where(Event.workspace_id == owner, Event.transition == "opened").group_by(
        roots).having(func.count() > 1).subquery()
    queue = []
    now = datetime.now(timezone.utc)
    for activity_type, state, count, oldest in storage.execute(select(
        Delivery.activity_type, Delivery.state, func.count(), func.min(Delivery.created_at),
    ).where(Delivery.workspace_id == owner).group_by(Delivery.activity_type, Delivery.state)
        .order_by(Delivery.activity_type, Delivery.state)):
        row = {"type": activity_type, "state": state, "count": count}
        if state in ("pending", "retryable", "unknown"):
            row["oldest_age_seconds"] = max(0, int((now - oldest).total_seconds()))
        queue.append(row)
    return {
        "workspace_id": owner, "dry_run": True, "sources": sources,
        "pending_slot_projections": storage.scalar(select(func.count()).select_from(Slot).where(
            Slot.workspace_id == owner, Slot.pending.is_(True))),
        "duplicate_openings": storage.scalar(select(func.count()).select_from(duplicate_roots)),
        "pending_email_checks": storage.scalar(select(func.count()).select_from(Event).where(
            Event.workspace_id == owner, Event.email_pending.is_(True))),
        "deliveries": queue,
    }


def cancel_activity_backlog(storage, owner):
    """Cancel pre-pause work before enabling the owner channel again."""
    from sqlalchemy import update

    from shuffify.models.routine_slot_fact import RoutineSlotFact as Slot
    from shuffify.services.activity_deliveries import cancel_deliveries

    canceled = cancel_deliveries(storage, owner)
    markers = storage.execute(update(Event).where(
        Event.workspace_id == owner, Event.email_pending.is_(True)).values(email_pending=False)).rowcount
    slots = storage.execute(update(Slot).where(
        Slot.workspace_id == owner, Slot.email_enabled.is_(True)).values(email_enabled=False)).rowcount
    return {"canceled": canceled, "cleared_feed_markers": markers, "cleared_slot_markers": slots}


def export_activity(storage, workspace, *, page_size=100):
    """Stream this feature's owner-visible records for a verified data access request."""
    from shuffify.models.activity_email import ActivityEmailDelivery as Delivery
    from shuffify.services.activity_email import settings
    from shuffify.services.activity_feed import TRANSITIONS, _entry, _event_rows

    if not workspace.user.is_active:
        return
    choices = settings(storage, workspace, available=False)
    yield {"record": "email_settings", "recipient": choices["recipient"], "pending": choices["pending"],
           "enabled_types": [item["value"] for item in choices["types"] if item["enabled"]]}
    # Use Activity's live owner/grant-scoped canonical joins for roots *and*
    # transitions, including records outside the first 100 shown on a deep link.
    base = _event_rows(workspace.id, True)
    watermark = storage.scalar(select(func.max(Event.id)).where(Event.workspace_id == workspace.id)) or 0
    after = 0
    while after < watermark:
        page = storage.execute(base.where(Event.id > after, Event.id <= watermark)
                               .order_by(Event.id).limit(page_size)).all()
        if not page:
            break
        receipts = {d.event_id: d for d in storage.scalars(select(Delivery).where(
            Delivery.workspace_id == workspace.id, Delivery.event_id.in_([r.WorkspaceFeedEvent.id for r in page]),
        ))}
        for row in page:
            event = row.WorkspaceFeedEvent
            after = event.id
            if event.root_id is None:
                yield {"record": "activity", "entry": _entry(row, True)}
            elif event.transition in TRANSITIONS:
                yield {"record": "history", "entry_id": event.root_id,
                       "description": TRANSITIONS[event.transition], "occurred_at": event.occurred_at.isoformat()}
            if event.id in receipts:
                receipt = receipts[event.id]
                yield {"record": "email", "entry_id": event.root_id or event.id, "type": receipt.activity_type,
                       "state": receipt.state, "attempts": receipt.attempts,
                       "accepted_at": receipt.accepted_at.isoformat() if receipt.accepted_at else None}
