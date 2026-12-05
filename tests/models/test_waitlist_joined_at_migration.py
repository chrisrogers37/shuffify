"""Preserve existing public requests through the off-list admission migration."""

from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


@pytest.mark.parametrize("backend", ["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def test_waitlist_provenance_backfill(backend, request):
    url = request.getfixturevalue("postgres_url") if backend == "postgres" else "sqlite://"
    engine = sa.create_engine(url)
    migrations = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "migrations"))
    try:
        with engine.connect() as conn, conn.begin() as transaction:
            if backend == "postgres":
                schema = f"waitlist_migration_{uuid4().hex}"
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
                conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            with Operations.context(MigrationContext.configure(conn)):
                migrations.get_revision("123000000001").module.upgrade()
                conn.exec_driver_sql(
                    "INSERT INTO waitlist_entries (email, created_at) "
                    "VALUES ('public@example.test', '2026-12-05 00:00:00+00:00')"
                )
                migration = migrations.get_revision("123000000011").module
                migration.upgrade()
                conn.exec_driver_sql(
                    "INSERT INTO waitlist_entries (email, created_at, joined_at) "
                    "VALUES ('invited@example.test', '2026-12-05 00:00:00+00:00', NULL)"
                )
                assert conn.exec_driver_sql(
                    "SELECT email, joined_at = created_at FROM waitlist_entries ORDER BY id"
                ).all() == [("public@example.test", True), ("invited@example.test", None)]
                if backend == "postgres":
                    conn.exec_driver_sql(
                        "INSERT INTO waitlist_entries (email, created_at) VALUES ('rolling@example.test', now())"
                    )
                    assert conn.exec_driver_sql(
                        "SELECT joined_at IS NOT NULL FROM waitlist_entries WHERE email = 'rolling@example.test'"
                    ).scalar_one()
                migration.downgrade()
                assert "joined_at" not in {
                    column["name"] for column in sa.inspect(conn).get_columns("waitlist_entries")
                }
            transaction.rollback()
    finally:
        engine.dispose()
