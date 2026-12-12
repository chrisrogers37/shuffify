"""Prepare a routine shuffle once and apply its frozen ordered intent."""

from copy import deepcopy
from dataclasses import dataclass

from shuffify.schemas.requests import check_row_sources
from shuffify.services.executors.base_executor import JobExecutionError, PlaylistVerificationError
from shuffify.services.live_review_scope import ReviewChanged
from shuffify.services.operations.commands.routine_capture import CaptureRejected, require_review
from shuffify.services.operations.commands.routine_schemas import RoutineConfig, ScheduleRunCommand
from shuffify.services.operations.planner import TRACK_ADDED_AT, content
from shuffify.services.shuffle_service import ShuffleService
from shuffify.services.track_lock_service import ObservedPinRows, TrackLockConflict, pin_slots_need_observation
from shuffify.services.workshop_commit_service import IncompletePlaylistRead, WorkshopCommitService
from shuffify.shuffle_algorithms.registry import ShuffleRegistry
from shuffify.shuffle_algorithms.utils import split_locked_indices
from shuffify.spotify.observation import current_observer

from .resources import protect_verified_resources


@dataclass(frozen=True)
class ShuffleConfig:
    workspace_id: int
    target_playlist_id: str
    algorithm_name: str
    algorithm_params: dict
    locked_positions: dict[int, str]
    captured_config: RoutineConfig | None = None
    reviewed_command: ScheduleRunCommand | None = None


def validate_frozen_legacy_shuffle(prepared, target, locks, *, anchor, plans):
    """Prove that an undispatched shuffle preserves the rows held by its frozen baseline."""
    baseline = prepared["before"][target]
    before = content(baseline)["track_uris"]
    desired = content(prepared["desired"][target])["track_uris"]
    revision = baseline["snapshot_id"]
    if not isinstance(revision, str) or not revision:
        raise ValueError("The frozen shuffle has no playlist revision")
    if plans and anchor is None:
        raise ValueError("The journaled replacement has no baseline")
    if anchor is not None and (anchor["snapshot_id"] != revision or anchor["baseline"]["track_uris"] != before):
        raise ValueError("The frozen shuffle differs from its journal baseline")
    if len(plans) > 1 or any(
        plan["resource"] != target or plan["kind"] != "replace"
        or plan["baseline"]["track_uris"] != before or plan["desired"]["track_uris"] != desired
        for plan in plans
    ):
        raise ValueError("The journaled replacement differs from the frozen shuffle")

    pins = ObservedPinRows(({"uri": uri} for uri in before), revision).resolve_locks(locks)
    if desired == before and not any(plan["batches"] for plan in plans):
        return pins, revision  # A URI-order no-op issues no replacement.
    sources = prepared.get("sources")
    if not isinstance(sources, list) or len(before) != len(desired) or None in sources:
        raise ValueError("The frozen shuffle has no complete source mapping")
    check_row_sources(before, desired, sources)
    if any(sources[position] != position for position in pins):
        raise ValueError("The frozen shuffle moves a locked row")
    return pins, revision


def prepare_shuffle(runtime, config, *, prepare_key):
    """Freeze authorized occurrence metadata and algorithm choices without local or Spotify writes."""
    target = config.target_playlist_id
    if config.workspace_id != runtime.workspace.id or target not in runtime.lease.targets:
        raise ValueError("The shuffle configuration differs from its execution lease")
    if config.algorithm_name not in ShuffleRegistry.get_available_algorithms():
        raise JobExecutionError("A known algorithm is required for shuffle")
    runtime.check_pending_control()
    identity = {"workspace_id": config.workspace_id, "target_playlist_id": target,
                "algorithm_name": config.algorithm_name,
                "algorithm_params": deepcopy(config.algorithm_params),
                "locked_positions": sorted([position, uri] for position, uri in config.locked_positions.items())}
    captured = config.captured_config
    if captured is not None:
        for key in ("dated_locks", "revision_locks", "revision_lock_dates"):
            locks = getattr(captured, key)
            if locks:
                identity[key] = [list(lock) for lock in locks]

    def prepare():
        observed = WorkshopCommitService(runtime.api).read_complete(
            target, runtime.workspace.spotify_connection.spotify_id
        )
        baseline = runtime.read_resource(target)
        baseline_dates = baseline.get(TRACK_ADDED_AT)
        if (list(observed.track_uris) != baseline["track_uris"]
                or observed.snapshot_id != baseline["snapshot_id"]
                or (baseline_dates is not None and observed.track_added_at != baseline_dates)):
            raise IncompletePlaylistRead("Playlist changed during shuffle preparation")
        locked_positions = config.locked_positions
        if captured is not None and pin_slots_need_observation(captured.locks):
            pin_rows = ObservedPinRows(observed.tracks, observed.snapshot_id)
            try:
                pins = pin_rows.resolve_locks(captured.locks)
            except TrackLockConflict as error:
                if config.reviewed_command:
                    raise ReviewChanged() from None
                raise CaptureRejected("configuration_changed", str(error)) from None
            if config.reviewed_command:
                require_review(config.reviewed_command, pins=pins, snapshot_id=observed.snapshot_id)
            locked_positions = {position: uri for position, (uri, _, _) in pins.items()}
        tracks = [
            {**deepcopy(track), "artists": [artist.get("name", "") if isinstance(artist, dict) else artist
                                           for artist in track.get("artists", [])]}
            for track in observed.tracks
        ]
        result = {"tracks_added": 0, "tracks_total": len(tracks)}
        desired = list(observed.track_uris)
        sources = list(range(len(tracks)))
        if tracks:
            _, free = split_locked_indices(tracks, locked_positions)
            if not free:
                result["skipped_reason"] = "all_tracks_locked"
            else:
                desired, sources = ShuffleService.execute_occurrences(
                    config.algorithm_name, tracks, deepcopy(config.algorithm_params),
                    locked_positions=locked_positions,
                )
        if len(sources) != len(tracks) or set(sources) != set(range(len(tracks))):
            raise JobExecutionError("The shuffle result must preserve every track occurrence")
        after = {**deepcopy(baseline), "track_uris": desired}
        if desired != baseline["track_uris"]:
            after.pop(TRACK_ADDED_AT, None)  # Spotify assigns new timestamps on replacement.
        return {"version": 1, "config": identity, "before": {target: baseline}, "desired": {target: after},
                "result": result, "sources": sources,
                "choices": {"algorithm": config.algorithm_name, "params": deepcopy(config.algorithm_params)}}

    prepared = runtime.prepare(prepare_key, prepare)
    if prepared["version"] != 1 or prepared["config"] != identity:
        raise ValueError("The prepared shuffle configuration differs from its command")
    return prepared


def execute_shuffle(runtime, config, *, prepare_key):
    """Return complete before/after resources and counts; the caller commits local effects."""
    prepared = prepare_shuffle(runtime, config, prepare_key=prepare_key)
    if current_observer() is not runtime.journal:
        raise JobExecutionError("Shuffle application requires its operation's journal observer")
    target = config.target_playlist_id
    baseline, desired = prepared["before"][target], prepared["desired"][target]["track_uris"]

    def apply():
        runtime.journal.ensure_replace(target, desired, expected_baseline=baseline)
        runtime.api.update_playlist_tracks(target, desired)
        observed = runtime.read_resource(target)
        expected = {**baseline, "track_uris": desired}
        if content(observed) != content(expected):
            raise PlaylistVerificationError(target, desired, observed["track_uris"],
                                            runtime.operation.schedule_id, "shuffle")
        protect_verified_resources(runtime)
        return observed

    after = runtime.step(prepare_key + ".apply", apply)
    applied = {"before": deepcopy(prepared["before"]), "after": {target: after},
               "result": deepcopy(prepared["result"]), "choices": deepcopy(prepared["choices"])}
    # Older plans did not freeze a row mapping. A URI-order no-op did not move any rows.
    sources = prepared.get("sources")
    if sources is not None and desired != baseline["track_uris"]:
        applied["lock_sources"] = sources
    return applied
