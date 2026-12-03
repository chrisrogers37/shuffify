"""The harness's check that every Spotify app its database holds is one the fake Spotify registered.

The app calls Spotify as whichever app a workspace saved, so a connection
whose app the fake doesn't know is one the harness should never hold. The e2e
reset (``tests/e2e/conftest.py``) runs it before each test's tables are
emptied, and ``scripts/harness.sh``'s login check runs it as a harness
process: ``python -m harness.connection_check <fake Spotify URL>``, on the
database the harness config names, as the app reads it, once
``HarnessConfig.assert_safe`` has passed.
"""

import sys

import requests
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from config import HarnessConfig


def unregistered_apps(connection, fake_url: str) -> int:
    """How many Spotify connections hold an app the fake Spotify hasn't registered, deleted ones included."""
    response = requests.get(f"{fake_url}/_fake/apps", timeout=10)
    response.raise_for_status()
    registered = {app["client_id"] for app in response.json()}
    saved = connection.execute(text("SELECT client_id FROM spotify_connections WHERE client_id IS NOT NULL")).scalars()
    return sum(1 for client_id in saved if client_id not in registered)


def main(argv) -> int:
    (fake_url,) = argv
    HarnessConfig.assert_safe()
    engine = create_engine(HarnessConfig.SQLALCHEMY_DATABASE_URI, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            count = unregistered_apps(connection, fake_url)
    finally:
        engine.dispose()
    if count:
        print(f"{count} Spotify connection(s) hold an app the fake Spotify has not registered", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
