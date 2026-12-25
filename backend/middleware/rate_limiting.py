import os
from typing import List, Optional

from flask import current_app, request
from flask_jwt_extended import decode_token, get_jwt_identity
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt.exceptions import PyJWTError
from core.http_errors import rate_limit_response
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from core.logging_config import get_logger

logger = get_logger(__name__)


def get_default_limits() -> List[str]:
    """Dynamically resolve rate limits based on environment at runtime."""
    from core.app_env import app_env
    is_development = app_env() in ('development', 'testing')

    if is_development:
        return ["100000 per day", "10000 per hour", "1000 per minute"]
    return ["1000 per day", "200 per hour", "50 per minute"]


def get_user_rate_limit_key() -> str:
    """Count requests per signed-in user, or per IP address when there is no valid token."""
    try:
        identity = get_jwt_identity()
    except RuntimeError:
        # The default limits are checked before the route has verified the token.
        identity = _identity_in_token()
    return f"user:{identity}" if identity else get_remote_address()


def _identity_in_token() -> Optional[str]:
    """Whose token the request carries. Only signature and expiry are checked here: that is enough to pick a
    counter, and the route itself still decides whether the token is accepted."""
    header = request.headers.get('Authorization', '')
    token = header[7:] if header.startswith('Bearer ') else request.cookies.get(current_app.config['JWT_ACCESS_COOKIE_NAME'])
    if not token:
        return None
    try:
        return decode_token(token)['sub']
    except (JWTExtendedException, PyJWTError, KeyError):
        return None


# Singleton Limiter instance using explicit moving-window strategy with swallow_errors=True for fail-open resilience
limiter = Limiter(
    key_func=get_user_rate_limit_key,
    default_limits=get_default_limits(),
    strategy="moving-window",
    headers_enabled=True,
    swallow_errors=True,
)


def init_rate_limiter(app) -> Limiter:
    """
    Wire module-level limiter into the Flask app.
    Configures Redis storage, Werkzeug ProxyFix, storage socket timeouts,
    and custom 429 response handling.
    Fails fast in production if Redis storage is unavailable.
    """
    from core.app_env import app_env as current_env
    app_env = current_env()
    is_testing = app_env == 'testing' or bool(os.environ.get('PYTEST_CURRENT_TEST'))
    is_production = app_env == 'production'

    if is_testing and not app.config.get('RATELIMIT_ENABLED', False):
        limiter.enabled = False
        app.config['RATELIMIT_ENABLED'] = False

    redis_url = os.environ.get('REDIS_URL')

    if not redis_url:
        if is_production:
            logger.error("rate_limiter_redis_missing_production", extra={"environment": app_env})
            raise RuntimeError("REDIS_URL is required for production rate limiting")
        else:
            logger.warning("rate_limiter_no_redis_dev_fallback", extra={"environment": app_env})
            storage_uri = 'memory://'
    else:
        # Convert redis:// to rediss:// for Upstash TLS if needed
        if 'upstash.io' in redis_url and redis_url.startswith('redis://'):
            redis_url = redis_url.replace('redis://', 'rediss://', 1)
        storage_uri = redis_url

    # Configure proxy headers fix for Nginx/ALB/Cloudflare IP extraction
    if not getattr(app, '_proxy_fix_applied', False):
        try:
            from werkzeug.middleware.proxy_fix import ProxyFix
            app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
            app._proxy_fix_applied = True
            logger.info("rate_limiter_proxy_fix_applied")
        except Exception as p_err:
            logger.warning("rate_limiter_proxy_fix_failed", extra={"error": str(p_err)})

    app.config["RATELIMIT_STORAGE_URI"] = storage_uri
    app.config["RATELIMIT_STORAGE_OPTIONS"] = {
        "socket_connect_timeout": 2,
        "socket_timeout": 2,
    }

    limiter.init_app(app)

    # Only register if we haven't handled requests yet to support testing environments
    if not app._got_first_request:
        app.register_error_handler(429, rate_limit_response)

    logger.info("rate_limiter_initialized_successfully", extra={"storage_uri": storage_uri.split('@')[-1] if '@' in storage_uri else storage_uri})
    return limiter
