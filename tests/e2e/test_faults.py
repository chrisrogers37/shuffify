"""A scheduled job when Spotify is busy, out of quota or refusing, against the fake.

The fake answers as Spotify documents for a rate limit and for a spent quota,
and as it answers a refused app, a refused grant and a user who isn't on the
app's list (harness/fake_spotify/faults.py); the app's client and job runner
have to do the rest. Each test runs the schedule through the app
(/schedules/<id>/run, as the Schedules page's Run now does) and checks
Spotify's side in the fake's playlist.
"""

import time

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from config import HarnessConfig
from tests.e2e.conftest import pid, wait_for_queued_operations
from tests.paths import api_path
from tests.routine_flow import create_routine

LONG_HAUL = pid("alice-long-haul")  # 250 tracks: a PUT of 100, then two POSTs


def _daily_shuffle(alice) -> int:
    return create_routine(alice, LONG_HAUL)["id"]


def _last_run(alice, schedule_id) -> dict:
    return alice.ok("get", f"/schedules/{schedule_id}/history")["history"][0]


@pytest.mark.parametrize(
    "fault, code, reason",
    [
        ({"operation": "POST /api/token", "kind": "app_rejected"}, "spotify_app_rejected", "app_rejected"),
        ({"operation": "POST /api/token", "kind": "grant_revoked"}, "spotify_grant_revoked", "access_revoked"),
        ({"operation": "PUT /playlists/{playlist_id}/items", "kind": "user_not_allowed", "playlist_id": LONG_HAUL},
         "spotify_user_not_allowed", "user_not_allowed"),
    ],
    ids=["app-rejected", "grant-revoked", "user-not-allowed"],
)
def test_a_scheduled_shuffle_that_spotify_refuses_says_why_and_breaks_the_app(alice, fake, fault, code, reason):
    """Each refusal ends the run before any write, with its own error code, and
    marks the workspace's Spotify connection broken for its reason, so the
    person's next request is refused. The run is followed in the database.

    The job's client refreshes the stored refresh token before its first
    call, so a token refusal stops it there; the 403 refuses its first write.
    """
    before = fake.uris(LONG_HAUL)
    schedule_id = _daily_shuffle(alice)
    fake.arm(**fault)

    accepted = alice.post(api_path(f"/schedules/{schedule_id}/run"))
    assert accepted.status_code == 202, accepted.text
    wait_for_queued_operations()

    HarnessConfig.assert_safe()
    engine = create_engine(HarnessConfig.SQLALCHEMY_DATABASE_URI, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            run = connection.execute(text("SELECT state, status, journal FROM job_executions WHERE id = :id"),
                                     {"id": accepted.json()["operation_id"]}).one()
            health = connection.execute(text(
                "SELECT status, broken_reason FROM spotify_connections WHERE client_id = :client_id"
            ), {"client_id": alice.client_id}).one()
    finally:
        engine.dispose()
    assert (run.state, run.status) == ("failed", "failed")
    assert run.journal["result"]["operation"]["error_code"] == code
    assert tuple(health) == ("broken", reason)
    refused = alice.get(api_path("/library"))
    assert (refused.status_code, refused.json()["error_code"]) == (401, "spotify_app_broken")
    assert fake.uris(LONG_HAUL) == before
    assert [f["fired"] for f in fake.faults()] == [1]


def test_a_scheduled_shuffle_rides_out_a_rate_limit(alice, fake):
    before = fake.uris(LONG_HAUL)
    schedule_id = _daily_shuffle(alice)
    fake.arm(operation="PUT /playlists/{playlist_id}/items", kind="rate_limit", retry_after=1,
             playlist_id=LONG_HAUL)

    alice.write(f"/schedules/{schedule_id}/run")

    after = fake.uris(LONG_HAUL)
    assert sorted(after) == sorted(before) and after != before
    assert [f["fired"] for f in fake.faults()] == [1]
    assert _last_run(alice, schedule_id)["status"] == "success"


def test_a_scheduled_shuffle_refused_partway_is_rolled_back(alice, fake):
    """Spotify takes the first 100 tracks, then refuses the next batch for
    quota. The job must put the playlist back as it was, not leave it at 100."""
    before = fake.uris(LONG_HAUL)
    schedule_id = _daily_shuffle(alice)
    fake.arm(operation="POST /playlists/{playlist_id}/items", kind="quota", playlist_id=LONG_HAUL)

    operation = alice.queued(f"/schedules/{schedule_id}/run")
    assert operation["state"] == "rolled_back", operation
    outcome = operation["result"]
    assert outcome["success"] is False
    assert outcome["operation"]["aggregate_status"] == "partial"
    assert outcome["operation"]["retryable"] is False
    effect = outcome["operation"]["resources"][0]
    assert effect["status"] == "restored"
    assert effect["current_track_uris"] == before
    assert outcome["result"]["execution_id"] == _last_run(alice, schedule_id)["id"]
    assert fake.uris(LONG_HAUL) == before, "the half-written playlist was not restored"
    assert [f["fired"] for f in fake.faults()] == [1]
    assert _last_run(alice, schedule_id)["status"] == "failed_rolled_back"


def test_a_late_write_requires_review_without_guessing_a_restore(alice, fake):
    """A timed-out write can still land; no settled outcome authorizes a guessed rollback."""
    before = fake.uris(LONG_HAUL)
    schedule_id = _daily_shuffle(alice)
    fake.arm(operation="PUT /playlists/{playlist_id}/items", kind="slow",
             playlist_id=LONG_HAUL, delay=33)
    operation = alice.queued(f"/schedules/{schedule_id}/run")
    assert operation["state"] == "needs_attention", operation
    effect = operation["result"]["operation"]["resources"][0]
    assert effect["status"] == "unknown"
    assert effect["affected_count"] is None
    assert "current_track_uris" not in effect
    expected_prefix = effect["desired_track_uris"][:100]
    deadline = time.monotonic() + 15
    while fake.uris(LONG_HAUL) != expected_prefix and time.monotonic() < deadline:
        time.sleep(.05)
    assert fake.uris(LONG_HAUL) == expected_prefix
    assert fake.uris(LONG_HAUL) != before
    assert _last_run(alice, schedule_id)["status"] == "failed"
    HarnessConfig.assert_safe()
    engine = create_engine(HarnessConfig.SQLALCHEMY_DATABASE_URI, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            journal = connection.execute(text("SELECT journal FROM job_executions WHERE id = :id"),
                                         {"id": operation["id"]}).scalar_one()
        assert [batch["attempts"] for plan in journal["plans"] for batch in plan["batches"]] == [1, 0, 0]
        assert journal["compensation"] == []
    finally:
        engine.dispose()
