"""A duplicate-URI reorder is saved with positional moves that keep every row's added_at."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from requests import Response

from shuffify.models.db import TrackLock, WorkspaceSettings, db
from shuffify.services.operations.history import HistoryStore, get_history_scope
from shuffify.services.operations.journal import OperationAborted
from shuffify.services.operations.planner import advance, plan
from shuffify.services.operations.recovery import reconcile_resource
from shuffify.services.operations.repository import OperationRepository
from shuffify.services.operations.runtime import OperationRuntime
from shuffify.spotify.api import SpotifyAPI
from shuffify.spotify.http_client import SpotifyHTTPClient
from tests.services.test_workshop_commit_service import PlaylistAPI
from tests.workspaces import new_workspace

K, X, H, I = ("spotify:track:" + c * 22 for c in "kxhi")
STAMPS = {"K": "2026-01-01T00:00:00Z", "O": "2026-01-02T00:00:00Z", "H": "2026-01-03T00:00:00Z",
          "I": "2026-01-04T00:00:00Z", "N": "2026-01-05T00:00:00Z"}


class World(PlaylistAPI):
    """Spotify's own semantics: a move carries the row (and its added_at); a replace re-stamps every row."""

    def __init__(self, rows):
        super().__init__([uri for uri, _ in rows])
        self.stamps = [stamp for _, stamp in rows]
        self.requests = []
        self.fail_after = None
        self.apply_moves = True
        self.page_transform = self._stamped

    def _stamped(self, page):
        for index, entry in enumerate(page["items"]):
            entry["added_at"] = self.stamps[page["offset"] + index]
        return page

    def rows(self):
        return list(zip(self.uris, self.stamps))


@pytest.fixture
def queued(db_app):
    workspace = new_workspace(spotify_id="alice")
    db.session.add(workspace)
    db.session.flush()
    db.session.add(WorkspaceSettings(workspace_id=workspace.id, auto_snapshot_enabled=True))
    db.session.commit()
    world = World([(K, STAMPS["K"]), (X, STAMPS["O"]), (H, STAMPS["H"]), (I, STAMPS["I"]), (X, STAMPS["N"])])
    api = object.__new__(SpotifyAPI)
    api._cache, api._user_id = None, None
    api._ensure_valid_token = lambda: None
    api.get_playlist = world.get_playlist
    api.get_playlist_items_raw = world.get_playlist_items_raw
    api._http = SpotifyHTTPClient("fictional-access-token")

    def transport(method, url, **kwargs):
        body = deepcopy(kwargs["json"])
        world.requests.append((method, body))
        response = Response()
        if world.fail_after is not None and len(world.requests) > world.fail_after:
            response.status_code = 400
            response._content = b'{"error":{"message":"Bad request"}}'
            return response
        assert method == "PUT" and url.endswith("/playlists/playlist/items")
        if "range_start" in body:
            if world.apply_moves:
                start, before = body["range_start"], body["insert_before"]
                for rows in (world.uris, world.stamps):
                    row = rows.pop(start)
                    rows.insert(before - 1 if before > start else before, row)
        else:
            world.uris = list(body["uris"])
            world.stamps = ["REPLACED"] * len(world.uris)
        world.revision += 1
        response.status_code = 200
        response._content = json.dumps({"snapshot_id": str(world.revision)}).encode()
        return response

    api._http._session.request = transport
    repository, store, scope = OperationRepository(), HistoryStore(), get_history_scope({})

    def accept(desired, sources, baseline=None, added_at=None):
        command = {"playlist_id": "playlist", "baseline_track_uris": list(world.uris if baseline is None else baseline),
                   "track_uris": desired, "sources": sources}
        if added_at is not None:
            command["baseline_added_at"] = added_at
        operation = repository.enqueue(
            kind="workshop_commit", workspace_id=workspace.id, targets=["playlist"],
            payload={"version": 1, "command": command, "history": store.capture(workspace.id, scope, ["playlist"])},
        )
        return operation, repository.claim(operation_id=operation.id)

    yield SimpleNamespace(
        world=world, workspace=workspace, accept=accept,
        runtime=lambda lease: OperationRuntime(repository, lease, api_factory=lambda _user: api),
    )
    api.close()


def run(runtime):
    from shuffify.services.operations.commands.workshop import workshop_commit

    with runtime.journal.observe():
        return workshop_commit(runtime)


def test_two_positional_writes_reorder_duplicates_and_keep_every_added_at(queued):
    # [K,O,H,I,N] -> [N,O,K,H,I]; O and N share a URI.
    _operation, lease = queued.accept([X, X, K, H, I], [4, 1, 0, 2, 3])
    result = run(queued.runtime(lease))
    assert result.state == "succeeded"
    assert result.result["target_status"] == "saved"
    assert "moved in place" in result.result["message"]
    assert result.result["confirmed_batches"] == result.result["total_batches"] == 2
    assert [body for _, body in queued.world.requests] == [
        {"range_start": 4, "insert_before": 0, "range_length": 1, "snapshot_id": "1"},
        {"range_start": 2, "insert_before": 1, "range_length": 1, "snapshot_id": "2"},
    ]
    assert all(method == "PUT" for method, _ in queued.world.requests)
    assert queued.world.rows() == [(X, STAMPS["N"]), (X, STAMPS["O"]), (K, STAMPS["K"]),
                                   (H, STAMPS["H"]), (I, STAMPS["I"])]


def test_same_uri_only_swap_is_written_not_treated_as_a_no_op(queued):
    queued.world.uris[:] = [X, X]
    queued.world.stamps[:] = [STAMPS["O"], STAMPS["N"]]
    _operation, lease = queued.accept([X, X], [1, 0])
    result = run(queued.runtime(lease))
    assert result.result["target_status"] == "saved"
    assert queued.world.requests == [
        ("PUT", {"range_start": 1, "insert_before": 0, "range_length": 1, "snapshot_id": "1"})]
    assert queued.world.rows() == [(X, STAMPS["N"]), (X, STAMPS["O"])]


def test_swap_of_indistinguishable_copies_is_already_applied(queued):
    queued.world.uris[:] = [X, X]
    queued.world.stamps[:] = [STAMPS["O"], STAMPS["O"]]
    _operation, lease = queued.accept([X, X], [1, 0])
    result = run(queued.runtime(lease))
    assert result.result["target_status"] == "already_applied"
    assert queued.world.requests == []


def test_a_move_spotify_acknowledges_but_did_not_apply_is_not_a_verified_save(queued):
    queued.world.uris[:] = [X, X]
    queued.world.stamps[:] = [STAMPS["O"], STAMPS["N"]]
    queued.world.apply_moves = False
    _operation, lease = queued.accept([X, X], [1, 0])
    with pytest.raises(OperationAborted) as raised:
        run(queued.runtime(lease))
    assert raised.value.result["target_status"] == "unknown"
    assert raised.value.result["error_code"] == "write_unverified"
    outcome = queued.runtime(lease).journal.compensate()
    assert outcome["recovery"]["reason"] == "move_compensation_unsupported"
    assert all("uris" not in body for _, body in queued.world.requests)
    assert queued.world.rows() == [(X, STAMPS["O"]), (X, STAMPS["N"])]


def test_failure_after_one_move_reports_partial_and_compensation_never_replaces(queued):
    queued.world.fail_after = 1
    operation, lease = queued.accept([X, X, K, H, I], [4, 1, 0, 2, 3])
    with pytest.raises(OperationAborted) as raised:
        run(queued.runtime(lease))
    assert raised.value.result["target_status"] == "partial"
    assert raised.value.result["confirmed_batches"] == 1 and raised.value.result["total_batches"] == 2
    queued.world.fail_after = None
    outcome = queued.runtime(lease).journal.compensate()
    assert outcome["state"] == "needs_attention"
    assert outcome["recovery"]["reason"] == "move_compensation_unsupported"
    assert all("uris" not in body for _, body in queued.world.requests)
    assert all(stamp != "REPLACED" for stamp in queued.world.stamps)


def test_unique_uri_reorder_and_legacy_commands_keep_the_replace_write(queued):
    queued.world.uris[:] = [K, H, I]
    queued.world.stamps[:] = [STAMPS["K"], STAMPS["H"], STAMPS["I"]]
    _operation, lease = queued.accept([I, K, H], [2, 0, 1])
    result = run(queued.runtime(lease))
    assert result.result["target_status"] == "saved"
    assert [list(body) for _, body in queued.world.requests] == [["uris"]]


def test_pins_follow_their_own_row_through_positional_moves(queued):
    from shuffify.models.db import TrackLock

    db.session.add(TrackLock(workspace_id=queued.workspace.id, spotify_playlist_id="playlist",
                             track_uri=X, position=4))
    db.session.commit()
    _operation, lease = queued.accept([X, X, K, H, I], [4, 1, 0, 2, 3])
    result = run(queued.runtime(lease))
    assert result.result["target_status"] == "saved"
    assert result.result["bookkeeping"]["locks"] == "completed"
    assert TrackLock.query.filter_by(workspace_id=queued.workspace.id).one().position == 0


def test_planner_advance_matches_the_frozen_moves():
    before = {"track_uris": [K, X, H, I, X], "metadata": {}}
    desired, batches = plan("move", "playlist", before, uris=[X, X, K, H, I], sources=[4, 1, 0, 2, 3])
    assert desired["track_uris"] == [X, X, K, H, I]
    assert len(batches) == 2
    state = before
    for item in batches:
        state = advance(state, item)
    assert state == desired
    with pytest.raises(ValueError):
        plan("move", "playlist", before, uris=[X, X, K, H, I], sources=[0, 1, 2, 3, 4])
    with pytest.raises(ValueError):
        plan("move", "playlist", before, uris=[X, X, K, H, I], sources=None)


@pytest.mark.parametrize("snapshot", ["1", "2"])
def test_dispatched_same_uri_move_is_never_inferred_from_content(snapshot):
    before = {"track_uris": [X, X], "metadata": {}}
    _desired, batches = plan("move", "playlist", before, uris=[X, X], sources=[1, 0])
    batches[0]["state"] = "dispatched"
    resource = {"baseline": before, "snapshot_id": "1"}
    observed = {"track_uris": [X, X], "metadata": {}, "snapshot_id": snapshot, "settled": True}
    acknowledgements, reason = reconcile_resource(resource, batches, observed)
    assert acknowledgements == []
    assert reason in {"snapshot_ambiguous", "external_edit"}


def test_each_positional_put_carries_the_snapshot_its_preflight_verified(queued):
    _operation, lease = queued.accept([X, X, K, H, I], [4, 1, 0, 2, 3], added_at=[
        STAMPS[name] for name in "KOHIN"])
    assert run(queued.runtime(lease)).state == "succeeded"
    snapshots = [body["snapshot_id"] for _, body in queued.world.requests]
    # The second write names the version the first one produced, not the version before both.
    assert len(snapshots) == 2 and snapshots[0] != snapshots[1]
    assert snapshots[1] == str(int(snapshots[0]) + 1)
    assert [{k: v for k, v in body.items() if k != "snapshot_id"} for _, body in queued.world.requests] == [
        {"range_start": 4, "insert_before": 0, "range_length": 1},
        {"range_start": 2, "insert_before": 1, "range_length": 1},
    ]


def test_a_copy_swap_between_preview_and_save_is_refused_without_writes(queued):
    queued.world.uris[:] = [K, X, X]
    queued.world.stamps[:] = [STAMPS["K"], STAMPS["N"], STAMPS["O"]]  # copies swapped since the draft loaded [K, O, N]
    _operation, lease = queued.accept([X, X, K], [1, 2, 0], added_at=[STAMPS["K"], STAMPS["O"], STAMPS["N"]])
    with pytest.raises(OperationAborted) as raised:
        run(queued.runtime(lease))
    assert raised.value.result["error_code"] == "stale_draft"
    assert raised.value.result["target_status"] == "not_written"
    assert queued.world.requests == []


def test_an_exact_independent_application_is_already_applied(queued):
    queued.world.uris[:] = [X, X]
    queued.world.stamps[:] = [STAMPS["N"], STAMPS["O"]]
    _operation, lease = queued.accept([X, X], [1, 0], added_at=[STAMPS["N"], STAMPS["O"]][::-1])
    result = run(queued.runtime(lease))
    assert result.result["target_status"] == "already_applied"
    assert queued.world.requests == []


def test_unknown_metadata_must_still_match(queued):
    queued.world.uris[:] = [X, X]
    queued.world.stamps[:] = [STAMPS["O"], STAMPS["N"]]
    _operation, lease = queued.accept([X, X], [1, 0], added_at=[None, None])
    with pytest.raises(OperationAborted) as raised:
        run(queued.runtime(lease))
    assert raised.value.result["error_code"] == "stale_draft"
    assert queued.world.requests == []


def test_legacy_commands_without_baseline_added_at_keep_working(queued):
    queued.world.uris[:] = [X, X]
    queued.world.stamps[:] = [STAMPS["O"], STAMPS["N"]]
    _operation, lease = queued.accept([X, X], [1, 0])  # no baseline_added_at: queued before this existed
    assert run(queued.runtime(lease)).result["target_status"] == "saved"
    assert len(queued.world.requests) == 1


def test_baseline_added_at_must_match_the_baseline_length():
    from shuffify.schemas.requests import WorkshopCommitRequest

    with pytest.raises(ValueError):
        WorkshopCommitRequest(baseline_track_uris=[X, X], track_uris=[X, X], baseline_added_at=["a"])


def test_a_positional_save_does_not_advertise_restore(queued):
    from shuffify.services.operations.restoration import RestoreUnavailable, capture_restore

    queued.world.fail_after = 1
    operation, lease = queued.accept([X, X, K, H, I], [4, 1, 0, 2, 3])
    with pytest.raises(OperationAborted):
        run(queued.runtime(lease))
    queued.runtime(lease).journal.compensate()
    row = OperationRepository().get(operation.id) if hasattr(OperationRepository, "get") else operation
    with pytest.raises(RestoreUnavailable):
        capture_restore(row, queued.workspace.id)
