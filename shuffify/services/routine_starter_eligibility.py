"""Read plausible starter targets and record the first eligible surface visit."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import NoResultFound

from shuffify.models.db import RoutineStarterVisit, Schedule, db
from shuffify.schemas.playlist_setup_requests import is_playlist_id
from shuffify.services import signed_digest, starter_policy
from shuffify.services.playlist_service import PlaylistService
from shuffify.services.workspace_control import lock_control, read_control, require_current_grant
from shuffify.spotify.api import playlist_item_count
from shuffify.spotify.dispatch_guard import SpotifyDispatchBlocked

STARTER_SURFACES = ("library", "routines")
VISIT_PURPOSE = "shuffify.starter.visit.v1"
VISIT_ASSERTION_AGE_S = 300


def starter_grant(workspace):
    connection = workspace.spotify_connection
    return connection.id, connection.credential_generation, connection.control_generation


def starter_available(storage, workspace_id, grant, *, surface=None, control=None):
    """Check the shared launch conditions, including any surface-specific condition."""
    if not starter_policy.starter_offer_enabled():
        return False
    if (control or read_control(storage, workspace_id)).state != "active":
        return False
    try:
        require_current_grant(*grant, storage=storage, workspace_id=workspace_id)
    except SpotifyDispatchBlocked:
        return False
    return surface != "routines" or storage.scalar(
        select(Schedule.id).where(Schedule.workspace_id == workspace_id).limit(1)
    ) is None


def starter_playlist_candidate(playlist, owner_id):
    """Use list metadata to rule out known unusable targets before detailed review."""
    owner = playlist.get("owner")
    playlist_id = playlist.get("id")
    count = playlist_item_count(playlist, default=None)
    return (
        bool(owner_id) and isinstance(owner, dict) and owner.get("id") == owner_id
        and is_playlist_id(playlist_id)
        and (count is None or count >= 2)
    )


def _visit_binding(workspace_id, grant, surface):
    connection_id, credential_generation, control_generation = grant
    return {
        "workspace_id": workspace_id, "connection_id": connection_id, "surface": surface,
        "credential_generation": credential_generation, "control_generation": control_generation,
    }


def starter_eligibility(api, workspace, surface, grant):
    workspace_id = workspace.id
    owner_id = workspace.spotify_connection.spotify_id
    playlists = PlaylistService(api).get_user_playlists()
    if not starter_available(db.session, workspace_id, grant, surface=surface):
        return {"status": "unavailable"}
    if not any(starter_playlist_candidate(row, owner_id) for row in playlists):
        return {"status": "no_candidate"}
    return {
        "status": "eligible",
        "assertion": signed_digest.issue(VISIT_PURPOSE, _visit_binding(workspace_id, grant, surface)),
    }


def record_starter_visit(workspace_id, grant, surface, assertion):
    """Serialize enrollment with other visits, routine creation and grant controls."""
    storage = db.session
    try:
        control = lock_control(storage, workspace_id)
        binding = _visit_binding(workspace_id, grant, surface)
        if (
            not starter_available(storage, workspace_id, grant, surface=surface, control=control)
            or signed_digest.verify(VISIT_PURPOSE, binding, assertion, max_age_s=VISIT_ASSERTION_AGE_S)
        ):
            return None

        visit = storage.scalar(select(RoutineStarterVisit).where(RoutineStarterVisit.workspace_id == workspace_id))
        if visit is None:
            visit = RoutineStarterVisit(
                workspace_id=workspace_id, surface=surface, eligible_at=datetime.now(timezone.utc),
                credential_generation=grant[1], control_generation=grant[2],
            )
            storage.add(visit)
        result = {"eligible_at": visit.eligible_at.isoformat(), "surface": visit.surface}
        storage.commit()
        return result
    except NoResultFound:
        return None  # The workspace disappeared before its control lock could be acquired.
    finally:
        # Close the transaction on refusals as well as failed writes.
        storage.rollback()
