"""What a request gets back when its access token is missing, broken, expired or revoked."""
from flask_jwt_extended import JWTManager

from core.http_errors import error_response
from core.sessions import is_family_revoked
from utils.redis_utils import redis_cache


def init_tokens(app) -> None:
    jwt = JWTManager(app)

    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        return error_response('token_expired', 'Token has expired', 401)

    @jwt.invalid_token_loader
    def invalid_token_callback(error):
        return error_response('invalid_token', 'Signature verification failed', 401)

    @jwt.unauthorized_loader
    def missing_token_callback(error):
        return error_response('authorization_required', 'Access token required', 401)

    @jwt.token_in_blocklist_loader
    def check_if_token_revoked(jwt_header, jwt_payload):
        jti = jwt_payload.get('jti')
        if not jti:
            return False
        # Fail OPEN (not revoked) when Redis is unreachable or the lookup
        # throws, rather than fail closed. This loader only runs after the
        # JWT's signature and expiry have already validated successfully --
        # the blocklist is a secondary, best-effort revocation check on top
        # of that, not the primary auth mechanism. Failing closed here means
        # a transient Redis blip (or, concretely, the shared connection pool
        # being exhausted under concurrent load -- confirmed via load testing:
        # 75 concurrent users caused ~38% of authenticated requests to receive
        # 401 UNAUTHORIZED, "Token has been revoked", for tokens that were
        # never revoked, purely because the .exists() call intermittently
        # raised under pool pressure) turns "cache/rate-limiter degraded" into
        # "every active user gets logged out simultaneously" -- a vastly
        # worse outage than briefly under-enforcing revocation.
        try:
            if not redis_cache or not getattr(redis_cache, 'connected', False):
                return False
            client = redis_cache.redis_client
            return (client.exists(f"revoked_jti:{jti}") == 1
                    or is_family_revoked(client, jwt_payload.get('family_id')))
        except Exception:
            return False

    @jwt.revoked_token_loader
    def revoked_token_callback(jwt_header, jwt_payload):
        return error_response('token_revoked', 'Token has been revoked', 401)
