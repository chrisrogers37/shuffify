"""Only app IDs previously backed by a connected account and grant survive upgrade."""

import pytest
import sqlalchemy as sa

from tests.models.test_one_workspace_per_spotify_app_schema import REVISION as UNIQUE_APP
from tests.models.test_one_workspace_per_spotify_app_schema import connection_row, seeded
from tests.models.test_rekey_to_workspace_schema import in_scratch_schemas, upgrade

CLEANUP_REVISION = "b2c8a94e17f6"
CONSTRAINT_REVISION = "e6c7f3a92d10"
CONSTRAINT = "ck_spotify_connections_app_has_grant"


def assert_cleanup(connection, schema=None):
    tables = seeded(connection, schema)
    upgrade(connection, UNIQUE_APP)
    upgrade(connection, "7c24a910db3e")
    apps = tables["spotify_connections"]
    # All three are possible before this migration. The broken replacement
    # retains its account even though its previous app's grant is gone.
    for workspace_id, fields in [
        (1, dict(status="unchecked", spotify_id=None)),
        (2, dict(status="broken", broken_reason="app_rejected", spotify_id="bound-account")),
        (3, dict(status="broken", broken_reason="access_revoked", spotify_id="verified-account",
                 encrypted_refresh_token="test-ciphertext")),
    ]:
        connection.execute(apps.insert().values(**{
            **connection_row(workspace_id), **fields, "client_id": str(workspace_id) * 32, "credential_generation": 4,
        }))
    rows = sa.select(apps).order_by(apps.c.workspace_id)
    before = connection.execute(rows).mappings().all()
    upgrade(connection, CLEANUP_REVISION)
    first, replacement, confirmed = connection.execute(rows).mappings().all()
    assert confirmed == before[2]
    for row, account in [(first, None), (replacement, "bound-account")]:
        assert (row["client_id"], row["encrypted_refresh_token"], row["spotify_id"]) == (None, None, account)
        assert (row["status"], row["broken_reason"], row["credential_generation"]) == ("unchecked", None, 5)
    assert list(connection.scalars(sa.select(tables["workspaces"].c.id).order_by("id"))) == [1, 2, 3]

    # An old API replaces the app while the database is still at b2, and
    # leaves the account binding in place without a grant for the new ID.
    replacement = apps.update().where(apps.c.workspace_id == 2).values(client_id="4" * 32)
    connection.execute(replacement)
    upgrade(connection, CONSTRAINT_REVISION)
    first, replacement_row, confirmed = connection.execute(rows).mappings().all()
    assert first["credential_generation"] == 5
    assert (replacement_row["client_id"], replacement_row["spotify_id"],
            replacement_row["credential_generation"]) == (None, "bound-account", 6)
    assert confirmed == before[2]

    # Reject both an old initial save and an old replacement that would
    # otherwise clear the verified grant.
    connection.execute(apps.delete().where(apps.c.workspace_id == 1))
    for write in [
        apps.insert().values(**{**connection_row(1), "client_id": "5" * 32}),
        apps.update().where(apps.c.workspace_id == 3).values(
            client_id="6" * 32, status="unchecked", broken_reason=None, encrypted_refresh_token=None,
        ),
    ]:
        with pytest.raises(sa.exc.IntegrityError, match=CONSTRAINT), connection.begin_nested():
            connection.execute(write)
    assert connection.execute(rows.where(apps.c.workspace_id == 3)).mappings().one() == confirmed

    # A verified replacement can claim the released app ID.
    connection.execute(apps.update().where(apps.c.workspace_id == 2).values(
        client_id="4" * 32, status="ok", encrypted_refresh_token="replacement-ciphertext",
    ))


def test_unverified_legacy_ids_are_cleared_on_sqlite():
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            assert_cleanup(connection)
    finally:
        engine.dispose()


@pytest.mark.integration
def test_unverified_legacy_ids_are_cleared_on_postgres(postgres_url):
    in_scratch_schemas(postgres_url, assert_cleanup)
