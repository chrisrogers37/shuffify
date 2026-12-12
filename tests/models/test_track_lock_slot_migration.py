"""Duplicate copies can each be pinned; rollback keeps one pin per URI."""

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

OLD = "uq_track_lock_workspace_playlist_track"


def test_slot_constraint_upgrade_and_downgrade():
    migration = ScriptDirectory(
        str(Path(__file__).resolve().parents[2] / "migrations")
    ).get_revision("301000000002").module
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE track_locks (id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, "
            "spotify_playlist_id VARCHAR(255) NOT NULL, track_uri VARCHAR(255) NOT NULL, "
            f"position INTEGER NOT NULL, CONSTRAINT {OLD} "
            "UNIQUE (workspace_id, spotify_playlist_id, track_uri))"
        )
        conn.exec_driver_sql("INSERT INTO track_locks VALUES (1, 1, 'p', 'spotify:track:d', 1)")
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            assert conn.exec_driver_sql("SELECT occurrence_added_at FROM track_locks WHERE id = 1").scalar() is None
            conn.exec_driver_sql(
                "INSERT INTO track_locks VALUES (2, 1, 'p', 'spotify:track:d', 4, '2026-12-11 23:42:00')"
            )
            with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
                conn.exec_driver_sql("INSERT INTO track_locks VALUES (3, 1, 'p', 'spotify:track:d', 4, NULL)")
            migration.downgrade()
            assert conn.exec_driver_sql("SELECT id FROM track_locks").all() == [(1,)]
            with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
                conn.exec_driver_sql("INSERT INTO track_locks VALUES (4, 1, 'p', 'spotify:track:d', 9)")
