"""Workspace-local withdrawal evidence with no provider data in its public status."""

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased

from shuffify.models.db import JobExecution, SpotifyGrantErasure
from shuffify.models.workspace_control import WorkspaceControl


def withdrawal_outcome_unknown(workspace_id, withdrawal_generation):
    """SQL predicate shared by the status reader and the pre-erasure receipt writer."""
    return select(JobExecution.id).where(
        JobExecution.workspace_id == workspace_id,
        JobExecution.control_generation == withdrawal_generation - 1,
        JobExecution.kind.is_not(None),
        JobExecution.state == "needs_attention",
        JobExecution.journal["result"]["error_code"].as_string() == "spotify_access_ended",
    ).exists()


def read_withdrawal_status(storage, workspace_id):
    """Read settlement and the matching receipt in a single database snapshot."""
    pending = select(JobExecution.id).where(
        JobExecution.workspace_id == workspace_id,
        JobExecution.kind.is_not(None),
        JobExecution.state.in_(("queued", "running", "compensating")),
    ).exists()
    # Abandoning a reconnect advances the disconnected dispatch fence. Only
    # a new withdrawal changes which outcome receipt Activity should show.
    previous = aliased(SpotifyGrantErasure)
    previous_generation = select(func.max(previous.generation)).where(
        previous.workspace_id == workspace_id,
        previous.generation < WorkspaceControl.generation,
    ).correlate(WorkspaceControl).scalar_subquery()
    matching_receipt = or_(
        and_(WorkspaceControl.state == "withdrawn", SpotifyGrantErasure.generation == WorkspaceControl.generation),
        and_(
            WorkspaceControl.state == "disconnected",
            SpotifyGrantErasure.generation == previous_generation,
        ),
    )
    status = storage.execute(select(
        WorkspaceControl.state, pending,
        withdrawal_outcome_unknown(workspace_id, WorkspaceControl.generation), SpotifyGrantErasure.outcome_unknown,
    ).outerjoin(SpotifyGrantErasure, and_(
        SpotifyGrantErasure.workspace_id == WorkspaceControl.workspace_id, matching_receipt,
    )).where(
        WorkspaceControl.workspace_id == workspace_id,
        WorkspaceControl.state.in_(("withdrawn", "disconnected")),
    )).one_or_none()
    if status is None:
        return "none"
    state, unsettled, live_unknown, recorded_unknown = status
    if state == "withdrawn" and unsettled:
        return "pending"
    if recorded_unknown or (state == "withdrawn" and live_unknown):
        return "outcome_unknown"
    return "none"
