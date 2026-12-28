"""A stopped background worker must show up, because pages keep loading without one."""
import os
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from models import SavedContent, db
from services import worker_status
from web import health

NOW = datetime(2026, 12, 28, 12, 0)
LIVE_REDIS_URL = os.getenv('LIVE_REDIS_URL', 'redis://localhost:56379/14')


@pytest.fixture(autouse=True)
def ask_again():
    health._workers_seen.update(at=None, stopped=[])
    yield
    health._workers_seen.update(at=None, stopped=[])


def _listening(*queues):
    return patch('rq.Worker.all', return_value=[MagicMock(queue_names=lambda name=name: [name]) for name in queues])


def _waiting(app, user_id, queued_for, minutes):
    db.session.add(SavedContent(user_id=user_id, url=f'https://example.com/{queued_for}/{minutes}', title='t',
                                queued_for=queued_for, import_queued_at=NOW - timedelta(minutes=minutes)))
    db.session.commit()


@pytest.mark.parametrize('own_worker,listening,stopped', [
    ('true', ['default', 'high', 'instagram'], []),
    ('true', ['default', 'high'], ['instagram']),
    ('true', ['instagram'], ['default', 'high']),
    ('false', ['default', 'high'], []),
])
def test_every_needed_queue_has_a_worker(app, monkeypatch, own_worker, listening, stopped):
    monkeypatch.setenv('INSTAGRAM_OWN_WORKER', own_worker)
    with app.app_context(), _listening(*listening):
        assert worker_status.stopped_workers(NOW) == stopped


@pytest.mark.parametrize('queued_for,minutes,stopped', [
    ('fetch', 31, ['page']), ('index', 31, ['page']), ('fetch', 29, []),
    (None, 600, []), ('describe', 600, []),     # imports and descriptions may wait their turn for hours
])
def test_the_page_worker_is_judged_by_the_saves_it_leaves_waiting(app, test_user, queued_for, minutes, stopped):
    with app.app_context(), _listening('default', 'high'):
        _waiting(app, test_user['id'], queued_for, minutes)
        assert worker_status.stopped_workers(NOW) == stopped


def test_the_public_check_answers_up_or_down_and_asks_once_a_minute(client):
    with patch.object(health, 'stopped_workers', return_value=['instagram']) as check:
        answers = [client.get('/health/workers') for _ in range(3)]
    assert [a.status_code for a in answers] == [503] * 3
    assert answers[0].json['stopped'] == ['instagram']
    assert check.call_count == 1

    health._workers_seen.update(at=None)
    with patch.object(health, 'stopped_workers', return_value=[]):
        assert client.get('/health/workers').json == {'status': 'running', 'stopped': []}


def test_an_outage_of_the_check_is_not_a_stopped_worker(client):
    with patch.object(health, 'stopped_workers', side_effect=ConnectionError('redis is down')):
        response = client.get('/health/workers')
    assert (response.status_code, response.json['status']) == (200, 'unknown')


def test_queue_health_covers_every_queue_and_the_pages_in_postgres(client, app, monkeypatch, test_user):
    monkeypatch.setenv('INTERNAL_HEALTH_TOKEN', 'internal')
    monkeypatch.setenv('INSTAGRAM_OWN_WORKER', 'true')
    with app.app_context():
        _waiting(app, test_user['id'], 'fetch', 5)
    with patch.object(health, 'get_queue_stats', side_effect=lambda name: {'status': 'connected', 'depth': len(name)}):
        body = client.get('/health/queue', headers={'X-Internal-Token': 'internal'}).json
    assert set(body['queues']) == {'default', 'high', 'instagram'}
    assert [(p['kind'], p['waiting']) for p in body['pages']] == [('fetch', 1)]
    with patch.object(health, 'get_queue_stats', side_effect=lambda name: {'status': 'error' if name == 'high' else 'connected'}):
        assert client.get('/health/queue', headers={'X-Internal-Token': 'internal'}).status_code == 503


def test_a_real_worker_is_seen_until_it_leaves(app, monkeypatch):
    redis = pytest.importorskip('redis')
    connection = redis.Redis.from_url(LIVE_REDIS_URL, socket_connect_timeout=1)
    try:
        connection.ping()
    except redis.RedisError:
        pytest.skip(f'no Redis at {LIVE_REDIS_URL}')
    from worker import build_worker
    monkeypatch.setenv('INSTAGRAM_OWN_WORKER', 'false')
    worker = build_worker('default', connection, 'worker-status-test')
    with app.app_context(), patch('services.task_queue.get_redis_connection', return_value=connection):
        worker.register_birth()
        try:
            assert worker_status.stopped_workers(NOW) == ['high']
        finally:
            worker.register_death()
            connection.delete(worker.key)
        assert worker_status.stopped_workers(NOW) == ['default', 'high']
