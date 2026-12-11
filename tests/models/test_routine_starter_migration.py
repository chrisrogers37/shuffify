"""Starter schema preserves legacy writes during a compatible rollout."""

from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


@pytest.mark.integration
def test_starter_schema_upgrade_and_downgrade_with_legacy_rows(postgres_url):
    engine = sa.create_engine(postgres_url)
    migrations = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "migrations"))
    migration = migrations.get_revision("301000000001").module
    schema = f"routine_starter_{uuid4().hex}"
    try:
        with engine.connect() as conn, conn.begin() as transaction:
            conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            for table in ("workspaces", "schedules"):
                conn.exec_driver_sql(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
                conn.exec_driver_sql(f"INSERT INTO {table} (id) VALUES (20)")
            conn.exec_driver_sql(
                "CREATE TABLE routine_activation_receipts (id INTEGER PRIMARY KEY, "
                "schedule_id INTEGER NOT NULL, schedule_created_at TIMESTAMP WITH TIME ZONE NOT NULL)"
            )
            conn.exec_driver_sql(
                "INSERT INTO routine_activation_receipts VALUES (20, 20, '2026-12-11 00:00:00+00:00')"
            )
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()
                conn.exec_driver_sql("INSERT INTO schedules (id) VALUES (21)")
                conn.exec_driver_sql(
                    "INSERT INTO routine_activation_receipts (id, schedule_id, schedule_created_at) "
                    "VALUES (21, 21, '2026-12-11 00:00:00+00:00')"
                )
                conn.exec_driver_sql(
                    "INSERT INTO routine_activation_receipts (id, rejection_code) "
                    "VALUES (22, 'starter_due_elapsed')"
                )
                assert conn.exec_driver_sql(
                    "SELECT starter_policy_version, starter_first_due_at FROM schedules ORDER BY id"
                ).all() == [(None, None), (None, None)]
                assert conn.exec_driver_sql(
                    "SELECT target_playlist_id, credential_generation FROM routine_activation_receipts "
                    "WHERE rejection_code IS NULL ORDER BY id"
                ).all() == [(None, None), (None, None)]
                conn.exec_driver_sql(
                    "INSERT INTO routine_starter_visits "
                    "(workspace_id, eligible_at, surface, credential_generation, control_generation) "
                    "VALUES (20, '2026-12-11 00:00:00+00:00', 'library', 0, 0)"
                )
                with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
                    conn.exec_driver_sql(
                        "INSERT INTO routine_starter_visits "
                        "SELECT id + 100, workspace_id, eligible_at, surface, "
                        "credential_generation, control_generation "
                        "FROM routine_starter_visits"
                    )
                conn.exec_driver_sql("DELETE FROM workspaces WHERE id = 20")
                assert conn.exec_driver_sql("SELECT id FROM routine_starter_visits").all() == []
                migration.downgrade()
                assert not sa.inspect(conn).has_table("routine_starter_visits")
                assert conn.exec_driver_sql("SELECT * FROM schedules ORDER BY id").all() == [(20,), (21,)]
                assert conn.exec_driver_sql(
                    "SELECT id, schedule_id FROM routine_activation_receipts ORDER BY id"
                ).all() == [(20, 20), (21, 21)]
            transaction.rollback()
    finally:
        engine.dispose()
