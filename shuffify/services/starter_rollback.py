"""Database handoff check before a worker without starter support can take over."""

from sqlalchemy import delete, exists, or_, select, update

from shuffify.models.db import DeferredScheduleFire, JobExecution, Schedule, db
from shuffify.services.operations.repository import ACTIVE_STATES
from shuffify.services.starter_policy import starter_enabled


def prepare_rollback(*, disable=False):
    """Close saved starter schedules and inspect the shared queue without provider calls.

    The operator closes admission on every compatible process before this check.
    Older workers must remain absent until this check succeeds. The API guard
    must remain in service for the entire incompatible window.
    """
    if starter_enabled():
        return {"ready": False, "reason": "starter_admission_open"}

    starters = select(Schedule.id).where(Schedule.starter_policy_version.is_not(None))
    if disable:
        db.session.execute(update(Schedule).where(
            Schedule.starter_policy_version.is_not(None), Schedule.is_enabled.is_(True),
        ).values(is_enabled=False))
        # Disabling supersedes each unadmitted slot. Leave durable executions to
        # compatible workers, including those already leased or recovering.
        db.session.execute(delete(DeferredScheduleFire).where(DeferredScheduleFire.schedule_id.in_(starters)))
        db.session.commit()

    enabled_schedules = exists(starters.where(Schedule.is_enabled.is_(True)))
    deferred_slots = exists().where(DeferredScheduleFire.schedule_id.in_(starters))
    active_executions = exists().where(
        JobExecution.kind == "schedule_run",
        or_(
            JobExecution.schedule_id.in_(starters),
            JobExecution.payload["command"]["starter_attribution"]["policy_version"].as_integer().is_not(None),
        ),
        or_(
            JobExecution.state.in_(ACTIVE_STATES),
            JobExecution.lease_owner.is_not(None),
            JobExecution.lease_expires_at.is_not(None),
        ),
    )
    state = select(enabled_schedules, deferred_slots, active_executions)
    enabled, deferred, outstanding = db.session.execute(state).one()
    return {
        "ready": not (enabled or deferred or outstanding),
        "enabled_schedules": enabled,
        "deferred_slots": deferred,
        "outstanding_executions": outstanding,
    }
