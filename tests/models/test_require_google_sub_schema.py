"""SQLite preserves ambiguous identity data and PostgreSQL removes users by cascade."""

from datetime import datetime, timezone

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.util import CommandError

from tests.models.test_rekey_to_workspace_schema import REVISION as WORKSPACE_REVISION
from tests.models.test_rekey_to_workspace_schema import SCRIPT, build_before, in_scratch_schemas, upgrade

REVISION = "430c4a295400"
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
KEPT, DELETED = 1, 2


def test_the_revision_extends_the_workspace_revision_without_a_fork():
    assert "e6c7f3a92d10" in {revision.revision for revision in SCRIPT.walk_revisions(head=SCRIPT.get_current_head())}
    assert SCRIPT.get_revision(REVISION).down_revision == WORKSPACE_REVISION


def seeded(connection, schema=None, *, second_subject=None):
    """The schema at the workspace revision, with the two people in it."""
    build_before(connection)
    upgrade(connection, WORKSPACE_REVISION)
    metadata = sa.MetaData()
    tables = {
        name: sa.Table(name, metadata, autoload_with=connection, schema=schema)
        for name in ("users", "workspaces", "activity_log", "login_history")
    }
    for person, google_sub in ((KEPT, "google-sub-kept"), (DELETED, second_subject)):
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


def sqlite_data(connection, tables):
    return {name: connection.execute(sa.select(table).order_by(table.c.id)).all() for name, table in tables.items()}


def test_sqlite_refuses_before_deleting_any_login_history_users_or_owned_rows():
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            tables = seeded(connection)
            before = sqlite_data(connection, tables)
            with pytest.raises(CommandError, match="no Google subject.*new, empty SQLite file.*flask create-schema"):
                upgrade(connection, REVISION)
            assert sqlite_data(connection, tables) == before
            columns = {column["name"]: column for column in sa.inspect(connection).get_columns("users")}
            assert columns["google_sub"]["nullable"] is True
    finally:
        engine.dispose()


@pytest.mark.parametrize("enforce_keys", [False, True])
def test_sqlite_keeps_all_rows_with_a_google_subject(enforce_keys):
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            tables = seeded(connection, second_subject="google-second")
            before = sqlite_data(connection, tables)
        with engine.begin() as connection:
            if enforce_keys:
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                with pytest.raises(CommandError, match="cannot safely rebuild the referenced users"):
                    upgrade(connection, REVISION)
            else:
                upgrade(connection, REVISION)
            assert sqlite_data(connection, tables) == before
            columns = {column["name"]: column for column in sa.inspect(connection).get_columns("users")}
            assert columns["google_sub"]["nullable"] == enforce_keys
    finally:
        engine.dispose()


@pytest.mark.integration
def test_the_upgrade_deletes_the_people_without_a_google_subject_on_postgres(postgres_url):
    def upgraded(connection, schema):
        tables = seeded(connection, schema)
        upgrade(connection, REVISION)
        assert owners(connection, tables["users"], "id") == [KEPT]
        assert owners(connection, tables["login_history"], "user_id") == [KEPT]
        assert owners(connection, tables["workspaces"], "user_id") == [KEPT]
        assert owners(connection, tables["activity_log"], "workspace_id") == [KEPT]
        columns = {column["name"]: column for column in sa.inspect(connection).get_columns("users", schema=schema)}
        assert columns["google_sub"]["nullable"] is False

    in_scratch_schemas(postgres_url, upgraded)


def test_the_downgrade_lets_the_subject_be_null_again():
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            seeded(connection, second_subject="google-second")
            upgrade(connection, REVISION)
            with Operations.context(MigrationContext.configure(connection)):
                SCRIPT.get_revision(REVISION).module.downgrade()
            columns = {column["name"]: column for column in sa.inspect(connection).get_columns("users")}
            assert columns["google_sub"]["nullable"] is True
    finally:
        engine.dispose()
