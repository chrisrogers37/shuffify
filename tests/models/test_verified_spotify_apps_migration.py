"""Only app IDs previously backed by a connected account and grant survive upgrade."""

import pytest
import sqlalchemy as sa

from tests.models.test_one_workspace_per_spotify_app_schema import REVISION as UNIQUE_APP
from tests.models.test_one_workspace_per_spotify_app_schema import connection_row, seeded
from tests.models.test_rekey_to_workspace_schema import in_scratch_schemas, upgrade

REVISION = "b2c8a94e17f6"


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
    upgrade(connection, REVISION)
    first, replacement, confirmed = connection.execute(rows).mappings().all()
    assert confirmed == before[2]
    for row, account in [(first, None), (replacement, "bound-account")]:
        assert (row["client_id"], row["encrypted_refresh_token"], row["spotify_id"]) == (None, None, account)
        assert (row["status"], row["broken_reason"], row["credential_generation"]) == ("unchecked", None, 5)
    assert list(connection.scalars(sa.select(tables["workspaces"].c.id).order_by("id"))) == [1, 2, 3]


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
