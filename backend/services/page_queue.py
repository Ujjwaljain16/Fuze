"""Saved pages wait their turn in Postgres.

A page that went through RQ cost about 200 Redis commands, and the free Redis plan allows 500,000 a month: a few
large Chrome imports would use it up, and then nothing could be queued until the month ended. The rows are in the
database anyway, so saved_content is the queue: import_queued_at is set while a bookmark waits, and queued_for says
what for. page_worker.py takes pages people just saved first, then one imported page from each waiting user in turn,
so a big import holds up neither a single save nor a small import. The AI descriptions wait here too, and are
written in a thread of their own.

A bookmark leaves the queue before it is processed. If the process dies meanwhile, the row is PENDING like any
other and the pipeline reconciler queues it again, through RQ, so that a page still gets read when this worker is
the thing that is broken.
"""
import select
import signal
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Any, Dict, NamedTuple, Optional, Set

from sqlalchemy import and_, case, func, or_, text

from core.logging_config import get_logger

logger = get_logger(__name__)

# What a saved bookmark waits for (saved_content.queued_for). An imported one has neither: it waits to be fetched.
FETCH = 'fetch'
INDEX = 'index'                # its text is here already: the extension sent it, or a note changed
DESCRIBE = 'describe'          # indexed, and Gemini has yet to say what it is about

CHANNEL = 'page_queue'
PAGE_TIMEOUT_SECONDS = 600     # what an RQ job gets for the same work
IDLE_SECONDS = 10              # look again this often even when nothing woke us
CACHE_CLEAR_SECONDS = 30
RESTART_AFTER = 500            # bookmarks; a fresh process gives back whatever the page parsers kept
# The reconciler takes over a bookmark that has waited this long, in case no page worker runs on this host.
GIVE_UP_AFTER = timedelta(days=1)          # imported
GIVE_UP_ON_SAVE_AFTER = timedelta(hours=1)


class Waiting(NamedTuple):
    id: int
    url: str
    user_id: int
    queued_for: Optional[str]

    @property
    def imported(self) -> bool:
        return self.queued_for is None


class _Work:
    """The bookmark being processed by this worker."""

    def __init__(self, bookmark: Waiting):
        self.imported = bookmark.imported
        self.embed = bookmark.queued_for == INDEX


_description_waiting = threading.Event()   # set in this process only; another process's are found within IDLE_SECONDS
_work: ContextVar[Optional[_Work]] = ContextVar('page_queue_work', default=None)


def importing() -> bool:
    work = _work.get()
    return work is not None and work.imported


def embed_after_fetch() -> bool:
    """In the page worker, note that the bookmark in hand needs its embedding. False anywhere else."""
    work = _work.get()
    if work is None:
        return False
    work.embed = True
    return True


def wake(session) -> None:
    """Tell the page worker to look, once this session commits."""
    if session.get_bind().dialect.name == 'postgresql':
        session.execute(text("SELECT pg_notify(:channel, '')"), {'channel': CHANNEL})


def add(bookmark_id: int, queued_for: Optional[str]) -> bool:
    """Queue a saved bookmark ahead of the imports, or among them with `queued_for` None. False when that failed
    and the caller has to use RQ."""
    from models import SavedContent
    from uow.unit_of_work import UnitOfWork
    needs_fetch = and_(SavedContent.import_queued_at.isnot(None),
                       func.coalesce(SavedContent.queued_for, FETCH) == FETCH)
    try:
        with UnitOfWork() as uow:
            uow.session.query(SavedContent).filter(SavedContent.id == bookmark_id).update(
                {SavedContent.queued_for: case((needs_fetch, FETCH), else_=queued_for),
                 SavedContent.import_queued_at: datetime.utcnow()}, synchronize_session=False)
            wake(uow.session)
        return True
    except Exception:
        # A worker on another host may run this before the migration that adds the column.
        logger.exception("page_not_queued", extra={"bookmark_id": bookmark_id})
        return False


def add_description(bookmark_id: int) -> None:
    """Queue the AI description of an indexed bookmark, unless the bookmark waits to be read or indexed again:
    that ends in a description of its own. If this fails, the reconciler queues it later."""
    from models import SavedContent
    from uow.unit_of_work import UnitOfWork
    try:
        with UnitOfWork() as uow:
            uow.session.query(SavedContent).filter(
                SavedContent.id == bookmark_id, SavedContent.import_queued_at.is_(None)).update(
                {SavedContent.queued_for: DESCRIBE, SavedContent.import_queued_at: datetime.utcnow()},
                synchronize_session=False)
        _description_waiting.set()
    except Exception:
        logger.exception("description_not_queued", extra={"bookmark_id": bookmark_id})


def given_up_on(now: datetime):
    """SQL: this bookmark is not waiting here, or has waited so long that nobody is taking it."""
    from models import SavedContent
    return or_(SavedContent.import_queued_at.is_(None),
               SavedContent.import_queued_at < now - GIVE_UP_AFTER,
               and_(SavedContent.queued_for.isnot(None), SavedContent.import_queued_at < now - GIVE_UP_ON_SAVE_AFTER))


def hand_over(bookmark_id: int) -> None:
    """Take a bookmark off this queue, because RQ is about to process it."""
    from models import SavedContent
    from uow.unit_of_work import UnitOfWork
    with UnitOfWork() as uow:
        uow.session.query(SavedContent).filter(SavedContent.id == bookmark_id).update(
            {SavedContent.import_queued_at: None, SavedContent.queued_for: None}, synchronize_session=False)


def _try_again_later(bookmark_id: int) -> None:
    """An error of ours says nothing about the page, so leave it to the reconciler's retries."""
    from models import SavedContent
    from uow.unit_of_work import UnitOfWork
    with UnitOfWork() as uow:
        uow.session.query(SavedContent).filter(SavedContent.id == bookmark_id, SavedContent.scrape_status == 'FAILED').update(
            {SavedContent.scrape_status: 'FAILED_FETCH'}, synchronize_session=False)


def claim_next(after_user: int = 0, describe: bool = False) -> Optional[Waiting]:
    """Take the oldest waiting bookmark of the next user after `after_user`, going round all waiting users:
    first those with a page they just saved, then those with an import. With `describe`, take from those
    waiting for a description instead."""
    from models import SavedContent, db
    while True:
        row = (db.session.query(SavedContent.id, SavedContent.url, SavedContent.user_id, SavedContent.queued_for)
               .filter(SavedContent.import_queued_at.isnot(None),
                       SavedContent.queued_for == DESCRIBE if describe
                       else SavedContent.queued_for.is_distinct_from(DESCRIBE))
               .order_by(SavedContent.queued_for.is_(None), SavedContent.user_id <= after_user,
                         SavedContent.user_id, SavedContent.id)
               .first())
        if row is None:
            db.session.rollback()
            return None
        changes: Dict[Any, Any] = {SavedContent.import_queued_at: None, SavedContent.queued_for: None}
        if not describe:
            changes[SavedContent.scraped_at] = datetime.utcnow()  # tells the reconciler it is being worked on
        taken = (db.session.query(SavedContent)
                 .filter(SavedContent.id == row.id, SavedContent.import_queued_at.isnot(None),
                         SavedContent.queued_for.is_not_distinct_from(row.queued_for))
                 .update(changes, synchronize_session=False))
        db.session.commit()
        if taken:
            return Waiting(*row)


@contextmanager
def _time_limit(seconds: int):
    from rq.timeouts import JobTimeoutException, TimerDeathPenalty, UnixSignalDeathPenalty
    penalty = UnixSignalDeathPenalty if hasattr(signal, 'SIGALRM') else TimerDeathPenalty
    with penalty(seconds, JobTimeoutException):
        yield


def process(bookmark: Waiting) -> None:
    """Fetch and index one bookmark. Its AI description is queued next: right away for a page someone just saved,
    at the reconciler's pace for an import."""
    from services import bookmark_processing_service as pipeline
    from services.task_queue import enqueue_bookmark_processing
    work = _Work(bookmark)
    token = _work.set(work)
    try:
        with _time_limit(PAGE_TIMEOUT_SECONDS):
            if bookmark.queued_for != INDEX:
                try:
                    pipeline.process_bookmark_content_task(bookmark.id, bookmark.url, bookmark.user_id)
                except pipeline.TransientFetchError:
                    if not bookmark.imported:
                        enqueue_bookmark_processing(bookmark.id, bookmark.url, bookmark.user_id)  # RQ retries soon
                    # An import's failure is recorded on the bookmark, and the reconciler tries again later.
                except Exception:
                    _try_again_later(bookmark.id)
                    raise
            if work.embed:
                pipeline.generate_embedding_task(bookmark.id, bookmark.user_id)
    except Exception:
        logger.exception("page_failed", extra={"bookmark_id": bookmark.id})
    finally:
        _work.reset(token)


class _Bell:
    """Sleeps until a page is queued, or for IDLE_SECONDS, whichever comes first."""

    def __init__(self):
        self._conn: Any = None

    def wait(self, stop: threading.Event) -> None:
        from models import db
        try:
            if self._conn is None:
                if db.engine.dialect.name != 'postgresql':
                    stop.wait(IDLE_SECONDS)
                    return
                pooled = db.engine.raw_connection()
                conn: Any = pooled.driver_connection
                pooled.detach()
                conn.autocommit = True
                conn.cursor().execute(f"LISTEN {CHANNEL}")
                self._conn = conn
                return  # something may have been queued just before we started listening
            if select.select([self._conn], [], [], IDLE_SECONDS)[0]:
                self._conn.poll()
                self._conn.notifies.clear()
        except Exception as e:
            logger.warning("page_queue_listen_failed", extra={"error": str(e)})
            self.close()
            stop.wait(IDLE_SECONDS)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


def _clear_caches(user_ids: Set[int]) -> None:
    from services.cache_invalidation_service import cache_invalidator
    for user_id in user_ids:
        cache_invalidator.invalidate_user_cache(user_id)
    user_ids.clear()


def describe(app, stop: threading.Event) -> None:
    """Write the waiting AI descriptions, one at a time. Runs beside run(), because Gemini can take a minute."""
    from models import db
    from services.bookmark_processing_service import analyze_bookmark_task
    last_user = 0
    while not stop.is_set():
        _description_waiting.clear()
        with app.app_context():
            try:
                bookmark = claim_next(last_user, describe=True)
                if bookmark:
                    last_user = bookmark.user_id
                    analyze_bookmark_task(bookmark.id, bookmark.user_id)
            except Exception:
                logger.exception("description_failed")
                bookmark = None
            finally:
                db.session.remove()
        if bookmark is None:
            _description_waiting.wait(IDLE_SECONDS)


def run(app, stop: threading.Event, limit: int = RESTART_AFTER) -> int:
    """Process waiting pages until told to stop or `limit` is reached. Returns how many were processed."""
    from models import db
    done = last_user = 0
    imported_for: Set[int] = set()     # a single save clears its user's caches itself
    cleared_at = time.monotonic()
    bell = _Bell()
    while done < limit and not stop.is_set():
        with app.app_context():
            try:
                bookmark = claim_next(last_user)
                if bookmark:
                    process(bookmark)
                    if bookmark.imported:
                        imported_for.add(bookmark.user_id)
                    last_user = bookmark.user_id
                    done += 1
            except Exception:
                logger.exception("page_queue_unavailable")
                bookmark = None
            finally:
                db.session.remove()
            if imported_for and (bookmark is None or time.monotonic() - cleared_at >= CACHE_CLEAR_SECONDS):
                _clear_caches(imported_for)
                cleared_at = time.monotonic()
            if bookmark is None:
                bell.wait(stop)
    bell.close()
    with app.app_context():
        _clear_caches(imported_for)
    return done
