"""Duplicate copies can each be pinned; rollback keeps one pin per URI."""

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

OLD = "uq_track_lock_workspace_playlist_track"


@pytest.mark.parametrize("backend", ["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def test_slot_constraint_upgrade_and_downgrade(backend, request):
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "migrations"))
    migration = scripts.get_revision("121000000001").module
    verified = scripts.get_revision("121000000002").module
    assert verified.down_revision == migration.revision
    sqlite = backend == "sqlite"
    engine = sa.create_engine("sqlite://" if sqlite else request.getfixturevalue("postgres_url"))
    try:
        with engine.begin() as conn:
            table_type, id_type = ("TABLE", "INTEGER") if sqlite else ("TEMP TABLE", "SERIAL")
            conn.exec_driver_sql(
                f"CREATE {table_type} track_locks (id {id_type} PRIMARY KEY, workspace_id INTEGER NOT NULL, "
                "spotify_playlist_id VARCHAR(255) NOT NULL, track_uri VARCHAR(255) NOT NULL, "
                f"position INTEGER NOT NULL, CONSTRAINT {OLD} "
                "UNIQUE (workspace_id, spotify_playlist_id, track_uri))"
            )
            insert_pin = (
                "INSERT INTO track_locks (workspace_id, spotify_playlist_id, track_uri, position) "
                "VALUES (1, 'p', 'spotify:track:d', :position) RETURNING id"
            )
            old_id = conn.execute(sa.text(insert_pin), {"position": 1}).scalar_one()

            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()
                assert conn.exec_driver_sql(
                    "SELECT id, occurrence_added_at FROM track_locks"
                ).all() == [(old_id, None)]
                first_id = conn.execute(sa.text(insert_pin), {"position": 4}).scalar_one()
                assert first_id > old_id
                verified.upgrade()
                snapshots = conn.exec_driver_sql("SELECT occurrence_snapshot_id FROM track_locks").scalars().all()
                assert snapshots == [None, None]
                conn.execute(
                    sa.text("UPDATE track_locks SET occurrence_snapshot_id = 'rev' WHERE id = :id"), {"id": first_id},
                )
                retired_id = conn.execute(sa.text(insert_pin), {"position": 5}).scalar_one()
                conn.execute(sa.text("DELETE FROM track_locks WHERE id = :id"), {"id": retired_id})
                verified.downgrade()
                ids = conn.exec_driver_sql("SELECT id FROM track_locks ORDER BY id").scalars().all()
                assert ids == [old_id, first_id]
                conn.exec_driver_sql("DELETE FROM track_locks WHERE position = 4")
                replacement_id = conn.execute(sa.text(insert_pin), {"position": 4}).scalar_one()
                assert replacement_id > retired_id

                with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
                    conn.execute(sa.text(insert_pin), {"position": 4})
                migration.downgrade()
                assert conn.exec_driver_sql("SELECT id FROM track_locks").all() == [(old_id,)]
                with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
                    conn.execute(sa.text(insert_pin), {"position": 9})
    finally:
        engine.dispose()
