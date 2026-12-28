import pytest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from models import User
from services.auth_service import AuthService

IDENTITIES = [{'provider': 'google', 'identity_data': {'sub': f'google-{email}', 'email': email, 'email_verified': True}}
              for email in ('locked@example.com', 'new_oauth@example.com')]


@pytest.mark.unit
def test_a_password_lockout_leaves_google_sign_in_open():
    mock_uow = MagicMock()
    service = AuthService(mock_uow)

    # Locked user
    user = User(id=1, username='locked_user', email='locked@example.com', password_hash='$2b$12$test')
    user.account_locked_until = datetime.utcnow() + timedelta(minutes=15)

    # A password lockout does not block Google sign-in (otherwise anyone could lock the
    # owner out of every sign-in method with five wrong passwords)
    mock_uow.users.get_by_provider_id.return_value = user
    with patch('flask_jwt_extended.create_access_token', return_value='access'),          patch('flask_jwt_extended.create_refresh_token', return_value='refresh'),          patch('flask_jwt_extended.decode_token', return_value={'jti': 'jti-1'}):
        signed_in, _, _ = service.handle_supabase_oauth({'email': 'locked@example.com', 'id': 'supa_123',
                                                         'email_confirmed_at': '2026-01-01T00:00:00Z', 'identities': IDENTITIES})
    assert signed_in is user


@pytest.mark.unit
def test_oauth_emits_user_registered_event():
    mock_uow = MagicMock()
    service = AuthService(mock_uow)

    mock_uow.users.get_by_email.return_value = None
    mock_uow.users.get_by_provider_id.return_value = None
    mock_uow.users.get_existing_usernames.return_value = set()

    with patch('flask_jwt_extended.create_access_token', return_value='access'), \
         patch('flask_jwt_extended.create_refresh_token', return_value='refresh'), \
         patch('flask_jwt_extended.decode_token', return_value={'jti': 'jti-123'}):

        user, access, refresh = service.handle_supabase_oauth({'email': 'new_oauth@example.com', 'id': 'supa_999',
                                                                 'email_confirmed_at': '2026-01-01T00:00:00Z', 'identities': IDENTITIES})
        assert user is not None
        assert access == 'access'
        # Verify emit was called for UserRegistered
        mock_uow.emit.assert_called_once()
        event = mock_uow.emit.call_args[0][0]
        assert event.__class__.__name__ == 'UserRegistered'
        assert event.email == 'new_oauth@example.com'


def test_a_locked_account_refuses_even_the_right_password(client, app, test_user):
    from models import db
    with app.app_context():
        db.session.get(User, test_user['id']).account_locked_until = datetime.utcnow() + timedelta(minutes=15)
        db.session.commit()
    db.session.expire_all()
    credentials = {'email': test_user['email'], 'password': test_user['password']}
    response = client.post('/api/auth/login', json=credentials)
    assert response.status_code == 401 and response.json['error'] == 'invalid_credentials'
