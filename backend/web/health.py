"""Health checks and metrics."""
import hmac
import os
import time
from datetime import datetime
from typing import Any, Dict

from flask import Blueprint, Response, jsonify, request
from sqlalchemy import text

from core.http_errors import error_response
from core.logging_config import get_logger
from core.metrics import METRICS_ENABLED, get_metrics_output
from core.schema_version import schema_status
from models import db
from services.task_queue import get_queue_stats
from services.worker_status import rq_queues, stopped_workers, waiting_pages
from utils.redis_utils import redis_cache
from utils.timefmt import iso_utc

logger = get_logger(__name__)

health_bp = Blueprint('health', __name__)

WORKERS_CHECK_SECONDS = 60


@health_bp.route('/')
def root():
    return jsonify({'status': 'ok', 'message': 'Fuze API is running'}), 200


# The process answers; nothing else is checked.
@health_bp.route('/health/liveness')
@health_bp.route('/api/health/liveness')
def liveness_probe():
    return jsonify({'status': 'alive', 'timestamp': datetime.utcnow().isoformat()}), 200


# The database, its schema and Redis are usable.
@health_bp.route('/health/readiness')
@health_bp.route('/api/health/readiness')
def readiness_probe():
    db_ready = False
    schema_ready = False
    want_timing = request.args.get('timing') == '1'
    timing = {}
    try:
        with db.engine.connect() as conn:
            # Code running against an older schema 500s on every query that touches new columns.
            schema_ready = schema_status(conn)['up_to_date']
            if want_timing:
                # One more query on the now-warm connection: the pure network round trip to the
                # database, which is what a deployment in the wrong region pays on every statement.
                started = time.perf_counter()
                conn.execute(text('SELECT 1'))
                timing['database_round_trip_ms'] = round((time.perf_counter() - started) * 1000, 1)
        db_ready = True
    except Exception:
        db_ready = False

    redis_ready = redis_cache.is_healthy()
    if want_timing and redis_ready:
        try:
            started = time.perf_counter()
            redis_cache.redis_client.ping()
            timing['redis_round_trip_ms'] = round((time.perf_counter() - started) * 1000, 1)
        except Exception:
            pass
    is_ready = db_ready and schema_ready and redis_ready

    body = {
        'status': 'ready' if is_ready else 'not_ready',
        'database': 'ready' if db_ready else 'unhealthy',
        'schema': 'current' if schema_ready else 'outdated',
        'redis': 'ready' if redis_ready else 'unhealthy'
    }
    if timing:
        body['timing'] = timing  # only with ?timing=1: round trips from this process to its data stores
    if is_ready:
        return jsonify(body), 200
    return error_response('not_ready', 'Service is not ready', 503, **body)


# Prometheus Metrics Endpoint
# Secured with METRICS_AUTH_TOKEN bearer token.
# Configure Grafana Cloud agent to send Authorization: Bearer {METRICS_AUTH_TOKEN}
@health_bp.route('/metrics')
def prometheus_metrics():
    if not METRICS_ENABLED:
        return error_response('metrics_disabled', 'Metrics are disabled', 404, status='metrics_disabled')

    # Closed unless a scrape token is configured: metrics expose route names, queue depth and errors.
    metrics_token = os.environ.get('METRICS_AUTH_TOKEN')
    if not metrics_token:
        return error_response('not_found', 'Not found', 404)
    auth_header = request.headers.get('Authorization', '')
    provided = auth_header.removeprefix('Bearer ').strip()
    if not _same_token(provided, metrics_token):
        return error_response('unauthorized', 'Unauthorized', 401)

    output, content_type = get_metrics_output()
    if output is None:
        return error_response('metrics_unavailable', 'Prometheus client is unavailable', 503,
                              status='prometheus_client_unavailable')

    return Response(output, mimetype=content_type)


def _same_token(provided: str, expected: str) -> bool:
    return hmac.compare_digest(provided.encode(), expected.encode())  # as text it raises on non-ASCII input


def _internal_caller() -> bool:
    """Operational detail (queue depth, cache stats) only for callers holding INTERNAL_HEALTH_TOKEN."""
    internal_token = os.environ.get('INTERNAL_HEALTH_TOKEN')
    return bool(internal_token) and _same_token(request.headers.get('X-Internal-Token', ''), internal_token or '')


def _database_ok() -> bool:
    try:
        with db.engine.connect() as conn:
            conn.execute(text('SELECT 1'))
        return True
    except Exception as e:
        logger.warning("health_database_check_failed", extra={"error": str(e)})
        return False


# Public health endpoints report up/down only: no hostnames, DSNs, versions or error text,
# and no side effects (the old database check could reset the connection pool on demand).
@health_bp.route('/api/health')
def health_check():
    db_ok = _database_ok()
    redis_ok = redis_cache.is_healthy()
    return jsonify({
        'status': 'healthy' if db_ok and redis_ok else 'degraded',
        'database': 'connected' if db_ok else 'unavailable',
        'redis': {'connected': redis_ok},
    }), 200


@health_bp.route('/api/health/database')
def database_health_check():
    healthy = _database_ok()
    if not healthy:
        return error_response('database_unavailable', 'Database is unavailable', 503,
                              status='unhealthy', service='database')
    return jsonify({'status': 'healthy', 'service': 'database'}), 200


@health_bp.route('/api/health/redis')
def redis_health_check():
    if not redis_cache.is_healthy():
        return error_response('redis_unavailable', 'Redis is unavailable', 503, connected=False)
    return jsonify({'connected': True}), 200


_workers_seen: Dict[str, Any] = {'at': None, 'stopped': []}


# Up or down only, for the uptime monitor. Asked again at most once a minute: it costs a few Redis commands.
@health_bp.route('/health/workers')
@health_bp.route('/api/health/workers')
def workers_health():
    if _workers_seen['at'] is None or time.monotonic() - _workers_seen['at'] > WORKERS_CHECK_SECONDS:
        try:
            _workers_seen.update(stopped=stopped_workers(), at=time.monotonic())
        except Exception:
            # The database and Redis have checks of their own.
            logger.exception("workers_health_failed")
            return jsonify({'status': 'unknown', 'stopped': []}), 200
    stopped = _workers_seen['stopped']
    if stopped:
        return error_response('workers_stopped', 'Background work has stopped', 503, status='stopped', stopped=stopped)
    return jsonify({'status': 'running', 'stopped': []}), 200


@health_bp.route('/health/queue')
@health_bp.route('/api/health/queue')
def queue_health():
    if not _internal_caller():
        return error_response('not_found', 'Not found', 404)
    try:
        queues = {name: get_queue_stats(name) for name in rq_queues()}
        if any(stats['status'] != 'connected' for stats in queues.values()):
            return error_response('queue_unavailable', 'Task queue is unavailable', 503)
        pages = [{**page, 'oldest': iso_utc(page['oldest'])} for page in waiting_pages()]
        return jsonify({'status': 'connected', 'queues': queues, 'pages': pages}), 200
    except Exception:
        logger.exception("queue_health_failed")
        return error_response('internal_error', 'Queue health check failed', 500, status='error')


@health_bp.route('/api/health/detailed')
def detailed_health_check():
    if not _internal_caller():
        return error_response('not_found', 'Not found', 404)
    return jsonify({
        'status': 'healthy',
        'database': _database_ok(),
        'redis': redis_cache.get_cache_stats(),
    }), 200
