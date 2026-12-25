"""Cross-origin access, in one place. Which origins are allowed is decided by utils/cors_utils.py."""
from flask import request

from utils.cors_utils import is_allowed_origin

ALLOWED_METHODS = 'GET, POST, PUT, DELETE, OPTIONS, PATCH'
DEFAULT_HEADERS = 'Content-Type, Authorization, X-Requested-With, X-Request-ID, Accept'


def init_cors(app) -> None:
    @app.before_request
    def answer_preflight():
        if request.method == 'OPTIONS':
            return '', 204

    @app.after_request
    def allow_origin(response):
        response.vary.add('Origin')  # a shared cache must not hand one site's answer to another
        origin = request.headers.get('Origin')
        if is_allowed_origin(origin):
            response.headers['Access-Control-Allow-Origin'] = origin
            response.headers['Access-Control-Allow-Credentials'] = 'true'
            if request.method == 'OPTIONS':
                response.headers['Access-Control-Allow-Methods'] = ALLOWED_METHODS
                response.headers['Access-Control-Allow-Headers'] = request.headers.get(
                    'Access-Control-Request-Headers', DEFAULT_HEADERS)
                response.headers['Access-Control-Max-Age'] = '86400'
        return response
