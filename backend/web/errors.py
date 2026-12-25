"""Error bodies: always {"error": <code>, "message": <sentence>}."""
from flask import request
from werkzeug.exceptions import HTTPException

from core.http_errors import DEFAULT_CODES, error_response, rate_limit_response
from core.logging_config import get_logger

logger = get_logger(__name__)

SENSITIVE_HEADERS = {'authorization', 'cookie', 'x-api-key', 'x-csrf-token', 'jwt'}


def sanitize_headers(headers: dict) -> dict:
    """Redact sensitive authorization tokens from request headers prior to logging."""
    return {
        k: ('[REDACTED]' if k.lower() in SENSITIVE_HEADERS else v)
        for k, v in headers.items()
    }


def init_errors(app) -> None:
    @app.errorhandler(400)
    def bad_request(error):
        return error_response('bad_request', 'Bad request', 400)

    @app.errorhandler(401)
    def unauthorized(error):
        return error_response('unauthorized', 'Unauthorized', 401)

    @app.errorhandler(404)
    def not_found(error):
        return error_response('not_found', 'Not found', 404)

    @app.errorhandler(405)
    def method_not_allowed(error):
        return error_response('method_not_allowed', 'Method not allowed', 405)

    @app.errorhandler(413)
    def payload_too_large(error):
        return error_response('payload_too_large', 'Request body is too large', 413)

    # init_rate_limiter registers the same handler; registering it here as well covers apps whose
    # limiter failed to start or was built after the first request.
    app.register_error_handler(429, rate_limit_response)

    @app.errorhandler(Exception)
    def handle_exception(e):
        if isinstance(e, HTTPException):
            # Any other HTTP error (415, 501, ...) gets the envelope instead of Werkzeug's HTML page.
            if e.code is not None and e.code >= 400:
                return error_response(DEFAULT_CODES.get(e.code, 'http_error'), e.name, e.code)
            return e

        clean_headers = sanitize_headers(dict(request.headers))
        logger.error(
            "unhandled_application_exception",
            extra={
                "error": str(e),
                "url": request.url,
                "method": request.method,
                "headers": clean_headers
            },
            exc_info=True
        )
        return error_response('internal_error', 'An unexpected error occurred', 500)
