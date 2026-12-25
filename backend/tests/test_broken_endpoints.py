"""Endpoints that used to fail every time, or fail after already succeeding."""
import time
import uuid
from unittest.mock import patch

from flask_jwt_extended import create_access_token


def test_quick_save_succeeds_when_the_queue_is_down(client, auth_headers):
    """The bookmark is committed before the enqueue; a queue outage used to turn that into a 500."""
    with patch('services.task_queue.is_rq_available', return_value=False):
        response = client.post('/api/bookmarks/quick-save', json={'url': 'https://example.com/q', 'title': 'Q'},
                               headers=auth_headers)
    assert response.status_code == 201


def test_removed_analysis_endpoints_are_gone(client, auth_headers):
    for path in ('/api/recommendations/analysis/start-background', '/api/recommendations/analysis/batch-analyze'):
        assert client.post(path, json={}, headers=auth_headers).status_code in (404, 405)


def _oauth_user(app, password_set=False):
    from models import db, User
    from services.auth_service import AuthService
    with app.app_context():
        meta = {'supabase_user_id': 'google-1'}
        if password_set:
            meta['password_set'] = True
        tag = uuid.uuid4().hex   # the clock has coarse resolution on Windows: two users could collide on email
        user = User(username=f'g_{tag}', email=f'g{tag}@example.com',
                    password_hash=AuthService(None).hash_password('random-unknown-pw-1'), provider_name='google',
                    provider_user_id='google-1', user_metadata=meta)
        db.session.add(user)
        db.session.commit()
        return user.id


def test_google_account_can_set_its_first_password_after_a_recent_sign_in(client, app):
    user_id = _oauth_user(app)
    with app.app_context():
        token = create_access_token(identity=str(user_id))
    response = client.post('/api/auth/set-password', json={'new_password': 'NewPassw0rd!'},
                           headers={'Authorization': f'Bearer {token}'})
    assert response.status_code == 200, response.json

    from models import db, User
    with app.app_context():
        assert db.session.get(User, user_id).user_metadata.get('password_set') is True
    # from now on the current password is required, like any account
    response = client.post('/api/auth/set-password', json={'new_password': 'Another1Pass!'},
                           headers={'Authorization': f'Bearer {token}'})
    assert response.status_code == 400


def test_first_password_needs_a_recent_sign_in(client, app):
    user_id = _oauth_user(app)
    with app.app_context():
        token = create_access_token(identity=str(user_id))
    with patch('blueprints.auth.time.time', return_value=time.time() + 3600):
        response = client.post('/api/auth/set-password', json={'new_password': 'NewPassw0rd!'},
                               headers={'Authorization': f'Bearer {token}'})
    assert response.status_code == 403
    assert response.json['error'] == 'recent_sign_in_required'


def test_a_refreshed_token_does_not_count_as_a_recent_sign_in(client, app):
    """A refresh mints a token with a fresh iat; the session itself began long ago."""
    from datetime import datetime, timedelta
    from models import db, TokenFamily
    user_id = _oauth_user(app)
    with app.app_context():
        db.session.add(TokenFamily(user_id=user_id, family_id='fam-old', current_jti='j',
                                   created_at=datetime.utcnow() - timedelta(days=30)))
        db.session.commit()
        token = create_access_token(identity=str(user_id), additional_claims={'family_id': 'fam-old'})
    response = client.post('/api/auth/set-password', json={'new_password': 'NewPassw0rd!'},
                           headers={'Authorization': f'Bearer {token}'})
    assert response.status_code == 403
