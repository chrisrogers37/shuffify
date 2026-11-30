"""A person, their workspace and its Spotify connection, as the tests build them."""

from shuffify.enums import ConnectionStatus
from shuffify.models.db import SpotifyConnection, User, Workspace, db

# The client ID a connection made at sign-in carries, as the test app is configured.
CLIENT_ID = "test_id"


def new_workspace(
    spotify_id="user123",
    display_name="Test User",
    *,
    id=None,
    encrypted_refresh_token=None,
    country=None,
    spotify_product=None,
    spotify_uri=None,
    **person,
):
    """A person, their workspace and a connected Spotify account, not yet in any session.

    ``id`` is the workspace's. ``person`` holds the person's own columns
    (email, profile_image_url, login_count, last_login_at, is_active, ...).
    Adding the workspace to a session adds the person and the connection with it.
    """
    workspace = Workspace(id=id, user=User(display_name=display_name, **person))
    workspace.spotify_connection = SpotifyConnection(
        client_id=CLIENT_ID,
        spotify_id=spotify_id,
        spotify_display_name=display_name,
        country=country,
        spotify_product=spotify_product,
        spotify_uri=spotify_uri,
        encrypted_refresh_token=encrypted_refresh_token,
        status=ConnectionStatus.OK,
    )
    return workspace


def make_workspace(spotify_id="user123", display_name="Test User", *, session=None, **fields):
    """The rows ``new_workspace`` builds, added to ``session`` (the app's by default) and flushed."""
    workspace = new_workspace(spotify_id, display_name, **fields)
    storage = session if session is not None else db.session
    storage.add(workspace)
    storage.flush()
    return workspace


def _query(spotify_id, session):
    query = (session.query(Workspace) if session is not None else Workspace.query).join(
        Workspace.spotify_connection
    )
    return query.filter(SpotifyConnection.spotify_id == spotify_id)


def workspace_of(spotify_id, *, session=None):
    """The workspace a Spotify account is connected to."""
    return _query(spotify_id, session).one()


def workspace_or_none(spotify_id, *, session=None):
    """The workspace a Spotify account is connected to, or None."""
    return _query(spotify_id, session).first()


def add_owners(engine, ids):
    """A person and a workspace under each of these ids, for tests that write rows by owner id alone."""
    ids = sorted(set(ids))
    with engine.begin() as connection:
        connection.execute(User.__table__.insert(), [{"id": workspace_id} for workspace_id in ids])
        connection.execute(Workspace.__table__.insert(), [{"id": i, "user_id": i} for i in ids])
