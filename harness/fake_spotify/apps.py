"""The Spotify apps the fake knows: what a developer registers on Spotify's dashboard.

Each app has a client ID (32 lowercase hex characters, as Spotify issues
them), the redirect URIs registered for it, and, optionally, the users it
lets in: a development-mode app answers any other user's Web API calls with
403 "User not registered in the Developer Dashboard". There is no client
secret: the app is public, and authorizes with PKCE.

``POST /_fake/apps`` registers an app (or replaces one, deleted or not),
``DELETE /_fake/apps/<client_id>`` marks it deleted, as deleting it on the
dashboard does: its client ID then answers ``invalid_client``. ``GET
/_fake/apps`` lists them. ``/_fake/reset`` leaves the registry alone, so an
app registered when the harness starts stays registered between tests.
"""

import ipaddress
import re
import threading
from dataclasses import dataclass, replace
from typing import Dict, FrozenSet, List, Optional, Union
from urllib.parse import urlsplit

CLIENT_ID = re.compile(r"[0-9a-f]{32}")


@dataclass(frozen=True)
class App:
    client_id: str
    redirect_uris: FrozenSet[str]
    # None: any user. Otherwise only these users' Web API calls are served.
    allowed_users: Optional[FrozenSet[str]] = None
    deleted: bool = False

    def admits(self, user_id: str) -> bool:
        return self.allowed_users is None or user_id in self.allowed_users

    def state(self) -> dict:
        return {
            "client_id": self.client_id,
            "redirect_uris": sorted(self.redirect_uris),
            "allowed_users": None if self.allowed_users is None else sorted(self.allowed_users),
            "deleted": self.deleted,
        }


def allowed_redirect_uri(uri: str) -> bool:
    """Spotify's rule: HTTPS, or HTTP on a loopback IP literal. ``localhost``
    is refused either way, and so is a URI ``urlsplit`` cannot parse."""
    try:
        parts = urlsplit(uri)
    except ValueError:
        return False
    host = parts.hostname or ""
    if host == "localhost":
        return False
    if parts.scheme == "https":
        return True
    try:
        return parts.scheme == "http" and ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse(spec, known_users) -> Union[App, str]:
    """An App from a registration's JSON, or the text saying what is wrong with it."""
    if not isinstance(spec, dict):
        return "an app is a JSON object"
    unknown = set(spec) - {"client_id", "redirect_uris", "allowed_users"}
    if unknown:
        return f"unknown app fields: {', '.join(sorted(unknown))}"
    client_id = spec.get("client_id")
    if not isinstance(client_id, str) or not CLIENT_ID.fullmatch(client_id):
        return "client_id must be 32 lowercase hexadecimal characters"
    uris = spec.get("redirect_uris")
    if not isinstance(uris, list) or not uris or not all(isinstance(uri, str) for uri in uris):
        return "redirect_uris must be a non-empty list of strings"
    refused = [uri for uri in uris if not allowed_redirect_uri(uri)]
    if refused:
        return f"Spotify refuses these redirect URIs: {', '.join(refused)}"
    users = spec.get("allowed_users")
    if users is not None:
        if not isinstance(users, list) or not all(isinstance(user, str) for user in users):
            return "allowed_users must be a list of user ids"
        strangers = sorted(set(users) - set(known_users))
        if strangers:
            return f"no such fake users: {', '.join(strangers)}"
        users = frozenset(users)
    return App(client_id=client_id, redirect_uris=frozenset(uris), allowed_users=users)


class Registry:
    """The registered apps. Thread-safe: the fake serves on several threads."""

    def __init__(self):
        self._lock = threading.Lock()
        self._apps: Dict[str, App] = {}

    def register(self, app: App) -> App:
        with self._lock:
            self._apps[app.client_id] = app
        return app

    def delete(self, client_id: str) -> Optional[App]:
        with self._lock:
            app = self._apps.get(client_id)
            if app is not None:
                app = self._apps[client_id] = replace(app, deleted=True)
        return app

    def live(self, client_id: Optional[str]) -> Optional[App]:
        """The registered, undeleted app with this client ID, or None."""
        with self._lock:
            app = self._apps.get(client_id or "")
        return app if app is not None and not app.deleted else None

    def state(self) -> List[dict]:
        with self._lock:
            return [app.state() for app in self._apps.values()]
