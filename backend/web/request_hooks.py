"""Every request: its id, its size limit, its duration, and the security headers on its answer."""
import re
import time
import uuid

from flask import g, request

from core.http_errors import error_response
from core.logging_config import bind_request_context, clear_request_context, get_logger
from core.metrics import http_request_duration
from middleware.security_middleware import add_security_headers
from services.video_reader import MAX_VIDEO_BYTES

logger = get_logger(__name__)

SLOW_REQUEST_MS = 1000
UPLOAD_LIMITS = {'bookmarks.add_bookmark_video': MAX_VIDEO_BYTES}  # everything else: MAX_CONTENT_LENGTH
_REQUEST_ID = re.compile(r'[A-Za-z0-9._-]{1,64}')


def init_request_hooks(app) -> None:
    @app.before_request
    def set_correlation_id():
        # One id per request, from the caller's X-Request-ID when it is sane, bound into every
        # log line written while handling the request (it used to reach no log at all, and a
        # second hook generated a different id for the response header).
        incoming = request.headers.get('X-Request-ID', '')
        request_id = incoming if _REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
        g.correlation_id = g.request_id = request_id
        bind_request_context(correlation_id=request_id, method=request.method, path=request.path)

    @app.teardown_request
    def clear_correlation_id(_exc):
        clear_request_context()

    @app.before_request
    def start_timer():
        g.start_time = time.time()

    @app.before_request
    def refuse_oversized_body():
        # Werkzeug raises its 413 only when a handler first reads the body, and handlers with a broad
        # `except Exception` turned that into a 500 (login did). The declared length is known up front.
        limit = UPLOAD_LIMITS.get(request.endpoint) or app.config.get('MAX_CONTENT_LENGTH')
        request.max_content_length = limit
        if limit and request.content_length is not None and request.content_length > limit:
            return error_response('payload_too_large', 'Request body is too large', 413)

    @app.after_request
    def record_request(response):
        response.headers['X-Request-ID'] = g.request_id
        latency = time.time() - g.start_time
        http_request_duration.labels(method=request.method, endpoint=request.endpoint or 'unknown',
                                     status=response.status_code).observe(latency)
        latency_ms = round(latency * 1000, 2)
        if latency_ms > SLOW_REQUEST_MS:
            logger.warning(f"Slow request: {request.method} {request.path}", extra={
                "latency_ms": latency_ms, "method": request.method, "path": request.path,
                "status": response.status_code})
        return add_security_headers(response)
