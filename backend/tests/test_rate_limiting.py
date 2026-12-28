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


def test_counting_requests_costs_no_redis_commands(app):
    with patch.dict(os.environ, {'REDIS_URL': 'redis://127.0.0.1:1/0'}):
        init_rate_limiter(app)
    assert app.config['RATELIMIT_STORAGE_URI'] == 'memory://'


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


@pytest.fixture
def limited_app():
    """The sign-in routes with counting on, which the suite's own app has off."""
    from flask import Flask
    from flask_jwt_extended import JWTManager
    from blueprints.auth import auth_bp
    from middleware.rate_limiting import limiter
    small = Flask(__name__)
    small.config.update(JWT_SECRET_KEY='x' * 48, RATELIMIT_STORAGE_URI='memory://')
    JWTManager(small)
    small.register_blueprint(auth_bp)
    was_enabled, limiter.enabled = limiter.enabled, True
    limiter.init_app(small)
    yield small
    limiter.reset()
    limiter.enabled = was_enabled


@pytest.mark.parametrize('path', ['/api/auth/check-username', '/api/auth/register', '/api/auth/login',
                                  '/api/auth/supabase-oauth', '/api/auth/reset-password'])
def test_a_token_brings_no_new_allowance_to_the_signed_out_routes(limited_app, path):
    """Every account's token used to come with a sign-up limit of its own."""
    from flask_jwt_extended import create_access_token
    left = []
    for user in ('1', '2', '3'):
        with limited_app.app_context():
            token = create_access_token(identity=user)
            response = limited_app.test_client().post(path, json={}, headers={'Authorization': f'Bearer {token}'},
                                                      environ_base={'REMOTE_ADDR': '203.0.113.9'})
        left.append(int(response.headers['X-RateLimit-Remaining']))
    assert left == [left[0], left[0] - 1, left[0] - 2]
