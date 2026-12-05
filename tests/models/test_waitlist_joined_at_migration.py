"""Preserve existing public requests through the off-list admission migration."""

from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory


@pytest.mark.parametrize("backend", ["sqlite", pytest.param("postgres", marks=pytest.mark.integration)])
def test_waitlist_provenance_with_existing_invitation_and_previous_writer(backend, request):
    url = request.getfixturevalue("postgres_url") if backend == "postgres" else "sqlite://"
    engine = sa.create_engine(url)
    migrations = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "migrations"))
    try:
        with engine.connect() as conn, conn.begin() as transaction:
            if backend == "postgres":
                schema = f"waitlist_migration_{uuid4().hex}"
                conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
                conn.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
            else:
                conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            with Operations.context(MigrationContext.configure(conn)):
                conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
                migrations.get_revision("123000000001").module.upgrade()
                migrations.get_revision("123000000002").module.upgrade()
                conn.exec_driver_sql(
                    "INSERT INTO waitlist_entries (email, created_at) "
                    "VALUES ('public@example.test', '2026-12-05 00:00:00+00:00')"
                )
                conn.exec_driver_sql(
                    "INSERT INTO waitlist_invitations (id, entry_id, expires_at) "
                    "VALUES ('public-invite', 1, '2026-12-12 00:00:00+00:00')"
                )
                conn.exec_driver_sql(
                    "INSERT INTO invitation_email_outbox (invitation_id, status, updated_at) "
                    "VALUES ('public-invite', 'pending', '2026-12-05 00:00:00+00:00')"
                )
                migration = migrations.get_revision("123000000011").module
                migration.upgrade()
                conn.exec_driver_sql(
                    "INSERT INTO waitlist_entries (email, created_at, created_by_operator) "
                    "VALUES ('invited@example.test', '2026-12-05 00:00:00+00:00', TRUE)"
                )
                conn.exec_driver_sql(
                    "INSERT INTO waitlist_entries (email, created_at) "
                    "VALUES ('rolling@example.test', '2026-12-06 00:00:00+00:00')"
                )
                assert conn.exec_driver_sql(
                    "SELECT email, created_by_operator, joined_at FROM waitlist_entries ORDER BY id"
                ).all() == [
                    ("public@example.test", False, None),
                    ("invited@example.test", True, None),
                    ("rolling@example.test", False, None),
                ]
                migration.downgrade()
                columns = {column["name"] for column in sa.inspect(conn).get_columns("waitlist_entries")}
                assert columns == {"id", "email", "created_at"}
                assert conn.exec_driver_sql(
                    "SELECT e.email, i.id, o.status FROM waitlist_entries AS e "
                    "JOIN waitlist_invitations AS i ON i.entry_id = e.id "
                    "JOIN invitation_email_outbox AS o ON o.invitation_id = i.id"
                ).all() == [("public@example.test", "public-invite", "pending")]
            transaction.rollback()
    finally:
        engine.dispose()
