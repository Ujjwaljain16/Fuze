"""Imported bookmarks wait their turn in Postgres.

A bookmark that goes through RQ costs about 200 Redis commands, and the free Redis plan allows 500,000 a month:
a few large Chrome imports would use it up, and then nothing could be queued until the month ended. An import's
rows are in the database anyway, so saved_content.import_queued_at is the queue. import_worker.py takes one
bookmark from each waiting user in turn, so a big import does not hold up a small one.

A bookmark leaves the queue before it is processed. If the process dies meanwhile, the row is PENDING like any
other and the pipeline reconciler queues it again.
"""
import signal
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import List, NamedTuple, Optional, Set

from core.logging_config import get_logger

logger = get_logger(__name__)

PAGE_TIMEOUT_SECONDS = 600     # what an RQ job gets for the same work
IDLE_SECONDS = 5
CACHE_CLEAR_SECONDS = 30
RESTART_AFTER = 500            # bookmarks; a fresh process gives back whatever the page parsers kept
# The reconciler takes over a bookmark that has waited this long, in case no import worker runs on this host.
GIVE_UP_AFTER = timedelta(days=1)

# The embeddings the bookmark being imported has asked for; None when this is not the import worker.
_asked: ContextVar[Optional[List[int]]] = ContextVar('import_embeddings_asked', default=None)


class Waiting(NamedTuple):
    id: int
    url: str
    user_id: int


def importing() -> bool:
    return _asked.get() is not None


def embed_after_fetch(bookmark_id: int) -> bool:
    """During an import, note that this bookmark needs its embedding. False: queue a job for it as usual."""
    asked = _asked.get()
    if asked is None:
        return False
    asked.append(bookmark_id)
    return True


def claim_next(after_user: int = 0) -> Optional[Waiting]:
    """Take the oldest waiting bookmark of the next user after `after_user`, going round all waiting users."""
    from models import SavedContent, db
    while True:
        row = (db.session.query(SavedContent.id, SavedContent.url, SavedContent.user_id)
               .filter(SavedContent.import_queued_at.isnot(None))
               .order_by(SavedContent.user_id <= after_user, SavedContent.user_id, SavedContent.id)
               .first())
        if row is None:
            db.session.rollback()
            return None
        # scraped_at tells the reconciler that this one is being worked on.
        taken = (db.session.query(SavedContent)
                 .filter(SavedContent.id == row.id, SavedContent.import_queued_at.isnot(None))
                 .update({SavedContent.import_queued_at: None, SavedContent.scraped_at: datetime.utcnow()},
                         synchronize_session=False))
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
    """Fetch and index one bookmark here. Its AI description is left to the reconciler, which paces those."""
    from services import bookmark_processing_service as pipeline
    asked: List[int] = []
    token = _asked.set(asked)
    try:
        with _time_limit(PAGE_TIMEOUT_SECONDS):
            try:
                pipeline.process_bookmark_content_task(bookmark.id, bookmark.url, bookmark.user_id)
            except pipeline.TransientFetchError:
                pass  # recorded on the bookmark; the reconciler tries again later
            if asked:
                pipeline.generate_embedding_task(bookmark.id, bookmark.user_id)
    except Exception:
        logger.exception("import_bookmark_failed", extra={"bookmark_id": bookmark.id})
    finally:
        _asked.reset(token)


def _clear_caches(user_ids: Set[int]) -> None:
    from services.cache_invalidation_service import cache_invalidator
    for user_id in user_ids:
        cache_invalidator.invalidate_user_cache(user_id)
    user_ids.clear()


def run(app, stop: threading.Event, limit: int = RESTART_AFTER) -> int:
    """Process waiting imports until told to stop or `limit` is reached. Returns how many were processed."""
    from models import db
    done = last_user = 0
    changed: Set[int] = set()
    cleared_at = time.monotonic()
    while done < limit and not stop.is_set():
        with app.app_context():
            try:
                bookmark = claim_next(last_user)
                if bookmark:
                    process(bookmark)
                    changed.add(bookmark.user_id)
                    last_user = bookmark.user_id
                    done += 1
            except Exception:
                logger.exception("import_queue_unavailable")
                bookmark = None
            finally:
                db.session.remove()
            if changed and (bookmark is None or time.monotonic() - cleared_at >= CACHE_CLEAR_SECONDS):
                _clear_caches(changed)
                cleared_at = time.monotonic()
        if bookmark is None:
            stop.wait(IDLE_SECONDS)
    with app.app_context():
        _clear_caches(changed)
    return done
