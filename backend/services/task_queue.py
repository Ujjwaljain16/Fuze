"""
Task Queue Service using RQ (Redis Queue)
Handles asynchronous background job processing for bookmark content extraction
with lazy Redis initialization, thread safety, job deduplication, and error sanitization.
"""

import os
import ssl
import uuid
import threading
from typing import Optional, Dict, Any
from rq import Queue, Retry
from rq.job import Job, JobStatus
from rq.exceptions import NoSuchJobError
from redis import Redis, RedisError
from core.logging_config import get_logger
from utils.urls import is_hugging_face_page, is_instagram_post, is_telegram_page, is_youtube_page

logger = get_logger(__name__)

_redis_conn: Optional[Redis] = None
_connection_lock = threading.Lock()


def _create_redis_connection(socket_timeout: Optional[float] = 5) -> Optional[Redis]:
    """Create a Redis connection for RQ.

    socket_timeout bounds how long a web request can wait on an enqueue. Workers pass None:
    they block in BLPOP for up to ~7 minutes between jobs, and a shorter socket timeout made
    idle workers crash and restart every few minutes.
    """
    redis_url = os.environ.get('REDIS_URL')

    if redis_url:
        if 'upstash.io' in redis_url and redis_url.startswith('redis://'):
            redis_url = redis_url.replace('redis://', 'rediss://', 1)
            logger.info("rq_redis_url_tls_conversion", extra={"original": "redis://upstash.io", "updated": "rediss://upstash.io"})

        try:
            conn_params = {
                'decode_responses': False,
                'socket_connect_timeout': 5,
                'socket_timeout': socket_timeout,
                'socket_keepalive': True,
                'health_check_interval': 15,
                'retry_on_timeout': False,
            }

            if redis_url.startswith('rediss://'):
                allow_unverified = os.environ.get('REDIS_ALLOW_UNVERIFIED_SSL', 'false').lower() == 'true'
                if allow_unverified:
                    conn_params['ssl_cert_reqs'] = ssl.CERT_NONE
                    conn_params['ssl_check_hostname'] = False
                else:
                    conn_params['ssl_cert_reqs'] = ssl.CERT_REQUIRED
                    conn_params['ssl_check_hostname'] = True

            client: Any = Redis.from_url(redis_url, **conn_params)
            client.ping()
            logger.info("rq_redis_connection_established")
            return client
        except Exception as e:
            logger.error("rq_redis_conn_url_failed", extra={"error": str(e)})
            return None

    redis_host = os.environ.get('REDIS_HOST')
    if not redis_host:
        from core.app_env import is_production
        if is_production():
            logger.error("rq_redis_host_missing_in_production")
            return None
        redis_host = 'localhost'

    redis_port = int(os.environ.get('REDIS_PORT', 6379))
    redis_db = int(os.environ.get('REDIS_DB', 0))
    redis_password = os.environ.get('REDIS_PASSWORD')
    use_ssl = os.environ.get('REDIS_SSL', 'false').lower() == 'true'

    if not use_ssl and any(provider in redis_host for provider in ['upstash.io', 'redislabs.com', 'redis.cache']):
        use_ssl = True

    connection_params: Dict[str, Any] = {
        'host': redis_host,
        'port': redis_port,
        'db': redis_db,
        'password': redis_password,
        'decode_responses': False,
        'socket_connect_timeout': 5,
        'socket_timeout': socket_timeout,
        'socket_keepalive': True,
        'health_check_interval': 30
    }

    if use_ssl:
        connection_params['ssl'] = True
        allow_unverified = os.environ.get('REDIS_ALLOW_UNVERIFIED_SSL', 'false').lower() == 'true'
        if allow_unverified:
            connection_params['ssl_cert_reqs'] = ssl.CERT_NONE
            connection_params['ssl_check_hostname'] = False
        else:
            connection_params['ssl_cert_reqs'] = ssl.CERT_REQUIRED
            connection_params['ssl_check_hostname'] = True

    try:
        client = Redis(**connection_params)
        client.ping()
        logger.info("rq_redis_connection_established")
        return client
    except Exception as e:
        logger.error("rq_redis_conn_params_failed", extra={"error": str(e)})
        return None


def get_redis_connection() -> Optional[Redis]:
    """Lazy thread-safe access to Redis connection."""
    global _redis_conn
    if _redis_conn is not None:
        return _redis_conn

    with _connection_lock:
        if _redis_conn is None:
            _redis_conn = _create_redis_connection()
        return _redis_conn


def get_queue(name: str = 'default') -> Optional[Queue]:
    """Get fresh Queue instance for the specified queue name."""
    conn = get_redis_connection()
    if not conn:
        return None
    try:
        return Queue(name, connection=conn)
    except Exception as e:
        logger.error("rq_queue_creation_failed", extra={"name": name, "error": str(e)})
        return None


_ACTIVE_STATUSES = {JobStatus.QUEUED, JobStatus.STARTED, JobStatus.SCHEDULED, JobStatus.DEFERRED}


def is_job_active(job_id: str, connection=None) -> bool:
    """Whether a job with this id is waiting in a queue, running, scheduled for a retry or deferred.

    A job still waiting its turn is not a lost job. Anything that retries "stuck" work has to ask
    this first, or a long queue (a 200-bookmark import takes more than half an hour) looks like
    200 failures. When it cannot tell (Redis trouble), the answer is no: stuck work gets retried.
    """
    try:
        connection = connection or get_redis_connection()
        return Job.fetch(job_id, connection=connection).get_status(refresh=True) in _ACTIVE_STATUSES
    except Exception:
        return False


def enqueue_unique(queue: Queue, func, job_id: str, *, args: tuple = (), kwargs: Optional[Dict] = None,
                   job_timeout: Any = 600, retry: Optional[Retry] = None) -> Optional[Job]:
    """Enqueue under a fixed job id unless that job is already waiting or running.

    One job per bookmark and stage makes re-enqueueing safe: a request, the reconciler and a
    retry can all ask for the same work without it running twice.
    """
    try:
        existing = Job.fetch(job_id, connection=queue.connection)
        if existing.get_status(refresh=True) in _ACTIVE_STATUSES:
            return existing
        existing.delete()  # finished/failed/stopped: clear it out of the registries first
    except NoSuchJobError:
        pass
    except Exception as e:
        logger.warning("rq_job_lookup_failed", extra={"job_id": job_id, "error": str(e)})

    try:
        return queue.enqueue_call(func, args=args, kwargs=kwargs or {}, timeout=job_timeout,
                                  job_id=job_id, retry=retry)
    except Exception as e:
        logger.error("rq_job_enqueue_failed", extra={"job_id": job_id, "error": str(e)})
        return None


INSTAGRAM_QUEUE = 'instagram'


def instagram_has_own_worker() -> bool:
    """INSTAGRAM_OWN_WORKER (default off): a worker on another host reads Instagram, YouTube, Telegram and
    Hugging Face pages, because this host can't reach them. See deploy/README.md."""
    return os.environ.get('INSTAGRAM_OWN_WORKER', 'false').strip().lower() in ('1', 'true', 'yes', 'on')


def queue_for_page(url: str) -> str:
    """The queue of the jobs that request this page from its site."""
    elsewhere = is_instagram_post(url) or is_youtube_page(url) or is_hugging_face_page(url) or is_telegram_page(url)
    return INSTAGRAM_QUEUE if elsewhere and instagram_has_own_worker() else 'default'


def bookmark_job_id(bookmark_id: int) -> str:
    return f"bookmark_process_{bookmark_id}"


def enqueue_bookmark_processing(bookmark_id: int, url: str, user_id: int) -> Optional[Job]:
    """
    Enqueue a bookmark processing task asynchronously using RQ.
    Prevents duplicate enqueueing and avoids job ID collisions.
    """
    queue_name = queue_for_page(url)
    queue = get_queue(queue_name)
    if not queue:
        logger.warning("rq_queue_unavailable", extra={"bookmark_id": bookmark_id})
        return None

    try:
        from services.bookmark_processing_service import process_bookmark_content_task
        from core.metrics import rq_queue_depth
        try:
            rq_queue_depth.labels(queue=queue_name).set(len(queue))
        except Exception:
            pass

        job = enqueue_unique(queue, process_bookmark_content_task, bookmark_job_id(bookmark_id),
                             args=(bookmark_id, url, user_id), job_timeout='10m',
                             retry=Retry(max=2, interval=[60, 300]))
        if job is not None:
            logger.info("rq_job_enqueued", extra={"job_id": job.id, "bookmark_id": bookmark_id, "user_id": user_id})
        return job
    except Exception as e:
        logger.error("rq_job_enqueue_failed", extra={"bookmark_id": bookmark_id, "error": str(e)})
        return None


def enqueue_uploaded_video(bookmark_id: int, user_id: int, path: str) -> Optional[Job]:
    """Read a video its owner added to a bookmark, trying again when Gemini could not read it for now."""
    queue = get_queue('default')
    if not queue:
        return None
    from services.bookmark_processing_service import read_uploaded_video_task
    try:
        return queue.enqueue_call(read_uploaded_video_task, args=(bookmark_id, user_id, path), timeout=600,
                                  retry=Retry(max=2, interval=[600, 3600]))
    except Exception as e:
        logger.error("rq_job_enqueue_failed", extra={"bookmark_id": bookmark_id, "error": str(e)})
        return None


def enqueue_bookmarks_bulk(items) -> int:
    """Enqueue processing for freshly imported bookmarks in one Redis transaction.

    items: iterable of (bookmark_id, url, user_id). Only for bookmarks created by the caller a
    moment ago: their job ids cannot exist yet, so the per-job lookup in enqueue_unique (several
    round trips each, about a second per bookmark against a remote Redis) is skipped. Returns
    how many were enqueued, or 0 when nothing was, so the caller can fall back to one at a time;
    anything still PENDING is picked up by the reconciler either way.
    """
    items = list(items)
    if not items:
        return 0
    by_queue: Dict[str, list] = {}
    for item in items:
        by_queue.setdefault(queue_for_page(item[1]), []).append(item)
    queues = {name: queue for name in by_queue if (queue := get_queue(name))}
    if len(queues) < len(by_queue):
        return 0
    try:
        from services.bookmark_processing_service import process_bookmark_content_task
        with next(iter(queues.values())).connection.pipeline() as pipe:
            for name, group in by_queue.items():
                queues[name].enqueue_many([
                    Queue.prepare_data(process_bookmark_content_task, args=(bookmark_id, url, user_id),
                                       kwargs={'imported': True},
                                       timeout=600, job_id=bookmark_job_id(bookmark_id),
                                       retry=Retry(max=2, interval=[60, 300]))
                    for bookmark_id, url, user_id in group
                ], pipeline=pipe)
            pipe.execute()
    except Exception as e:
        logger.error("rq_bulk_enqueue_failed", extra={"count": len(items), "error": str(e)})
        return 0
    logger.info("rq_jobs_enqueued_bulk", extra={"count": len(items)})
    return len(items)


def enqueue_project_ml_job(
    project_id: int,
    user_id: int,
    title: Optional[str] = None,
    description: Optional[str] = None,
    technologies: Optional[str] = None,
    queue_name: str = 'default'
) -> Optional[Job]:
    """
    Enqueue an async ML generation job for a project.
    Generates embeddings and extracts intents.
    """
    queue = get_queue(queue_name)
    if not queue:
        logger.warning("rq_queue_unavailable_for_project_ml", extra={"project_id": project_id})
        return None

    try:
        from jobs.project_ml_job import process_project_ml
        from core.metrics import rq_queue_depth
        try:
            rq_queue_depth.labels(queue=queue_name).set(len(queue))
        except Exception:
            pass

        unique_job_id = f"project_ml_{project_id}_{uuid.uuid4().hex[:8]}"

        job = queue.enqueue(
            process_project_ml,
            project_id,
            user_id,
            title,
            description,
            technologies,
            job_timeout='10m',
            retry=Retry(max=3, interval=[60, 300, 900]),
            job_id=unique_job_id,
        )

        logger.info(
            "rq_project_ml_job_enqueued",
            extra={"job_id": job.id, "project_id": project_id},
        )
        return job
    except Exception as e:
        logger.error(
            "rq_project_ml_job_enqueue_failed",
            extra={"project_id": project_id, "error": str(e)},
        )
        return None

def enqueue_cache_warm_job(user_id: int, queue_name: str = 'high') -> Optional[Job]:
    """
    Enqueue a cache warming job for a user after login.
    Uses the high-priority queue so it executes before regular bookmark jobs.
    """
    queue = get_queue(queue_name)
    if not queue:
        logger.warning("rq_queue_unavailable_for_cache_warm", extra={"user_id": user_id})
        return None

    try:
        from background.cache_warmer import warm_user_cache

        unique_job_id = f"cache_warm_{user_id}_{uuid.uuid4().hex[:8]}"

        job = queue.enqueue(
            warm_user_cache,
            user_id,
            job_timeout='30s',
            retry=Retry(max=1, interval=[10]),
            job_id=unique_job_id,
        )

        logger.info(
            "rq_cache_warm_job_enqueued",
            extra={"job_id": job.id, "user_id": user_id},
        )
        return job
    except Exception as e:
        logger.error(
            "rq_cache_warm_job_enqueue_failed",
            extra={"user_id": user_id, "error": str(e)},
        )
        return None


def get_queue_connection() -> Optional[object]:
    """Connection for an RQ worker process: no socket timeout, because a worker blocks in BLPOP
    between jobs far longer than any request-path timeout."""
    return _create_redis_connection(socket_timeout=None)


def is_rq_available() -> bool:
    """Check if RQ is connected and operational by verifying connection ping."""
    conn = get_redis_connection()
    if not conn:
        return False
    try:
        return bool(conn.ping())
    except RedisError:
        return False
    except Exception:
        return False


def get_queue_stats(queue_name: str = 'default') -> Dict[str, Any]:
    """Get metrics for a specific RQ queue including depth and active workers."""
    conn = get_redis_connection()
    if not conn:
        return {'status': 'disconnected', 'depth': 0, 'failed': 0, 'active_workers': 0}
    try:
        from rq import Worker
        from rq.registry import FailedJobRegistry
        q = Queue(queue_name, connection=conn)
        workers = Worker.all(connection=conn)
        active_workers = len([w for w in workers if queue_name in w.queue_names()])

        return {
            'status': 'connected',
            'queue_name': queue_name,
            'depth': len(q),
            # RQ >= 1.0 keeps failures in a per-queue registry; the legacy 'failed' queue is
            # always empty, so this used to report 0 no matter what failed.
            'failed_count': FailedJobRegistry(queue=q).count,
            'active_workers': active_workers
        }
    except Exception as e:
        logger.error("rq_queue_stats_failed", extra={"error": str(e)})
        return {'status': 'error', 'error': str(e), 'depth': 0, 'failed_count': 0, 'active_workers': 0}


def process_bookmark_content_async(bookmark_id: int, url: str, user_id: int) -> bool:
    """
    Queue a saved page: in Postgres for the page worker, or in RQ when another host has to read it.
    Called after the bookmark is committed, so it never raises: the save already succeeded, and raising
    here turned a saved bookmark into a 500. When it can't be queued the bookmark stays PENDING and the
    pipeline reconciler enqueues it.
    """
    from services import page_queue
    if queue_for_page(url) != INSTAGRAM_QUEUE and page_queue.add(bookmark_id, page_queue.FETCH):
        return True
    if not is_rq_available() or not enqueue_bookmark_processing(bookmark_id, url, user_id):
        logger.warning(f"Bookmark {bookmark_id} not enqueued now; the reconciler will pick it up")
        return False
    return True
