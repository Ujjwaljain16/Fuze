"""Which background workers have stopped. The uptime monitor asks every half hour."""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func

from core.logging_config import get_logger
from services.page_queue import FETCH, INDEX

logger = get_logger(__name__)

# A page may take its worker ten minutes, and the reconciler takes a waiting save over after an hour.
SAVE_WAITS_AT_MOST = timedelta(minutes=30)


def rq_queues() -> List[str]:
    """The RQ queues this deployment needs a worker for."""
    from services.task_queue import INSTAGRAM_QUEUE, instagram_has_own_worker
    return ['default', 'high'] + ([INSTAGRAM_QUEUE] if instagram_has_own_worker() else [])


def waiting_pages() -> List[Dict[str, Any]]:
    """What waits in Postgres for the page worker, by kind: how many, and since when the oldest does."""
    from models import SavedContent, db
    rows = (db.session.query(SavedContent.queued_for, func.count(), func.min(SavedContent.import_queued_at))
            .filter(SavedContent.import_queued_at.isnot(None)).group_by(SavedContent.queued_for).all())
    return [{'kind': kind or 'import', 'waiting': waiting, 'oldest': oldest} for kind, waiting, oldest in rows]


def stopped_workers(now: Optional[datetime] = None) -> List[str]:
    """The workers that no longer do their work. RQ workers sign in to Redis, and a dead one's entry runs out
    within about half an hour. The page worker has no such entry, so it is judged by the saves it leaves waiting;
    imports and descriptions may wait for hours behind others."""
    from models import SavedContent, db
    from rq import Worker
    from services.task_queue import get_redis_connection
    listening = {name for worker in Worker.all(connection=get_redis_connection()) for name in worker.queue_names()}
    stopped = [name for name in rq_queues() if name not in listening]
    too_old = (now or datetime.utcnow()) - SAVE_WAITS_AT_MOST
    if (db.session.query(SavedContent.id).filter(SavedContent.import_queued_at < too_old,
                                                 SavedContent.queued_for.in_([FETCH, INDEX])).first()):
        stopped.append('page')
    if stopped:
        logger.error("background_workers_stopped", extra={"workers": stopped})
    return stopped
