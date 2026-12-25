import os
import pytest
from unittest.mock import patch
from middleware.rate_limiting import (
    get_user_rate_limit_key,
    init_rate_limiter,
)


def test_requests_are_counted_per_user_when_they_carry_a_valid_token(app):
    """The default limits run before the route verifies its token, and counted everyone behind one address together."""
    from flask_jwt_extended import create_access_token, create_refresh_token
    from datetime import timedelta
    with app.app_context():
        access = create_access_token(identity='42')
        refresh = create_refresh_token(identity='42')
        expired = create_access_token(identity='42', expires_delta=timedelta(seconds=-10))
        cookie = f"{app.config['JWT_ACCESS_COOKIE_NAME']}={access}"

    def key(headers):
        # A context of its own, as in production: the suite's shared one can hold an earlier test's login.
        with app.app_context(), app.test_request_context(headers=headers, environ_base={'REMOTE_ADDR': '203.0.113.7'}):
            return get_user_rate_limit_key()
    for token in (access, refresh):
        assert key({'Authorization': f'Bearer {token}'}) == 'user:42'
    assert key({'Cookie': cookie}) == 'user:42'
    for token in (expired, access + 'x', 'junk', ''):
        assert key({'Authorization': f'Bearer {token}'}) == '203.0.113.7'
    assert key({}) == '203.0.113.7'


@pytest.mark.parametrize('view', ['bookmarks.extract_url_content', 'bookmarks.bulk_import_bookmarks',
                                  'search.supabase_semantic_search', 'auth.supabase_oauth'])
def test_costly_routes_have_their_own_limit(app, view):
    from middleware.rate_limiting import limiter
    name = view.split('.')[1]
    assert any(name in decorated for decorated in limiter.limit_manager._decorated_limits)


def test_production_fails_fast_without_redis(app):
    """Verify production environment raises RuntimeError if REDIS_URL is missing"""
    with patch.dict(os.environ, {'APP_ENV': 'production', 'REDIS_URL': ''}):
        with pytest.raises(RuntimeError) as exc_info:
            init_rate_limiter(app)
        assert "REDIS_URL is required for production rate limiting" in str(exc_info.value)


def test_custom_429_handler(app):
    """Verify 429 error handler returns clean JSON with error and retry_after"""
    init_rate_limiter(app)
    with app.test_request_context():
        # Get custom 429 error handler from registered app handlers
        handler_dict = app.error_handler_spec.get(None, {}).get(429, {})
        assert len(handler_dict) > 0
        handler = list(handler_dict.values())[0]

        class Dummy429Error(Exception):
            description = "60"

        response, status_code = handler(Dummy429Error())
        assert status_code == 429
        data = response.json
        assert data['error'] == 'rate_limit_exceeded'
        assert data['retry_after'] == '60'
