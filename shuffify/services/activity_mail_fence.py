"""Serialize owner mail with changes that revoke the right to submit it."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Lock

from sqlalchemy import func, select, update
from sqlalchemy.exc import TimeoutError as SQLTimeout
from sqlalchemy.orm import Session

from shuffify.models.activity_email import UNSUBMITTED, ActivityEmailDelivery, ActivityEmailRecipient
from shuffify.models.db import db
from shuffify.services.base import begin_sqlite_write, lock_not_available

_MAIL_NAMESPACE = 0x4D41494C
_SQLITE_WAIT_SECONDS = 10
_memory_mail = Lock()


def _sqlite_busy(error):
    return (getattr(error, "sqlite_errorcode", 0) & 0xff) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def mail_lock_busy(error):
    return lock_not_available(error) or _sqlite_busy(error.orig)


@contextmanager
def _sqlite_fence(engine, workspace_id, *, wait):
    # SQLite's writer lock would also stop playlist work during SMTP. File-backed
    # deployments share this mail-only lock across processes. In-memory test
    # databases need only a mutex. Neither holds the application database during I/O.
    database = engine.url.database
    if database in (None, "", ":memory:"):
        acquired = _memory_mail.acquire(timeout=_SQLITE_WAIT_SECONDS if wait else 0)
        if wait and not acquired:
            raise SQLTimeout("Owner mail is still in flight")
        try:
            yield acquired
        finally:
            if acquired:
                _memory_mail.release()
        return

    path = Path(f"{database}.activity-mail-{workspace_id}.lock")
    with closing(sqlite3.connect(path, timeout=_SQLITE_WAIT_SECONDS if wait else 0)) as fence:
        try:
            fence.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            if not _sqlite_busy(error):
                raise
            if wait:
                raise SQLTimeout("Owner mail is still in flight") from None
            yield False
            return
        yield True
    # Lifecycle writers still own the application database writer. No other
    # contender can open the old file here. Erasure leaves no owner lock file.
    if wait:
        path.unlink(missing_ok=True)


@contextmanager
def try_mail_submission(workspace_id):
    """Take the independent mail fence without waiting while preparation owns SQL rows."""
    if db.engine.dialect.name == "postgresql":
        with Session(db.engine) as fence, fence.begin():
            yield fence.scalar(select(func.pg_try_advisory_xact_lock(_MAIL_NAMESPACE, workspace_id)))
    else:
        with _sqlite_fence(db.engine, workspace_id, wait=False) as acquired:
            yield acquired


def fence_mail_change(storage, workspace_id):
    """A lifecycle writer already owns the account, workspace or affected incident root.

    New submissions recheck under those rows. Wait only for a submission that
    already crossed its preparation transaction. SQLite's writer covers the
    remainder of the change once existing provider I/O has finished.
    """
    # Most workspaces have never enrolled a recipient. No submission for
    # them can pass preparation, including while owner mail is disabled.
    if storage.scalar(select(ActivityEmailRecipient.workspace_id).where(
            ActivityEmailRecipient.workspace_id == workspace_id)) is None:
        return
    if storage.get_bind().dialect.name == "postgresql":
        storage.execute(select(func.pg_advisory_xact_lock(_MAIL_NAMESPACE, workspace_id)))
    else:
        begin_sqlite_write(storage)
        with _sqlite_fence(storage.get_bind(), workspace_id, wait=True):
            pass


def cancel_deliveries(storage, workspace_id, *, activity_type=None, event_ids=None):
    """Cancel a workspace's unsubmitted mail in the caller's transaction."""
    fence_mail_change(storage, workspace_id)
    query = update(ActivityEmailDelivery).where(ActivityEmailDelivery.workspace_id == workspace_id,
                                                ActivityEmailDelivery.state.in_(UNSUBMITTED))
    if activity_type is not None:
        query = query.where(ActivityEmailDelivery.activity_type == activity_type)
    if event_ids is not None:
        query = query.where(ActivityEmailDelivery.event_id.in_(event_ids))
    return storage.execute(query.values(state="canceled").execution_options(synchronize_session=False)).rowcount
