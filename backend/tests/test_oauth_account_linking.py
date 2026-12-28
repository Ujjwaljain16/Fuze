"""Google sign-in must never hand an existing password account to whoever controls the Google identity, or vice versa."""
from unittest.mock import MagicMock, patch

import pytest

CONFIRMED = '2026-01-01T00:00:00Z'


@pytest.fixture(autouse=True)
def supabase_env(monkeypatch):
    monkeypatch.setenv('SUPABASE_URL', 'https://supabase.example')
    monkeypatch.setenv('SUPABASE_ANON_KEY', 'anon')


def _supabase_returns(user_payload, status=200):
    resp = MagicMock(status_code=status)
    resp.json.return_value = user_payload
    return patch('blueprints.auth.requests.get', return_value=resp)


def _oauth(client, payload):
    with _supabase_returns(payload):
        return client.post('/api/auth/supabase-oauth', json={'access_token': 'supa-token'})


def test_pre_registered_password_account_is_not_taken_over(client, test_user):
    """Attacker registers the victim's email with a password; the victim then uses Google."""
    response = _oauth(client, _google(test_user['email'], 'google-victim'))
    assert response.status_code == 409
    assert response.json['error'] == 'account_link_required'
    assert 'access_token' not in response.json


def test_unverified_provider_email_is_rejected(client):
    response = _oauth(client, {'id': 'google-x', 'email': 'new-person@example.com'})
    assert response.status_code == 403


def test_a_confirmed_address_without_google_opens_no_account(client, login_headers, test_user):
    """Supabase can confirm any address on a password sign-up, so its word alone proves nothing."""
    payload = {**_google('victim@example.com'),
               'identities': [{'provider': 'email', 'identity_data': {'email': 'victim@example.com', 'email_verified': True}}]}
    assert _oauth(client, payload).status_code == 403

    payload = {**_google(test_user['email']), 'identities': []}
    with _supabase_returns(payload):
        linked = client.post('/api/auth/link-oauth', json={'access_token': 'supa-token'}, headers=login_headers)
    assert linked.status_code == 403


def test_new_google_user_is_created_then_signs_back_in(client):
    payload = _google('brand-new@example.com', 'google-new')
    first = _oauth(client, payload)
    second = _oauth(client, payload)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json['user']['id'] == second.json['user']['id']
    assert second.json['refresh_token']


def test_owner_links_google_after_signing_in_with_password(client, login_headers, test_user):
    payload = _google(test_user['email'], 'google-owner')
    with _supabase_returns(payload):
        linked = client.post('/api/auth/link-oauth', json={'access_token': 'supa-token'}, headers=login_headers)
    assert linked.status_code == 200

    response = _oauth(client, payload)
    assert response.status_code == 200
    assert response.json['user']['id'] == test_user['id']


def test_link_rejects_a_google_account_with_another_email(client, login_headers):
    payload = _google('someone-else@example.com', 'google-other')
    with _supabase_returns(payload):
        response = client.post('/api/auth/link-oauth', json={'access_token': 'supa-token'}, headers=login_headers)
    assert response.status_code == 403


def test_link_requires_a_session(client):
    with _supabase_returns({'id': 'g', 'email': 'a@example.com', 'email_confirmed_at': CONFIRMED}):
        response = client.post('/api/auth/link-oauth', json={'access_token': 'supa-token'})
    assert response.status_code == 401


# ---------------------------------------------------------------- resetting a password with Google

NEW_PASSWORD = 'a-new-password-1'


def _google(account_email, user_id=None, **identity):
    data = {'sub': f'sub-{account_email}', 'email': account_email, 'email_verified': True, **identity}
    return {'id': user_id or f'google-{account_email}', 'email': account_email, 'email_confirmed_at': CONFIRMED,
            'identities': [{'provider': 'google', 'identity_data': data}]}


def _reset(client, payload, password=NEW_PASSWORD):
    with _supabase_returns(payload):
        return client.post('/api/auth/reset-password', json={'access_token': 'supa-token', 'new_password': password})


def _login(client, email, password):
    return client.post('/api/auth/login', json={'email': email, 'password': password})


def test_the_owner_of_the_email_resets_the_password_and_every_session_ends(client, test_user):
    before = _login(client, test_user['email'], test_user['password']).json
    with patch('core.sessions.mark_family_revoked') as mark:
        reset = _reset(client, _google(test_user['email']))
    assert reset.status_code == 200 and reset.json['user']['id'] == test_user['id']
    assert mark.call_count == 1  # the old session's access tokens stop working at once
    refresh = [client.post('/api/auth/refresh', headers={'Authorization': f"Bearer {s['refresh_token']}"}).status_code
               for s in (before, reset.json)]
    assert refresh == [401, 200]
    assert _login(client, test_user['email'], test_user['password']).status_code == 401
    assert _login(client, test_user['email'], NEW_PASSWORD).status_code == 200


@pytest.mark.parametrize('connected_before,kept', [('google-{email}', True), ('someone-else', False), (None, False)])
def test_a_reset_keeps_the_gemini_key_only_for_the_same_google_account(client, app, test_user, connected_before, kept):
    from models import User, db
    with app.app_context():
        user = db.session.get(User, test_user['id'])
        user.provider_user_id = connected_before and connected_before.format(email=test_user['email'])
        user.user_metadata = {'api_key': {'encrypted': 'x'}, 'other': 1}
        db.session.commit()
    db.session.remove()  # the suite's shared session still holds the user as it was
    assert _reset(client, _google(test_user['email'])).status_code == 200
    with app.app_context():
        metadata = db.session.get(User, test_user['id']).user_metadata
    assert ('api_key' in metadata, metadata['other'], metadata['password_set']) == (kept, 1, True)


def test_a_reset_replaces_the_google_account_connected_before(client, app, test_user):
    """The old one may be an intruder's, or an id from before the sign-in service was moved."""
    from models import User, db
    with app.app_context():
        user = db.session.get(User, test_user['id'])
        user.provider_name, user.provider_user_id = 'google', f"before-{test_user['id']}"
        db.session.commit()
    assert _oauth(client, _google(test_user['email'])).status_code == 409
    assert _reset(client, _google(test_user['email'])).status_code == 200
    assert _oauth(client, _google(test_user['email'])).json['user']['id'] == test_user['id']
    assert _oauth(client, _google(test_user['email'], f"before-{test_user['id']}", sub='another-google-account')).status_code == 409


def test_google_sign_in_survives_a_new_supabase_project(client, app):
    """Moving to another project gave the same Google account a new Supabase id, and its owner could not get in."""
    from models import User, db
    email = 'moved@example.com'
    user_id = _oauth(client, _google(email, 'id-in-first-project')).json['user']['id']
    assert _oauth(client, _google(email, 'id-in-second-project')).json['user']['id'] == user_id
    assert _oauth(client, _google(email, 'id-in-third-project', sub='another-google-account')).status_code == 409

    with app.app_context():
        db.session.get(User, user_id).provider_user_id = 'id-in-second-project'  # as accounts were stored before
        db.session.commit()
    db.session.remove()
    for project in ('second', 'third'):
        assert _oauth(client, _google(email, f'id-in-{project}-project')).json['user']['id'] == user_id


@pytest.mark.parametrize('change', [
    {'identities': []},
    {'identities': None},
    {'identities': [{'provider': 'email', 'identity_data': {'email_verified': True}}]},
    {'email_confirmed_at': None},
])
def test_an_address_google_did_not_verify_resets_nothing(client, test_user, change):
    payload = {**_google(test_user['email']), **change}
    if payload['identities']:
        payload['identities'][0]['identity_data']['email'] = test_user['email']
    assert _reset(client, payload).status_code == 403
    assert _login(client, test_user['email'], test_user['password']).status_code == 200


@pytest.mark.parametrize('identity', [{'email_verified': False}, {'email': 'someone-else@example.com'}])
def test_the_verified_google_address_must_be_the_accounts_own(client, test_user, identity):
    assert _reset(client, _google(test_user['email'], **identity)).status_code == 403


def test_a_reset_needs_an_account_and_a_strong_password(client, test_user):
    nobody = _reset(client, _google('nobody@example.com'))
    assert nobody.status_code == 403 and nobody.json['error'] == 'reset_rejected'
    assert _oauth(client, _google('nobody@example.com')).status_code == 200  # and it created no account before this
    weak = _reset(client, _google(test_user['email']), 'short')
    assert weak.status_code == 400 and weak.json['error'] == 'weak_password'


def test_a_reset_lifts_both_login_locks(client, app, test_user):
    from datetime import datetime, timedelta
    from models import User, db
    with app.app_context():
        db.session.get(User, test_user['id']).account_locked_until = datetime.utcnow() + timedelta(hours=1)
        db.session.commit()
    db.session.expire_all()  # requests in a test share one session, which still holds the user unlocked
    assert _login(client, test_user['email'], test_user['password']).status_code == 401
    with patch('core.login_throttle.clear_client_failures') as clear:
        assert _reset(client, _google(test_user['email'])).status_code == 200
    clear.assert_called_once_with(test_user['id'], '127.0.0.1')
    with app.app_context():
        assert db.session.get(User, test_user['id']).account_locked_until is None
