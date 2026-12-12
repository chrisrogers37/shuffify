"""Prepare a routine shuffle once and apply its frozen ordered intent."""

from copy import deepcopy
from dataclasses import dataclass

from shuffify.services.executors.base_executor import JobExecutionError, PlaylistVerificationError
from shuffify.services.operations.commands.routine_capture import CaptureRejected
from shuffify.services.operations.planner import TRACK_ADDED_AT, content
from shuffify.services.shuffle_service import ShuffleService
from shuffify.services.track_lock_service import ObservedPinRows, occurrence_date_from_spotify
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
    dated_locks: tuple[tuple[int, str, str], ...] = ()
    revision_locks: tuple[tuple[int, str, str], ...] = ()
    revision_lock_dates: tuple[tuple[int, str, str], ...] = ()
    reviewed_slots: bool = False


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
    if config.dated_locks:
        identity["dated_locks"] = [list(lock) for lock in config.dated_locks]
    if config.revision_locks:
        identity["revision_locks"] = [list(lock) for lock in config.revision_locks]
    if config.revision_lock_dates:
        identity["revision_lock_dates"] = [list(lock) for lock in config.revision_lock_dates]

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
        pin_rows = ObservedPinRows(observed.tracks, observed.snapshot_id)
        locked_positions = dict(config.locked_positions)
        resolved_dated = {}
        for position, uri, stamp in config.dated_locks:
            resolved = pin_rows.dated_position(uri, occurrence_date_from_spotify(stamp))
            if (resolved is None or config.locked_positions.get(position) != uri
                    or (config.reviewed_slots and resolved != position)):
                raise CaptureRejected(
                    "configuration_changed",
                    "A dated pin no longer matches a unique playlist row. "
                    "Reload the playlist in Workshop and review the pin.",
                )
            del locked_positions[position]
            resolved_dated[resolved] = uri
        locked_positions.update(resolved_dated)
        revision_dates = {
            (position, uri): occurrence_date_from_spotify(stamp)
            for position, uri, stamp in config.revision_lock_dates
        }
        for position, uri, revision in config.revision_locks:
            date = revision_dates.get((position, uri))
            if (config.locked_positions.get(position) != uri
                    or pin_rows.pin_position(position, uri, date, revision) != position):
                raise CaptureRejected(
                    "configuration_changed",
                    "A revision-bound pin no longer matches its playlist row. "
                    "Remove the affected lock in Workshop, then pin the copy you want.",
                )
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
