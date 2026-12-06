"""Durable worker control cannot be converted into a business-service outcome."""

from shuffify.spotify.observation import current_observer


def has_open_read_retry(document):
    retry = (document or {}).get("read_retry")
    return bool(retry and not retry.get("exhausted"))


def read_retry_delay(error, *, include_deadline=True):
    """Recognize safe read exhaustion without treating authorization or quota as transient.

    A database error the dispatch guard raised is transient too: no write it stopped was sent.
    """
    from sqlalchemy.exc import SQLAlchemyError

    from shuffify.spotify.deadline import SpotifyDeadlineError
    from shuffify.spotify.dispatch_guard import raised_by_dispatch_guard
    from shuffify.spotify.exceptions import (
        SpotifyPartialBatchError,
        SpotifyQuotaExceededError,
        SpotifyRateLimitError,
        SpotifyReadTransientError,
        SpotifyWriteUnverifiedError,
    )

    current, seen, delay = error, set(), None
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (SpotifyQuotaExceededError, SpotifyPartialBatchError, SpotifyWriteUnverifiedError)):
            return None
        if isinstance(current, SpotifyRateLimitError):
            delay = max(1, 60 if current.retry_after is None else current.retry_after)
        elif (isinstance(current, SpotifyReadTransientError)
              or isinstance(current, SpotifyDeadlineError) and (include_deadline or raised_by_dispatch_guard(current))
              or isinstance(current, SQLAlchemyError) and raised_by_dispatch_guard(current)):
            delay = 5 if delay is None else delay
        current = current.__cause__ or current.__context__ or getattr(current, "cause", None)
    return delay


def propagate_control(error):
    # Local imports avoid loading the database/operations layer on ordinary Spotify reads.
    from .journal import NeedsAttention, OperationAborted, OperationDeferred
    from .repository import LeaseLost

    current, seen = error, set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (LeaseLost, OperationDeferred, OperationAborted, NeedsAttention)):
            raise current
        current = current.__cause__ or current.__context__ or getattr(current, "cause", None)
    observer = current_observer()
    if (observer is not None and hasattr(observer, 'defer_read')
            and read_retry_delay(error, include_deadline=False) is not None):
        observer.defer_read(error)
    if observer is not None and hasattr(observer, 'check_pending_control'):
        observer.check_pending_control()


def propagate_dispatch_refusal(error, journal):
    """Let the worker defer a refused refresh or pre-send guard check.

    Some commands publish their own terminal outcomes for ordinary read errors.
    Preserve that policy for unresolved writes while letting a safe request wait.
    """
    from shuffify.spotify.dispatch_guard import raised_by_dispatch_guard
    from shuffify.spotify.exceptions import SpotifyRefreshUnavailable

    current, seen = error, set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if (isinstance(current, SpotifyRefreshUnavailable)
                or raised_by_dispatch_guard(current) and read_retry_delay(current) is not None):
            if not journal.has_ambiguous_write():
                raise error
            return
        current = current.__cause__ or current.__context__ or getattr(current, "cause", None)
