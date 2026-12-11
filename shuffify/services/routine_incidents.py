"""Project committed routine facts into owner Activity. No playlist execution dependencies."""

from datetime import datetime, timezone

from sqlalchemy import func, select, update

from shuffify.models.activity_feed import WorkspaceFeedEvent as Event
from shuffify.models.activity_feed import insert_feed_event
from shuffify.models.db import JobExecution, db
from shuffify.models.routine_slot_fact import RoutineSlotFact as Slot
from shuffify.services.activity_feed import _event_rows

TYPES = {
    "partial": "routine_partial", "unverified": "routine_unverified",
    "busy": "routine_busy", "unchanged": "routine_unchanged_failure",
}
THRESHOLDS = ("busy", "unchanged")


def _root(storage, workspace_id, execution_id):
    return storage.scalar(select(Event).where(
        Event.workspace_id == workspace_id, Event.source_kind == "execution",
        Event.source_id == str(execution_id), Event.transition == "recorded", Event.root_id.is_(None),
    ))


def _transition(storage, root, source, action, *, at=None):
    return insert_feed_event(storage.connection(), workspace_id=root.workspace_id,
                             source_kind="routine_incident", source_id=f"{root.id}.{source.id}",
                             transition=action, type=root.type, occurred_at=at or source.observed_at,
                             root_id=root.id, execution_id=source.id, historical=source.historical or root.historical)


def _open(storage, source):
    root = _root(storage, source.workspace_id, source.id)
    if root is None:
        return None
    if root.state is not None:
        existing = _episode(storage, source)
        if existing:
            return existing
        # A late correction can invalidate the opening on this run. Keep
        # its permanent link and open a distinct episode on newly proven evidence.
        last = storage.scalar(select(func.max(Event.id)).where(
            Event.workspace_id == source.workspace_id, Event.execution_id == source.id,
            Event.transition == "opened",
        ))
        key = f"{source.id}.{source.outcome}.{last or 0}"
        insert_feed_event(storage.connection(), workspace_id=source.workspace_id, source_kind="routine_episode",
                          source_id=key, transition="recorded", type=TYPES[source.outcome], execution_id=source.id,
                          occurred_at=source.observed_at, state="open", historical=source.historical)
        root = storage.scalar(select(Event).where(Event.workspace_id == source.workspace_id,
                                                  Event.source_kind == "routine_episode", Event.source_id == key))
    else:
        root.type, root.state, root.historical = TYPES[source.outcome], "open", source.historical
        storage.flush()
    _transition(storage, root, source, "opened")
    return root


def _scope(source):
    return (Slot.workspace_id == source.workspace_id, Slot.schedule_id == source.schedule_id)


def _slot(storage, source, due):
    if due is None:
        return None
    # Accepted commands supersede skip history for the same original due.
    return storage.scalar(select(Slot).where(*_scope(source), Slot.due == due)
                          .order_by(Slot.accepted.desc(), Slot.id).limit(1))


def _previous(storage, source):
    if not source.cadence:
        return None
    due = storage.scalar(select(Slot.due).where(*_scope(source), Slot.cadence == source.cadence,
                                                Slot.next_due == source.due).order_by(Slot.due.desc()).limit(1))
    return _slot(storage, source, due)


def _episode(storage, source):
    """Find an already supported streak through its opening, first miss or repetition."""
    children = select(Event.root_id).where(
        Event.workspace_id == source.workspace_id, Event.execution_id == source.id,
        Event.source_kind == "routine_incident", Event.transition.in_(("opened", "support", "repeat")),
    )
    corrected = select(Event.root_id).where(Event.workspace_id == source.workspace_id,
                                           Event.source_kind == "routine_incident", Event.transition == "corrected")
    return storage.scalar(select(Event).where(
        Event.id.in_(children), Event.workspace_id == source.workspace_id,
        Event.type == TYPES[source.outcome], Event.id.not_in(corrected),
    ).order_by(Event.id).limit(1))


def _pair(storage, current):
    if current.outcome not in THRESHOLDS:
        return
    previous = _previous(storage, current)
    if (previous is None or previous.outcome != current.outcome or previous.reason != current.reason
            or previous.cadence != current.cadence):
        return
    root = _episode(storage, previous) or _episode(storage, current)
    if root is None:
        root = _open(storage, current)
        if root is None:
            return
        _transition(storage, root, previous, "support")
        # A delayed fact can establish a pair that recovered before this worker saw it.
        success = storage.scalar(select(Slot).where(*_scope(current), Slot.due > current.due,
                                                     Slot.outcome == "success").order_by(Slot.due).limit(1))
        if success is not None:
            root.state = "resolved"
            _transition(storage, root, success, "resolved")
    elif root.execution_id != current.id:
        _transition(storage, root, current, "repeat")


def _reconcile_openings(storage, source):
    originals = select(Slot.id).where(*_scope(source), Slot.due == source.due)
    affected = select(Event.root_id).where(
        Event.workspace_id == source.workspace_id, Event.source_kind == "routine_incident",
        Event.execution_id.in_(originals), Event.transition.in_(("opened", "support", "repeat")),
    )
    for root in storage.scalars(select(Event).where(
        Event.workspace_id == source.workspace_id, Event.id.in_(affected),
    )):
        corrected = storage.scalar(select(Event.id).where(Event.workspace_id == source.workspace_id,
                                                         Event.root_id == root.id, Event.transition == "corrected"))
        if corrected:
            continue
        original = storage.get(Slot, root.execution_id)
        if original is None:
            continue
        current = _slot(storage, original, original.due)
        valid = current and TYPES.get(current.outcome) == root.type and original.id == current.id
        if valid and current.outcome in THRESHOLDS:
            previous = _previous(storage, current)
            valid = previous and (previous.outcome, previous.reason, previous.cadence) == (
                current.outcome, current.reason, current.cadence,
            )
        if valid:
            continue
        if root.type == TYPES["unverified"]:
            # Other unknown writes in a grouped episode remain unknown until
            # their own canonical evidence settles.
            if storage.scalar(select(Slot.id).where(
                Slot.workspace_id == source.workspace_id, Slot.outcome == "unverified",
                Slot.id.in_(select(Event.execution_id).where(Event.workspace_id == source.workspace_id,
                                                            Event.root_id == root.id,
                                                            Event.transition.in_(("opened", "repeat")))),
            ).limit(1)):
                continue
        action = "resolved" if root.type == TYPES["unverified"] and source.outcome in (
            "success", "restored", "partial", "unchanged",
        ) else "corrected"
        _transition(storage, root, source, action)
        root.state = "resolved"
        if root.type in (TYPES["busy"], TYPES["unchanged"]):
            members = select(Event.execution_id).where(Event.workspace_id == root.workspace_id,
                                                      Event.root_id == root.id,
                                                      Event.transition.in_(("opened", "repeat")))
            storage.execute(update(Slot).where(*_scope(source), Slot.id.in_(members),
                                               Slot.due > source.due).values(pending=True))


def _held(storage, source):
    # A shared target can be held by another workspace. Only a local opening
    # may gain a history entry or reveal a link to its underlying operation.
    blocker = storage.scalar(select(Slot).where(Slot.workspace_id == source.workspace_id, Slot.id == source.blocker))
    root = _episode(storage, blocker) if blocker and blocker.outcome in ("partial", "unverified") else None
    if root is not None:
        _transition(storage, root, source, "held")


def _resolve_restored(storage, root, source):
    members = select(Event.execution_id).where(Event.workspace_id == source.workspace_id, Event.root_id == root.id,
                                               Event.transition.in_(("opened", "repeat")))
    outstanding = select(Slot.id).where(Slot.workspace_id == source.workspace_id, Slot.id.in_(members),
                                        Slot.outcome == "unverified", Slot.recovery_execution_id.is_(None))
    if storage.scalar(outstanding.limit(1)) is not None:
        return
    recovered = storage.scalar(select(JobExecution).where(JobExecution.workspace_id == source.workspace_id,
                                                          JobExecution.id == source.recovery_execution_id))
    if recovered is not None:
        root.state = "resolved"
        insert_feed_event(storage.connection(), workspace_id=root.workspace_id, source_kind="routine_incident",
                          source_id=f"{root.id}.{recovered.id}", transition="resolved", type=root.type,
                          occurred_at=recovered.completed_at, root_id=root.id, execution_id=recovered.id,
                          historical=source.historical or root.historical)


def _project(storage, source):
    canonical = _slot(storage, source, source.due)
    if canonical is None or canonical.id != source.id:
        return
    _reconcile_openings(storage, source)
    if source.outcome in ("partial", "unverified"):
        previous = _previous(storage, source) if source.outcome == "unverified" else None
        root = _episode(storage, previous) if previous and previous.outcome == "unverified" else None
        if root is None or root.state != "open":
            root = _open(storage, source)
        else:
            _transition(storage, root, source, "repeat")
        if root:
            if source.outcome == "unverified" and source.recovery_execution_id is not None:
                _resolve_restored(storage, root, source)
            # A held skip in a different routine can be captured and drained first.
            for held in storage.scalars(select(Slot).where(
                Slot.workspace_id == source.workspace_id, Slot.blocker == source.id, Slot.outcome == "held",
            )):
                _held(storage, held)
    elif source.outcome == "held" and source.blocker is not None:
        _held(storage, source)
    elif source.outcome == "success":
        for root in storage.scalars(select(Event).join(Slot, Slot.id == Event.execution_id).where(
            *_scope(source), Event.workspace_id == source.workspace_id, Event.root_id.is_(None),
            Event.type.in_((TYPES["busy"], TYPES["unchanged"])), Event.state == "open", Slot.due < source.due,
        )):
            root.state = "resolved"
            _transition(storage, root, source, "resolved")
    _pair(storage, source)
    successor = _slot(storage, source, source.next_due)
    if successor is not None:
        _pair(storage, successor)


def drain_routine_incidents(storage=None, *, limit=100):
    """Project a bounded batch; the pending source survives a crash before commit."""
    storage = db.session if storage is None else storage
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid routine incident page size")
    # Claim one workspace per transaction. This serializes changes to a streak
    # and links across routines, without locking the scheduler's admission scope.
    owners = storage.scalars(select(Slot.workspace_id).where(Slot.pending.is_(True))
                             .group_by(Slot.workspace_id).order_by(func.min(Slot.id)).limit(limit)).all()
    for owner in owners:
        if storage.get_bind().dialect.name == "postgresql" and not storage.scalar(
            select(func.pg_try_advisory_xact_lock(0x302001, owner))
        ):
            continue
        sources = storage.scalars(select(Slot).where(Slot.workspace_id == owner, Slot.pending.is_(True))
                                  .order_by(Slot.id).limit(limit).with_for_update()).all()
        for source in sources:
            _project(storage, source)
            source.pending = False
        storage.commit()
        return len(sources)
    storage.commit()
    return 0


def review_partial(storage, workspace_id, entry_id, *, now=None):
    query = _event_rows(workspace_id, True).where(
        Event.id == entry_id, Event.root_id.is_(None), Event.type == "routine_partial",
        Event.state.in_(("open", "reviewed")),
    ).with_for_update(of=Event)
    row = storage.execute(query).one_or_none()
    if row is None:
        return False
    root = row.WorkspaceFeedEvent
    if root.state != "reviewed":
        root.state = "reviewed"
        insert_feed_event(storage.connection(), workspace_id=workspace_id, source_kind="owner_review",
                          source_id=str(root.id), transition="reviewed", type=root.type,
                          occurred_at=now or datetime.now(timezone.utc), root_id=root.id, historical=root.historical)
    return True
