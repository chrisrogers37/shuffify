"""Requiring a Google subject deletes the people without one and keeps everyone else.

The schema is built as the workspace revision leaves it, then two people are
added, each with a workspace, a product row and login history: one signed in
with Google, one without a Google subject. The upgrade deletes the second,
login history first, and leaves the first whole. On PostgreSQL the second
person's workspace and product row go with them, by cascade.
"""

from datetime import datetime, timezone

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from tests.models.test_rekey_to_workspace_schema import REVISION as WORKSPACE_REVISION
from tests.models.test_rekey_to_workspace_schema import SCRIPT, build_before, in_scratch_schemas, upgrade

REVISION = "430c4a295400"
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
KEPT, DELETED = 1, 2


def test_the_revision_extends_the_workspace_revision_without_a_fork():
    assert SCRIPT.get_heads() == ["a088c6ae8a9a"]
    assert SCRIPT.get_revision(REVISION).down_revision == WORKSPACE_REVISION


def seeded(connection, schema=None):
    """The schema at the workspace revision, with the two people in it."""
    build_before(connection)
    upgrade(connection, WORKSPACE_REVISION)
    metadata = sa.MetaData()
    tables = {
        name: sa.Table(name, metadata, autoload_with=connection, schema=schema)
        for name in ("users", "workspaces", "activity_log", "login_history")
    }
    for person, google_sub in ((KEPT, "google-sub-kept"), (DELETED, None)):
        connection.execute(tables["users"].insert(), [{
            "id": person, "google_sub": google_sub, "login_count": 1, "is_active": True,
            "created_at": NOW, "updated_at": NOW,
        }])
        connection.execute(tables["workspaces"].insert(), [{
            "id": person, "user_id": person, "name": "My workspace", "created_at": NOW, "updated_at": NOW,
        }])
        connection.execute(tables["activity_log"].insert(), [{
            "workspace_id": person, "activity_type": "login", "description": "Signed in", "created_at": NOW,
        }])
        connection.execute(tables["login_history"].insert(), [{
            "user_id": person, "logged_in_at": NOW, "login_type": "oauth_initial",
        }])
    return tables


def owners(connection, table, column):
    return sorted(connection.scalars(sa.select(table.c[column])))


def assert_upgraded(connection, tables, *, cascades):
    upgrade(connection, REVISION)

    assert owners(connection, tables["users"], "id") == [KEPT]
    assert owners(connection, tables["login_history"], "user_id") == [KEPT]
    if cascades:
        assert owners(connection, tables["workspaces"], "user_id") == [KEPT]
        assert owners(connection, tables["activity_log"], "workspace_id") == [KEPT]
    else:
        # Without enforced foreign keys the kept person's rows are all still there.
        assert KEPT in owners(connection, tables["workspaces"], "user_id")
        assert KEPT in owners(connection, tables["activity_log"], "workspace_id")
    inspector = sa.inspect(connection)
    columns = {column["name"]: column for column in inspector.get_columns("users", schema=tables["users"].schema)}
    assert columns["google_sub"]["nullable"] is False


def test_the_upgrade_deletes_the_people_without_a_google_subject_on_sqlite():
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            assert_upgraded(connection, seeded(connection), cascades=False)
    finally:
        engine.dispose()


@pytest.mark.integration
def test_the_upgrade_deletes_the_people_without_a_google_subject_on_postgres(postgres_url):
    def upgraded(connection, schema):
        assert_upgraded(connection, seeded(connection, schema), cascades=True)

    in_scratch_schemas(postgres_url, upgraded)


def test_the_downgrade_lets_the_subject_be_null_again():
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            seeded(connection)
            upgrade(connection, REVISION)
            with Operations.context(MigrationContext.configure(connection)):
                SCRIPT.get_revision(REVISION).module.downgrade()
            columns = {column["name"]: column for column in sa.inspect(connection).get_columns("users")}
            assert columns["google_sub"]["nullable"] is True
    finally:
        engine.dispose()
