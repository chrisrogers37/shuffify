"""Existing workspace and account records survive both directions of the consent migration."""

from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


@pytest.mark.parametrize("backend", ["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def test_consent_revision_keeps_legacy_rows_and_enrolls_nobody(backend, request):
    url = request.getfixturevalue("postgres_url") if backend == "postgres" else "sqlite://"
    engine = sa.create_engine(url)
    migration = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "migrations")).get_revision("302000000004")
    try:
        with engine.begin() as conn:
            if backend == "postgres":
                schema = f"consent_{uuid4().hex}"
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
                conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            else:
                conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.exec_driver_sql("CREATE TABLE users(id INTEGER PRIMARY KEY, email_verified BOOLEAN)")
            conn.exec_driver_sql("CREATE TABLE workspaces(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL "
                                 "REFERENCES users(id) ON DELETE CASCADE)")
            conn.exec_driver_sql("INSERT INTO users VALUES (1, true)")
            conn.exec_driver_sql("INSERT INTO workspaces VALUES (3, 1)")
            with Operations.context(MigrationContext.configure(conn)):
                migration.module.upgrade()
                # Legacy writers can continue to insert users with the old column list.
                conn.exec_driver_sql("INSERT INTO users(id, email_verified) VALUES (2, true)")
                assert not any(conn.exec_driver_sql("SELECT activity_email_claim_current FROM users").scalars())
                for table in ("activity_email_preferences", "activity_email_recipients"):
                    assert conn.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == 0
                migration.module.downgrade()
                assert conn.exec_driver_sql("SELECT * FROM users ORDER BY id").all() == [(1, True), (2, True)]
                assert conn.exec_driver_sql("SELECT * FROM workspaces").all() == [(3, 1)]
            if backend == "postgres":
                conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
    finally:
        engine.dispose()
