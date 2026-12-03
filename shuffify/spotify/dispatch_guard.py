"""Context-local authorization immediately before Spotify HTTP attempts."""

from contextlib import ExitStack, contextmanager
from contextvars import ContextVar

from shuffify.spotify.exceptions import SpotifyAuthError, SpotifyReadTransientError


class SpotifyDispatchBlocked(SpotifyAuthError):
    def __init__(self):
        super().__init__("Spotify access for this work has ended.")


class SpotifyDispatchBlockedBeforeSend(SpotifyDispatchBlocked):
    """Authorization failed at a boundary that precedes sending the request."""


class SpotifyDispatchBusy(SpotifyReadTransientError):
    """Another transaction kept the workspace row locked past the dispatch's wait; nothing was sent.

    It is transient: the worker puts the attempt back and defers the run, and
    the web answers 503. ``retry_after`` is the number of seconds to wait.
    """

    def __init__(self, *, retry_after):
        super().__init__("The workspace was busy, so the Spotify request was not sent.")
        self.retry_after = retry_after


@contextmanager
def before_spotify_send():
    """Classify a denial only around work that cannot send the request."""
    try:
        yield
    except SpotifyDispatchBlocked as error:
        raise SpotifyDispatchBlockedBeforeSend() from error


_guard = ContextVar("spotify_dispatch_guard", default=None)
_locked_guard = ContextVar("spotify_locked_dispatch_guard", default=None)


@contextmanager
def guard_spotify_dispatch(check, *, under_lock=None):
    token = _guard.set(check)
    locked = _locked_guard.set(under_lock)
    try:
        yield
    finally:
        _locked_guard.reset(locked)
        _guard.reset(token)


def check_spotify_dispatch():
    check = _guard.get()
    if check is not None:
        check()


def check_spotify_under_lock(storage):
    check = _locked_guard.get()
    if check is not None:
        check(storage)


_wire_guard = ContextVar("spotify_wire_guard", default=None)


@contextmanager
def guard_spotify_wire(reserve):
    token = _wire_guard.set(reserve)
    try:
        yield
    finally:
        _wire_guard.reset(token)


def spotify_wire_is_guarded():
    return _wire_guard.get() is not None


@contextmanager
def authorize_spotify_wire():
    reserve = _wire_guard.get()
    if reserve is None:
        yield
    else:
        with ExitStack() as stack:
            with before_spotify_send():
                stack.enter_context(reserve())
            yield
