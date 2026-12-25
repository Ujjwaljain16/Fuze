"""
Unit tests for user API key blueprint
"""
import pytest
from unittest.mock import patch, MagicMock

@pytest.mark.unit
@pytest.mark.requires_db
class TestUserAPIKey:
    """Test user API key endpoints"""
    
    def test_add_api_key(self, client, auth_headers, test_user):
        """Test adding an API key"""
        with patch('blueprints.user_api_key.get_multi_user_api_manager') as mock_manager:
            mock_add_key = MagicMock(return_value=True)
            mock_manager.return_value = (mock_add_key, None, None, None, MagicMock())
            
            response = client.post('/api/user/api-key', json={
                'api_key': 'AIzaSyTest123456789012345678901234567890',
                'api_key_name': 'Test Key'
            }, headers=auth_headers)
            
            assert response.status_code == 200
            data = response.json
            assert 'message' in data
    
    def test_add_api_key_invalid_format(self, client, auth_headers):
        """Test adding an API key with invalid format"""
        response = client.post('/api/user/api-key', json={
            'api_key': 'invalid-key',
            'api_key_name': 'Test Key'
        }, headers=auth_headers)
        
        assert response.status_code == 400
    
    @pytest.mark.parametrize('key', [
        'AQ.Ab8RN6FakeNewStyleKeyForTests_0123456789',   # the newer Google key shape (fake)
        'AIzaSyFakeOldStyleKeyForTests0123456789',
    ])
    def test_both_google_key_shapes_are_accepted(self, client, auth_headers, key):
        with patch('blueprints.user_api_key.get_multi_user_api_manager') as mock_manager:
            add = MagicMock(return_value=True)
            mock_manager.return_value = (add, None, None, None, MagicMock())
            response = client.post('/api/user/api-key', json={'api_key': key}, headers=auth_headers)
        assert response.status_code == 200
        assert add.call_args.args[1] == key

    @pytest.mark.parametrize('key', [
        'AQ.too-short',
        'AQ.has a space inside 0123456789',
        'AQ.has\nnewline_0123456789abcdef',
        'AQ.quote"and<angle>_0123456789',
        'A' * 300,
    ])
    def test_a_key_that_is_not_one_plain_token_is_refused(self, client, auth_headers, key):
        response = client.post('/api/user/api-key', json={'api_key': key}, headers=auth_headers)
        assert response.status_code == 400

    def test_get_api_key_info(self, client, auth_headers, test_user, app):
        """Test getting API key info"""
        from models import db, User
        
        with app.app_context():
            user = User.query.get(test_user['id'])
            user.user_metadata = {
                'api_key': {
                    'name': 'Test Key',
                    'status': 'active',
                    'created_at': '2024-01-01T00:00:00'
                }
            }
            db.session.commit()
        
        response = client.get('/api/user/api-key', headers=auth_headers)
        assert response.status_code == 200
        data = response.json
        assert 'has_api_key' in data
    
    def test_delete_api_key(self, client, auth_headers):
        """Test deleting an API key"""
        with patch('blueprints.user_api_key.get_multi_user_api_manager') as mock_manager:
            mock_manager.return_value = (None, None, None, None, MagicMock())
            
            response = client.delete('/api/user/api-key', headers=auth_headers)
            # May return 200 or 404 depending on whether key exists
            assert response.status_code in [200, 404]
    
    def test_get_api_key_status(self, client, auth_headers):
        """Test getting API key status"""
        response = client.get('/api/user/api-key/status', headers=auth_headers)
        assert response.status_code == 200
        data = response.json
        assert 'has_api_key' in data



def test_a_saved_key_is_reported_after_a_restart_or_on_another_worker(app, client, auth_headers, test_user):
    """has_api_key read only a per-process in-memory map, so after a restart (or on the other
    gunicorn worker) users with a saved key were told to add one."""
    from sqlalchemy.orm.attributes import flag_modified
    from models import db, User
    from services.multi_user_api_manager import api_manager
    with app.app_context():
        user = db.session.get(User, test_user['id'])
        meta = dict(user.user_metadata or {})
        meta['api_key'] = {'encrypted': 'gAAAA-not-decrypted-here', 'status': 'active'}
        user.user_metadata = meta
        flag_modified(user, 'user_metadata')
        db.session.commit()
    with api_manager.lock:
        api_manager.user_api_keys.pop(test_user['id'], None)  # a fresh process knows nothing

    status = client.get('/api/user/api-key/status', headers=auth_headers)
    assert status.status_code == 200 and status.json['has_api_key'] is True
    summary = client.get('/api/dashboard/summary', headers=auth_headers)
    assert summary.status_code == 200 and summary.json['apiKeyStatus']['has_api_key'] is True


def test_no_saved_key_is_still_reported_as_none(app, client, auth_headers, test_user):
    from services.multi_user_api_manager import api_manager
    with api_manager.lock:
        api_manager.user_api_keys.pop(test_user['id'], None)
    status = client.get('/api/user/api-key/status', headers=auth_headers)
    assert status.status_code == 200 and status.json['has_api_key'] is False


OWN_KEY = 'AQ.Ab8RN6FakeOwnKeyForTests_0123456789abcdef'
PROVIDER_KEY = 'sk-provider-key-not-for-google-0123456789'


@pytest.fixture
def provider_on(monkeypatch):
    for name, value in {'LLM_PROVIDER': 'openai_compat', 'LLM_BASE_URL': 'https://api.example.test/v1',
                        'LLM_API_KEY': PROVIDER_KEY, 'LLM_MODEL': 'vendor/model-a'}.items():
        monkeypatch.setenv(name, value)
    from utils.unified_config import reload_config
    reload_config()
    yield
    monkeypatch.undo()
    reload_config()


class _FakeAnalyzer:
    tested = []

    def __init__(self, api_key=None, provider=None):
        _FakeAnalyzer.tested.append((api_key, provider))

    def validate_key(self):
        return True


def _save_own_key(app, user_id):
    from services.multi_user_api_manager import api_manager
    with app.app_context():
        assert api_manager.add_user_api_key(user_id, OWN_KEY)


def test_the_key_test_checks_the_users_own_key_when_a_provider_serves_the_deployment(app, client, auth_headers,
                                                                                     test_user, provider_on):
    """With LLM_PROVIDER on, get_user_api_key returns the provider's key; the test sent that to Google, which
    rejected it as an invalid API key, so every saved key looked broken."""
    _save_own_key(app, test_user['id'])
    _FakeAnalyzer.tested = []
    with patch('utils.gemini_utils.GeminiAnalyzer', _FakeAnalyzer):
        res = client.post('/api/user/api-key/test', headers=auth_headers)
    assert res.status_code == 200 and res.json['valid'] is True
    assert _FakeAnalyzer.tested == [(OWN_KEY, 'gemini')]
    assert 'not used' in res.json['message']


def test_the_key_test_checks_the_users_own_key_without_a_provider(app, client, auth_headers, test_user):
    _save_own_key(app, test_user['id'])
    _FakeAnalyzer.tested = []
    with patch('utils.gemini_utils.GeminiAnalyzer', _FakeAnalyzer):
        res = client.post('/api/user/api-key/test', headers=auth_headers)
    assert res.json['valid'] is True and _FakeAnalyzer.tested == [(OWN_KEY, 'gemini')]
    assert res.json['message'] == 'API key is valid and working'


def test_the_key_test_says_so_when_no_key_is_saved(app, client, auth_headers, test_user, provider_on):
    from services.multi_user_api_manager import api_manager
    with api_manager.lock:
        api_manager.user_api_keys.pop(test_user['id'], None)
    _FakeAnalyzer.tested = []
    with patch('utils.gemini_utils.GeminiAnalyzer', _FakeAnalyzer):
        res = client.post('/api/user/api-key/test', headers=auth_headers)
    assert res.json['valid'] is False and 'No API key saved' in res.json['message']
    assert _FakeAnalyzer.tested == []  # the provider's key is never sent to Google


def test_removing_a_key_never_revokes_the_servers_own_key(app, client, auth_headers, test_user, provider_on):
    """With LLM_PROVIDER on, the key looked up for revocation was the provider's, shared by everybody."""
    from models import db
    _save_own_key(app, test_user['id'])
    db.session.expire_all()  # the fixture's session, which the request reuses, still holds the user without a key
    with patch('services.api_key_revocation_manager.APIKeyRevocationManager.revoke_api_key') as revoke:
        assert client.delete('/api/user/api-key', headers=auth_headers).status_code == 200
    assert [call.args[0] for call in revoke.call_args_list] == [OWN_KEY]


def test_a_key_replaced_by_another_process_is_noticed(app, test_user, monkeypatch):
    import time
    from services import multi_user_api_manager as manager
    here, elsewhere = manager.MultiUserAPIManager(), manager.MultiUserAPIManager()
    new_key = OWN_KEY + '_new'
    with app.app_context():
        assert here.add_user_api_key(test_user['id'], OWN_KEY)
        assert elsewhere.add_user_api_key(test_user['id'], new_key)
        assert here.get_user_api_key(test_user['id']) == OWN_KEY
        later = time.monotonic() + manager.KEY_CACHE_SECONDS + 1
        monkeypatch.setattr(manager.time, 'monotonic', lambda: later)
        assert here.get_user_api_key(test_user['id']) == new_key


def test_a_key_that_could_not_be_saved_is_not_used(app, monkeypatch):
    from services.multi_user_api_manager import MultiUserAPIManager
    manager = MultiUserAPIManager()
    with app.app_context():
        assert manager.add_user_api_key(987654321, OWN_KEY) is False   # no such user
    assert 987654321 not in manager.user_api_keys


def test_a_lookup_failure_does_not_hand_out_the_shared_key_uncounted(app, monkeypatch):
    from services.multi_user_api_manager import MultiUserAPIManager
    monkeypatch.setenv('GEMINI_API_KEY', 'shared-key')
    manager = MultiUserAPIManager()
    monkeypatch.setattr(manager, '_own_key', lambda user_id: 1 / 0)
    with app.app_context():
        assert manager.get_user_api_key(1) == ''
