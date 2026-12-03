"""Workspace-local withdrawal evidence with no provider data in its public status."""

from sqlalchemy import and_, or_, select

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
    matching_receipt = or_(
        and_(WorkspaceControl.state == "withdrawn", SpotifyGrantErasure.generation == WorkspaceControl.generation),
        and_(
            WorkspaceControl.state == "disconnected",
            SpotifyGrantErasure.generation == WorkspaceControl.generation - 1,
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
