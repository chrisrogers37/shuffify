"""Pin identity across verified restoration and incremental playlist writes."""

from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session

from shuffify.models.db import TrackLock, db
from tests.services.operations.test_crash_recovery import uri
from tests.services.operations.test_restore_command import restoration as restoration
from tests.services.operations.test_routine_commands import routine as routine
from tests.services.operations.test_unarchive_command import move as move
from tests.workspaces import session_values

OLD = "2026-01-01T00:00:00Z"
NEW = "2026-02-01T00:00:00Z"


def pin(workspace_id, playlist, number, position, date=OLD):
    lock = TrackLock(workspace_id=workspace_id, spotify_playlist_id=playlist, track_uri=uri(number),
                     position=position, occurrence_added_at=datetime.fromisoformat(date))
    db.session.add(lock)
    db.session.commit()
    return lock.id


@pytest.fixture
def dates_after_writes(routine, monkeypatch):  # noqa: F811
    """Serve the supplied timestamps on subsequent Spotify playlist-items reads."""
    dates = {}
    dispatch = routine.world.dispatch

    def send(method, path, body):
        result = dispatch(method, path, body)
        if (method, path) in dates:
            routine.world.playlists[path.split("/")[2]]["track_added_at"] = dates[method, path]
        return result

    monkeypatch.setattr(routine.world, "dispatch", send)
    return dates


def test_restore_rebinds_only_survivors_proven_by_both_observations(restoration, dates_after_writes):  # noqa: F811
    target = restoration.world.playlists["target"]
    target.update(track_uris=[uri(2), uri(1), uri(1)], track_added_at=[OLD] * 3, snapshot_id="reviewed")
    survivor = pin(restoration.workspace.id, "target", 2, 0)
    ambiguous = pin(restoration.workspace.id, "target", 1, 1)
    absent_before = pin(restoration.workspace.id, "target", 3, 2)
    dates_after_writes["PUT", "/playlists/target/items"] = [NEW] * 3

    finished, completed = restoration.run_restore(restoration.enqueue_restore())
    assert finished and completed.state == "succeeded"
    assert target["track_uris"] == [uri(1), uri(2), uri(3)]
    with Session(db.engine) as storage:
        saved = storage.get(TrackLock, survivor)
        assert (saved.position, saved.occurrence_added_at) == (1, datetime.fromisoformat(NEW))
        assert storage.get(TrackLock, ambiguous) is None
        assert storage.get(TrackLock, absent_before) is None
    assert completed.journal["result"]["bookkeeping"]["locks"] == {"target": 1}


def test_unarchive_keeps_existing_copies_on_append_and_removal(move, dates_after_writes):  # noqa: F811
    target, archive = move.world.playlists["target"], move.world.playlists["archive"]
    target["track_added_at"] = [OLD] * 3
    archive.update(track_uris=[uri(1), uri(6), uri(6)], track_added_at=[OLD] * 3)
    original = pin(move.workspace.id, "target", 1, 0)
    second = pin(move.workspace.id, "archive", 6, 2)
    dates_after_writes["POST", "/playlists/target/items"] = [OLD] * 4
    dates_after_writes["DELETE", "/playlists/archive/items"] = [OLD] * 2

    assert move.run_move(move.enqueue_move(values=(1,))).state == "succeeded"
    assert target["track_uris"] == [uri(1), uri(2), uri(3), uri(1)]
    assert archive["track_uris"] == [uri(6), uri(6)]
    with Session(db.engine) as storage:
        for lock_id, position in ((original, 0), (second, 1)):
            saved = storage.get(TrackLock, lock_id)
            assert (saved.position, saved.occurrence_added_at) == (position, datetime.fromisoformat(OLD))


@pytest.mark.parametrize("kind", ["drip", "rotate"])
def test_routine_keeps_the_second_identically_dated_copy(routine, dates_after_writes, kind):  # noqa: F811
    target = routine.world.playlists["target"]
    target.update(track_uris=[uri(1), uri(2), uri(2)], track_added_at=[OLD] * 3)
    second = pin(routine.workspace.id, "target", 2, 2)
    if kind == "drip":
        dates_after_writes["POST", "/playlists/target/items"] = [NEW] * 2 + [OLD] * 3
        expected = [uri(4), uri(4), uri(1), uri(2), uri(2)]
    else:
        dates_after_writes["DELETE", "/playlists/target/items"] = [OLD] * 2
        expected = [uri(2), uri(2)]

    row, _ = routine.enqueue(kind, params={"target_size": 2} if kind == "rotate" else {})
    assert routine.run(row).state == "succeeded"
    assert target["track_uris"] == expected
    with Session(db.engine) as storage:
        saved = storage.get(TrackLock, second)
        assert (saved.position, saved.occurrence_added_at) == (len(expected) - 1, datetime.fromisoformat(OLD))


@pytest.mark.parametrize("after_date", [None, OLD, NEW])
def test_drip_checks_the_postwrite_date_of_a_mapped_unique_row_with_no_prewrite_date(
    routine, dates_after_writes, after_date,  # noqa: F811
):
    target = routine.world.playlists["target"]
    target.update(track_uris=[uri(1), uri(2)], track_added_at=[OLD, None])
    original = pin(routine.workspace.id, "target", 2, 1)
    dates_after_writes["POST", "/playlists/target/items"] = [NEW, NEW, OLD, after_date]
    row, _ = routine.enqueue("drip")

    assert routine.run(row).state == "succeeded"
    assert target["track_uris"] == [uri(4), uri(4), uri(1), uri(2)]
    with Session(db.engine) as storage:
        saved = storage.get(TrackLock, original)
        if after_date == NEW:
            assert saved is None
        else:
            assert (saved.position, saved.occurrence_added_at) == (3, datetime.fromisoformat(OLD))


@pytest.mark.parametrize(("source", "after_date"), [
    ("verified", None),
    ("verified", OLD),
    ("legacy", None),
    ("external_revision", None),
])
def test_drip_keeps_a_verified_undated_copy_only_from_its_own_revision(routine, dates_after_writes, source, after_date):
    duplicate = uri(2)
    target = routine.world.playlists["target"]
    target.update(track_uris=[duplicate, duplicate], track_added_at=[OLD, None], snapshot_id="reviewed")
    client = routine.app.test_client()
    with client.session_transaction() as session:
        session.update(session_values(routine.workspace))
    body = {"track_uri": duplicate, "position": 1}
    if source != "legacy":
        body.update(added_at=None, expected_snapshot_id="reviewed")
    with patch("shuffify.routes.require_auth", return_value=routine.factory(routine.workspace)):
        reply = client.post("/api/workshop/target/locks/toggle", json=body)
    assert reply.status_code == 200, reply.json
    original = reply.json["lock"]
    assert original.get("occurrence_snapshot_id") == (None if source == "legacy" else "reviewed")
    if source == "external_revision":
        target["snapshot_id"] = "external"
    dates_after_writes["POST", "/playlists/target/items"] = [NEW, NEW, OLD, after_date]

    row, _ = routine.enqueue("drip")
    assert routine.run(row).state == "succeeded"
    assert target["track_uris"] == [uri(4), uri(4), duplicate, duplicate]

    with Session(db.engine) as storage:
        saved = storage.get(TrackLock, original["id"])
        if source == "verified":
            assert saved.position == 3
            if after_date is None:
                assert saved.occurrence_added_at is None
                assert saved.occurrence_snapshot_id == target["snapshot_id"] != "reviewed"
            else:
                assert saved.occurrence_added_at == datetime.fromisoformat(after_date)
                assert saved.occurrence_snapshot_id is None
        else:
            assert saved is None


def test_scheduled_shuffle_refuses_a_pin_from_a_different_revision(routine):
    target = routine.world.playlists["target"]
    target.update(track_uris=[uri(1), uri(1), uri(2)], track_added_at=[OLD, None, OLD], snapshot_id="reviewed")
    db.session.add(TrackLock(
        workspace_id=routine.workspace.id, spotify_playlist_id="target", track_uri=uri(1),
        position=1, occurrence_snapshot_id="reviewed",
    ))
    db.session.commit()
    row, command = routine.enqueue("shuffle")
    assert command.config.revision_locks == ((1, uri(1), "reviewed"),)
    target["snapshot_id"] = "external"
    completed = routine.run(row)
    assert completed.state == "failed"
    assert completed.journal["result"]["error_code"] == "configuration_changed"
    assert completed.journal["plans"] == []
