"""Live pipeline events reach SSE clients, and a reconnect resumes right after the last one seen."""
import json
import os
import time

import pytest
import redis

from utils.event_bus import latest_stream_id, valid_stream_id

REDIS_URL = os.getenv('LIVE_REDIS_URL', 'redis://localhost:56379/14')


@pytest.fixture
def real_redis():
    client = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=1)
    try:
        client.ping()
    except redis.RedisError:
        pytest.skip(f'needs a Redis server at {REDIS_URL}')
    client.delete('fuze:events:stream:42')
    yield client
    client.delete('fuze:events:stream:42')


def _publish(client, event_type, bookmark_id=1):
    payload = {"event_id": f"e-{event_type}", "type": event_type, "bookmark_id": bookmark_id, "data": {}}
    return client.xadd('fuze:events:stream:42', {"event": json.dumps(payload)}).decode()


@pytest.fixture
def live(real_redis, monkeypatch):
    """The process's shared reader, on the real Redis, without the pause between reads."""
    from utils import live_events, redis_utils
    monkeypatch.setattr(redis_utils, 'get_stream_client', lambda: real_redis)
    monkeypatch.setattr(redis_utils, 'get_redis_client', lambda: real_redis)
    monkeypatch.setattr(live_events, 'GATHER_SECONDS', 0)
    monkeypatch.setattr(live_events, 'BLOCK_MS', 3000)
    real_redis.delete('fuze:events:stream:43', live_events.WAKE_KEY)
    events, opened = live_events.LiveEvents(), []

    def open_tab(user_id=42, cursor='0-0'):
        opened.append(events.open(user_id, cursor))
        return opened[-1]
    open_tab.hub = events
    yield open_tab
    for tab in opened:
        events.close(tab)
    events._wake()
    if events._reader:
        events._reader.join(timeout=5)
    real_redis.delete('fuze:events:stream:43', live_events.WAKE_KEY)


def _received(tab, count, timeout=2):
    return [tab.events.get(timeout=timeout) for _ in range(count)]


def _wait_until_blocked(live):
    deadline = time.monotonic() + 2
    while not live.hub._waiting and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.1)


def test_events_written_by_producers_reach_the_tab(real_redis, live):
    first = _publish(real_redis, 'bookmark.pipeline.scraping.started')
    second = _publish(real_redis, 'bookmark.pipeline.scraping.completed')
    entries = _received(live(), 2)
    assert [sid for sid, _ in entries] == [first, second]
    assert entries[1][1]['type'] == 'bookmark.pipeline.scraping.completed'
    assert entries[1][1]['category'] == 'success'


def test_each_tab_gets_what_it_missed_and_nothing_twice(real_redis, live):
    seen = _publish(real_redis, 'bookmark.pipeline.scraping.started')
    missed = _publish(real_redis, 'bookmark.pipeline.embedding.completed')
    up_to_date, reconnecting = live(cursor=missed), live(cursor=seen)
    assert [sid for sid, _ in _received(reconnecting, 1)] == [missed]
    new = _publish(real_redis, 'bookmark.pipeline.analysis.completed')
    assert [sid for sid, _ in _received(up_to_date, 1) + _received(reconnecting, 1)] == [new, new]
    assert up_to_date.events.empty() and reconnecting.events.empty()


def test_a_tab_opened_while_the_reader_waits_is_served_at_once(real_redis, live):
    """The blocked read doesn't include its user yet, so without the wake-up it would wait for the read to end."""
    live(user_id=43)
    _wait_until_blocked(live)
    tab = live(user_id=42)
    sent = _publish(real_redis, 'bookmark.pipeline.scraping.started')
    assert _received(tab, 1, timeout=1)[0][0] == sent


def test_users_only_get_their_own_events(real_redis, live):
    mine, theirs = live(user_id=42), live(user_id=43)
    _publish(real_redis, 'bookmark.pipeline.scraping.started')
    _received(mine, 1)
    assert theirs.events.empty()


def test_many_tabs_share_one_connection_and_one_command(real_redis, live):
    for user_id in range(1000, 1100):
        live(user_id=user_id, cursor='0-0')
    _wait_until_blocked(live)
    before = real_redis.info('commandstats')['cmdstat_xread']['calls']
    assert real_redis.info('clients')['blocked_clients'] == 1
    time.sleep(1)
    assert real_redis.info('commandstats')['cmdstat_xread']['calls'] == before


def test_an_unreadable_event_does_not_stop_the_ones_after_it(real_redis, live):
    real_redis.xadd('fuze:events:stream:42', {'event': 'not json'})
    good = _publish(real_redis, 'bookmark.pipeline.scraping.started')
    assert _received(live(), 1)[0][0] == good


def test_tabs_are_told_to_reconnect_when_redis_stays_away(live, monkeypatch):
    from utils import live_events, redis_utils
    monkeypatch.setattr(redis_utils, 'get_stream_client', lambda: None)
    monkeypatch.setattr(live_events, 'MAX_FAILURES', 0)
    assert _received(live(), 1) == [None]
    assert live.hub._reader is None


@pytest.mark.parametrize('value,ok', [
    ('1700000000000-0', True), ('5f3c-uuid', False), (None, False), ('', False), ('1-1\n', False),
    ('18446744073709551616-0', False)])
def test_only_ids_that_redis_accepts_are_used_as_cursors(value, ok):
    assert valid_stream_id(value) is ok


def test_the_newest_entry_is_where_a_new_tab_starts(real_redis):
    assert latest_stream_id(real_redis, 42) == '0-0'
    old = _publish(real_redis, 'old')
    assert latest_stream_id(real_redis, 42) == old
