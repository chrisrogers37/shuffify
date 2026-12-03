"""Making the client ID unique deletes every Spotify connection and keeps every workspace and person.

The schema is built as the Google subject revision leaves it. Two people each
have a workspace whose Spotify connection carries the same client ID, and a
third has a workspace with no connection. The upgrade deletes both
connections and keeps all three people and workspaces; after it, a second
connection with a client ID already saved is refused.
"""

from datetime import datetime, timezone

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from tests.models.test_rekey_to_workspace_schema import REVISION as WORKSPACE_REVISION
from tests.models.test_rekey_to_workspace_schema import SCRIPT, build_before, in_scratch_schemas, upgrade
from tests.models.test_require_google_sub_schema import REVISION as GOOGLE_SUB_REVISION

REVISION = "a088c6ae8a9a"
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
CLIENT_ID = "0123456789abcdef0123456789abcdef"
PEOPLE = (1, 2, 3)
CONNECTED = (1, 2)


def test_the_revision_extends_the_google_subject_revision_without_a_fork():
    assert "e6c7f3a92d10" in {revision.revision for revision in SCRIPT.walk_revisions(head=SCRIPT.get_current_head())}
    assert SCRIPT.get_revision(REVISION).down_revision == GOOGLE_SUB_REVISION


def seeded(connection, schema=None):
    """The schema at the Google subject revision, with the three people in it."""
    build_before(connection)
    upgrade(connection, WORKSPACE_REVISION)
    upgrade(connection, GOOGLE_SUB_REVISION)
    metadata = sa.MetaData()
    tables = {
        name: sa.Table(name, metadata, autoload_with=connection, schema=schema)
        for name in ("users", "workspaces", "spotify_connections")
    }
    for person in PEOPLE:
        connection.execute(tables["users"].insert(), [{
            "id": person, "google_sub": f"google-sub-{person}", "login_count": 1, "is_active": True,
            "created_at": NOW, "updated_at": NOW,
        }])
        connection.execute(tables["workspaces"].insert(), [{
            "id": person, "user_id": person, "name": "My workspace", "created_at": NOW, "updated_at": NOW,
        }])
    for person in CONNECTED:
        connection.execute(tables["spotify_connections"].insert(), [connection_row(person)])
    return tables


def connection_row(workspace_id):
    return {
        "workspace_id": workspace_id, "client_id": CLIENT_ID, "status": "unchecked",
        "status_changed_at": NOW, "created_at": NOW, "updated_at": NOW,
    }


def ids(connection, table):
    return sorted(connection.scalars(sa.select(table.c.id)))


def assert_upgraded(connection, tables):
    upgrade(connection, REVISION)

    assert ids(connection, tables["spotify_connections"]) == []
    assert ids(connection, tables["users"]) == list(PEOPLE)
    assert ids(connection, tables["workspaces"]) == list(PEOPLE)
    connection.execute(tables["spotify_connections"].insert(), [connection_row(PEOPLE[0])])
    with pytest.raises(IntegrityError, match="client_id"):
        connection.execute(tables["spotify_connections"].insert(), [connection_row(PEOPLE[1])])


def test_the_upgrade_deletes_the_connections_and_keeps_their_owners_on_sqlite():
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            assert_upgraded(connection, seeded(connection))
    finally:
        engine.dispose()


@pytest.mark.integration
def test_the_upgrade_deletes_the_connections_and_keeps_their_owners_on_postgres(postgres_url):
    in_scratch_schemas(postgres_url, lambda connection, schema: assert_upgraded(connection, seeded(connection, schema)))


def test_the_downgrade_refuses():
    with pytest.raises(NotImplementedError):
        SCRIPT.get_revision(REVISION).module.downgrade()
