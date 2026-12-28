"""
Pytest configuration and fixtures for backend tests
"""
import pytest
import os
import sys
from unittest.mock import patch, MagicMock
from typing import Any, Optional
from dotenv import load_dotenv

import time
import threading

# Add backend directory to path
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

load_dotenv()

# .env holds PRODUCTION connection strings. Overwrite them before any test module is imported:
# config.py captures DATABASE_URL at first import, and test_run_production imports run_production
# (which builds an app) during collection. With the real URL in place, create_all()/drop_all()
# ran against production and dropped its tables (Oct 2026).
def _local_test_database(url: str) -> bool:
    """SQLite, or a Postgres server on this machine (the pgvector lane). Nothing else, ever."""
    from sqlalchemy.engine import make_url
    parsed = make_url(url)
    return parsed.get_backend_name() == 'sqlite' or parsed.host in ('localhost', '127.0.0.1', '::1')


_test_db_url = os.getenv('TEST_DATABASE_URL') or 'sqlite:///:memory:'
if not _local_test_database(_test_db_url):
    raise SystemExit(f"TEST_DATABASE_URL must be SQLite or a local Postgres, not {_test_db_url.split('@')[-1]}")
os.environ['DATABASE_URL'] = _test_db_url

# Unset means production (fail closed), so the suite must say what it is.
os.environ['APP_ENV'] = 'testing'

# .env points at production Upstash; without this the suite writes cache keys and rate-limit
# counters there and enqueues RQ jobs that a production worker would later run against the real DB.
# Not 6379 either: that is often the developer's own Redis. Name one to use in TEST_REDIS_URL.
os.environ['REDIS_URL'] = os.getenv('TEST_REDIS_URL', 'redis://127.0.0.1:56379/15')
os.environ['REDIS_HOST'] = '127.0.0.1'
os.environ['REDIS_PORT'] = '56379'
os.environ['REDIS_DB'] = '15'
os.environ.pop('REDIS_PASSWORD', None)
os.environ.pop('REDIS_SSL', None)

# A SENTRY_DSN from .env would make importing run_production report every deliberately
# raised test error to the production Sentry project.
os.environ.pop('SENTRY_DSN', None)
# The acquisition tiers after our own fetch call outside services (a reader, the Wayback Machine).
# Off for the suite so no test reaches the network; tests of those tiers turn them on and mock them.
os.environ['ENABLE_READER_FALLBACK'] = 'false'
os.environ['ENABLE_ARCHIVE_FALLBACK'] = 'false'
os.environ.pop('READER_API_KEY', None)
# A real LLM provider in .env (LLM_PROVIDER, LLM_API_KEY...) must never be reachable from tests: a test
# that forgot to mock the network would spend the developer's balance. Set, not popped: a later
# load_dotenv() only fills in variables that are missing.
for _name, _value in (('LLM_PROVIDER', 'gemini'), ('LLM_BASE_URL', ''), ('LLM_API_KEY', ''),
                      ('LLM_MODEL', ''), ('LLM_FALLBACK_MODEL', ''), ('LLM_JSON_MODE', 'false')):
    os.environ[_name] = _value

@pytest.fixture(autouse=True)
def _reset_gemini_quota_cooldowns():
    """A 429 in one test must not leave its key in cooldown for the next (the state is process-wide)."""
    from core import gemini_quota
    gemini_quota._local.clear()
    yield
    gemini_quota._local.clear()


def pytest_sessionstart(session):
    session._start_time = time.perf_counter()
    print(f"\n[TIMING HOOK] pytest_sessionstart at {time.strftime('%H:%M:%S')}")

def pytest_sessionfinish(session, exitstatus):
    start_finish = time.perf_counter()
    print(f"\n[TIMING HOOK] pytest_sessionfinish starting at {time.strftime('%H:%M:%S')}...")
    active_threads = [t for t in threading.enumerate() if t != threading.main_thread()]
    print(f"[THREAD DUMP] {len(active_threads)} active non-main thread(s) at sessionfinish:")
    for t in active_threads:
        print(f"  - Thread name='{t.name}', daemon={t.daemon}, is_alive={t.is_alive()}, id={t.ident}")
    elapsed = time.perf_counter() - start_finish
    print(f"[TIMING HOOK] pytest_sessionfinish completed in {elapsed:.4f}s")

# Test database URL (use in-memory SQLite for fast tests)
TEST_DATABASE_URL = os.getenv('TEST_DATABASE_URL', 'sqlite:///:memory:')

@pytest.fixture(scope='session')
def app():
    """Create Flask app for testing"""
    # DATABASE_URL was pinned to the test database at the top of this file, before any import.
    test_db_url = os.environ['DATABASE_URL']

    # CRITICAL: Override database URL BEFORE importing create_app
    # This ensures create_app() and all its imports use the test database
    os.environ['BCRYPT_LOG_ROUNDS'] = '4'
    os.environ['DATABASE_URL'] = test_db_url
    os.environ['TESTING'] = 'true'  # Additional flag to indicate testing
    
    from run_production import create_app
    flask_app = create_app()
    flask_app.config['TESTING'] = True
    flask_app.config['BCRYPT_LOG_ROUNDS'] = 4
    flask_app.config['WTF_CSRF_ENABLED'] = False
    flask_app.config['JWT_ACCESS_TOKEN_EXPIRES'] = False  # No expiration for tests
    flask_app.config['JWT_COOKIE_CSRF_PROTECT'] = False  # Disable CSRF for tests
    flask_app.config['JWT_COOKIE_SECURE'] = False  # Allow cookies in test environment
    flask_app.config['JWT_TOKEN_LOCATION'] = ['headers', 'cookies']  # Allow tokens in both headers and cookies
    
    # Explicitly set database URI for SQLite (SQLite doesn't support pool parameters)
    flask_app.config['SQLALCHEMY_DATABASE_URI'] = test_db_url
    # Remove pool parameters for SQLite
    if 'sqlite' in test_db_url.lower():
        flask_app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
            'pool_pre_ping': False,
            'connect_args': {'check_same_thread': False}
        }
    
    # Disable rate limiting in tests to prevent 429 cascades
    flask_app.config['RATELIMIT_ENABLED'] = False
    flask_app.limiter = None
    
    with flask_app.app_context():
        from models import db
        
        # Last line of defence: refuse to run against anything but the intended local test database.
        bound = db.engine.url
        if bound.get_backend_name() != 'sqlite' and not (
                _local_test_database(bound.render_as_string(hide_password=False))
                and bound.render_as_string(hide_password=False) == test_db_url):
            pytest.exit(f"Refusing to run tests: database engine is bound to {bound.host}", returncode=3)

        if bound.get_backend_name() == 'postgresql':
            from sqlalchemy import text
            with db.engine.begin() as conn:
                conn.execute(text('CREATE EXTENSION IF NOT EXISTS vector'))
        db.create_all()
        yield flask_app
        t_app_0 = time.perf_counter()
        print(f"\n[TIMING HOOK] Session fixture 'app' teardown started at {time.strftime('%H:%M:%S')}...")
        try:
            db.drop_all()
        except Exception:
            pass
        t_app_1 = time.perf_counter()
        print(f"[TIMING HOOK] Session fixture 'app' teardown completed in {t_app_1 - t_app_0:.4f}s")

@pytest.fixture
def client(app):
    """Create test client"""
    return app.test_client()

@pytest.fixture
def jwt_headers(app, test_user):
    """Fast in-memory JWT minting for non-auth tests (< 0.1ms)."""
    from flask_jwt_extended import create_access_token
    with app.app_context():
        token = create_access_token(identity=str(test_user['id']))
        return {'Authorization': f'Bearer {token}'}

@pytest.fixture
def auth_headers(jwt_headers):
    """Fast default auth_headers fixture delegating to direct JWT generation."""
    return jwt_headers

@pytest.fixture
def login_headers(client, test_user):
    """Full HTTP login flow for tests explicitly testing the auth endpoint."""
    response = client.post('/api/auth/login', json={
        'email': test_user['email'],
        'password': test_user['password']
    })
    if response.status_code != 200:
        pytest.fail(f"Login failed in login_headers fixture: {response.status_code} - {response.json}")
    token = response.json.get('access_token')
    if not token:
        pytest.fail(f"No access token in login response: {response.json}")
    return {'Authorization': f'Bearer {token}'}

class FakeRedisCache:
    """In-memory Redis cache stub for fast, socketless testing."""
    def __init__(self):
        self.connected = True
        self.store = {}
        self.redis_client = MagicMock()
        # Return mock for keys / exists / set calls
        self.redis_client.keys.return_value = []
        self.redis_client.exists.return_value = False
        self.redis_client.set.return_value = True
        self.redis_client.delete.return_value = True
        self.counters = {}
        self.redis_client.incr.side_effect = self._incr
        self.redis_client.get.side_effect = self.counters.get

    def _incr(self, key):
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    def get_cache(self, key: str):
        return self.store.get(key)

    def set_cache(self, key: str, data: Any, ttl: int = 3600):
        self.store[key] = data
        return True

    def delete_cache(self, *keys: str):
        for key in keys:
            self.store.pop(key, None)
        return True

    def cache_query_result(self, key: str, data: Any, ttl: int = 3600):
        return self.set_cache(key, data, ttl=ttl)

    def invalidate_user_bookmarks(self, user_id: int):
        return self.invalidate_query_cache(f"bookmarks:{user_id}:*")

    def invalidate_query_cache(self, pattern: str):
        import fnmatch
        to_delete = [k for k in self.store.keys() if fnmatch.fnmatch(k, pattern)]
        for k in to_delete:
            self.store.pop(k, None)
        return len(to_delete)

    def invalidate_recommendation_cache(self, user_id: Optional[int] = None):
        if user_id:
            return self.invalidate_query_cache(f"recommendations:{user_id}:*")
        return self.invalidate_query_cache("recommendations:*")

    def get_cache_stats(self):
        return {"connected": True, "keyspace_hits": 0, "keyspace_misses": 0}

@pytest.fixture(autouse=True)
def patch_redis_for_tests(monkeypatch):
    """
    Preserve real RedisCache.__init__ logic while overriding only _try_connect.
    Mutates the existing redis_cache singleton instance in-place so all modules
    holding 'from utils.redis_utils import redis_cache' references use the fake.
    """
    from utils.redis_utils import RedisCache, redis_cache
    fake = FakeRedisCache()

    def fake_try_connect(self):
        self.redis_client = fake.redis_client
        self.connected = True
        return True

    # 1. Class-level patch for any new RedisCache() instantiations
    monkeypatch.setattr(RedisCache, "_try_connect", fake_try_connect)
    
    # 2. In-place attribute mutation on the existing singleton instance object
    monkeypatch.setattr(redis_cache, "redis_client", fake.redis_client)
    monkeypatch.setattr(redis_cache, "connected", True)
    return fake

@pytest.fixture
def mock_external_network_services(monkeypatch):
    """Optional fixture to mock external web scrapers and embedding APIs in unit tests."""
    mock_scrape = MagicMock(return_value={
        'title': 'Test Article',
        'content': 'Test content',
        'headings': ['Heading 1'],
        'meta_description': 'Test description',
        'quality_score': 8
    })
    mock_embed = MagicMock(return_value=[0.1] * 384)
    try:
        monkeypatch.setattr('blueprints.bookmarks.scrape_url_summary', mock_scrape)
        monkeypatch.setattr('utils.embedding_utils.get_embedding', mock_embed)
    except Exception:
        pass
    return mock_scrape, mock_embed

@pytest.fixture
def test_user(app):
    """Create a test user"""
    from models import db, User
    from services.auth_service import AuthService
    import uuid
    
    with app.app_context():
        # Use unique username/email to avoid conflicts
        unique_id = str(uuid.uuid4())[:8]
        username = f'testuser_{unique_id}'
        email = f'test_{unique_id}@example.com'
        
        # Check if user already exists and delete if so
        existing_user = User.query.filter(
            (User.username == username) | (User.email == email)
        ).first()
        if existing_user:
            db.session.delete(existing_user)
            db.session.commit()
        
        user = User(
            username=username,
            email=email,
            password_hash=AuthService(None).hash_password('testpass123')
        )
        db.session.add(user)
        db.session.commit()
        
        yield {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'password': 'testpass123'
        }
        
        # Cleanup
        try:
            db.session.delete(user)
            db.session.commit()
        except:
            db.session.rollback()

@pytest.fixture
def mock_redis():
    """Mock Redis for testing"""
    mock_redis = MagicMock()
    mock_redis.get.return_value = None
    mock_redis.set.return_value = True
    mock_redis.delete.return_value = True
    mock_redis.exists.return_value = False
    return mock_redis

@pytest.fixture
def mock_embedding_model():
    """Mock embedding model for testing"""
    mock_model = MagicMock()
    mock_model.encode.return_value = [[0.1] * 384]  # Mock embedding vector
    return mock_model

@pytest.fixture
def mock_gemini():
    """Mock Gemini API for testing"""
    with patch('utils.gemini_utils.GeminiAnalyzer') as mock:
        mock_instance = MagicMock()
        mock_instance.analyze_text.return_value = {
            'summary': 'Test summary',
            'key_concepts': ['concept1', 'concept2'],
            'difficulty': 'intermediate'
        }
        mock.return_value = mock_instance
        yield mock_instance

