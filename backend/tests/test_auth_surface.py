"""Authenticated surfaces must not accept the wrong token type or leak server-side fields."""
from datetime import timedelta

import pytest
from flask_jwt_extended import create_access_token, create_refresh_token


def test_verify_returns_only_public_profile_fields(client, app, test_user):
    from models import db, User
    with app.app_context():
        user = db.session.get(User, test_user['id'])
        user.user_metadata = {'api_key': {'encrypted': 'ciphertext', 'hash': 'abc'}}
        user.failed_login_count = 3
        db.session.commit()
        token = create_access_token(identity=str(test_user['id']))
    body = client.get('/api/auth/verify', headers={'Authorization': f'Bearer {token}'}).json['user']
    assert set(body) == set(User.PUBLIC_FIELDS)
    assert 'ciphertext' not in str(body)


def test_the_live_stream_rejects_refresh_tokens_expired_tokens_and_query_tokens(client, app, test_user):
    path = '/api/realtime/stream'
    with app.app_context():
        refresh = create_refresh_token(identity=str(test_user['id']))
        access = create_access_token(identity=str(test_user['id']))
        expired = create_access_token(identity=str(test_user['id']), expires_delta=timedelta(seconds=-1))
    assert client.get(path, headers={'Authorization': f'Bearer {refresh}'}).status_code == 401
    assert client.get(path, headers={'Authorization': f'Bearer {expired}'}).status_code == 401
    assert client.get(f'{path}?token={access}').status_code == 401


@pytest.mark.parametrize('path', ['/api/health', '/api/health/database'])
def test_public_health_does_not_leak_details(client, path):
    text = client.get(path).get_data(as_text=True)
    for secret_ish in ('sqlite', 'postgresql', 'host', 'error', 'environment'):
        assert secret_ish not in text.lower()


@pytest.mark.parametrize('path', ['/api/health/queue', '/api/health/detailed', '/metrics'])
def test_operational_endpoints_are_closed_without_a_token(client, monkeypatch, path):
    monkeypatch.delenv('INTERNAL_HEALTH_TOKEN', raising=False)
    monkeypatch.delenv('METRICS_AUTH_TOKEN', raising=False)
    assert client.get(path).status_code == 404


def test_the_live_stream_accepts_an_access_token_or_a_single_use_ticket(client, app, test_user):
    from unittest.mock import patch
    with app.app_context():
        access = create_access_token(identity=str(test_user['id']))
    with client.get('/api/realtime/stream', headers={'Authorization': f'Bearer {access}'}) as response:
        assert response.status_code == 200
    with patch('blueprints.events.consume_stream_ticket', return_value=str(test_user['id'])) as consume:
        with client.get('/api/realtime/stream?ticket=t-123') as response:
            assert response.status_code == 200
    consume.assert_called_once_with('t-123')


def test_a_redis_error_while_a_stream_opens_does_not_replay_old_events(client, app, test_user):
    from unittest.mock import MagicMock, patch
    redis_client, reads = MagicMock(), []
    redis_client.xrevrange.side_effect = [ConnectionError('pool is full'), [(b'5-1', {})]]

    def xread(streams, count, block):
        reads.append(list(streams.values())[0])
        raise GeneratorExit
    redis_client.xread.side_effect = xread
    with app.app_context():
        access = create_access_token(identity=str(test_user['id']))
    with patch('utils.redis_utils.get_pubsub_client', return_value=redis_client):
        response = client.get('/api/realtime/stream', headers={'Authorization': f'Bearer {access}'}, buffered=False)
        chunks = iter(response.response)
        assert b'id: 0-0' not in next(chunks)
        with pytest.raises((GeneratorExit, StopIteration, RuntimeError)):
            next(chunks)
        response.close()
    assert reads == ['5-1']


def test_a_token_with_accents_is_refused_not_an_error(client, monkeypatch):
    monkeypatch.setenv('INTERNAL_HEALTH_TOKEN', 'right')
    monkeypatch.setenv('METRICS_AUTH_TOKEN', 'right')
    assert client.get('/api/health/queue', headers={'X-Internal-Token': 'caf\xe9'}).status_code == 404
    assert client.get('/metrics', headers={'Authorization': 'Bearer caf\xe9'}).status_code == 401
