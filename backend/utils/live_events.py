"""
Live events for all open tabs of this process, read from Redis by a single thread.

A blocking read per tab took a Redis connection per tab, and an idle tab used 144 commands an hour of a plan that
allows 500,000 a month. One command can wait on the streams of every user with a tab open here, so the cost no
longer depends on how many tabs there are.
"""

import json
import queue
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from core.logging_config import get_logger
from utils.event_bus import EventTranslator, user_stream_key

logger = get_logger(__name__)

BLOCK_MS = 60_000
READ_COUNT = 50
GATHER_SECONDS = 1   # between reads, so that a burst of events takes one command and not one each
MAX_FAILURES = 10
WAKE_KEY = 'fuze:events:wake'   # written when a tab opens, because the reader doesn't watch its user's stream yet

StreamId = Tuple[int, int]


def _parse_id(value: str) -> StreamId:
    ms, sequence = value.split('-')
    return int(ms), int(sequence)


class Tab:
    """One open tab. `events` yields (stream id, public event), or None when the reader gave up on Redis."""

    def __init__(self, user_id: int, cursor: str):
        self.user_id = user_id
        self.cursor = _parse_id(cursor)
        self.events: queue.Queue = queue.Queue()


class LiveEvents:
    def __init__(self):
        self._lock = threading.Lock()
        self._tabs: Dict[int, List[Tab]] = {}
        self._reader: Optional[threading.Thread] = None
        self._waiting = False   # the reader is blocked in Redis and nobody has woken it yet

    def open(self, user_id: int, cursor: str) -> Tab:
        """Start receiving the user's events that come after `cursor`."""
        tab = Tab(user_id, cursor)
        with self._lock:
            self._tabs.setdefault(user_id, []).append(tab)
            wake, self._waiting = self._waiting, False
            if self._reader is None:
                self._reader = threading.Thread(target=self._read, name='live-events', daemon=True)
                self._reader.start()
        if wake:
            self._wake()
        return tab

    def close(self, tab: Tab) -> None:
        with self._lock:
            tabs = self._tabs.get(tab.user_id, [])
            if tab in tabs:
                tabs.remove(tab)
            if not tabs:
                self._tabs.pop(tab.user_id, None)

    def _wake(self) -> None:
        from utils.redis_utils import get_redis_client
        try:
            client: Any = get_redis_client()
            client.xadd(WAKE_KEY, {'opened': 1}, maxlen=1, approximate=False)
        except Exception as e:
            # The new tab is watched from the next read on, at most BLOCK_MS away.
            logger.warning(f"live_events_wake_failed: {e}")

    def _read(self) -> None:
        from utils.redis_utils import get_stream_client
        woken = '0-0'
        failures = 0
        response: Any
        while True:
            with self._lock:
                if not self._tabs:
                    self._reader = None
                    return
                streams = {user_stream_key(user_id): '%d-%d' % min(tab.cursor for tab in tabs)
                           for user_id, tabs in self._tabs.items()}
                streams[WAKE_KEY] = woken
                self._waiting = True
            try:
                client: Any = get_stream_client()
                response = client.xread(streams, count=READ_COUNT, block=BLOCK_MS) or []
                failures = 0
            except Exception as e:
                failures += 1
                if failures > MAX_FAILURES:
                    logger.error(f"live_events_reader_stopped: {e}")
                    self._close_all()
                    return
                time.sleep(1)
                continue
            finally:
                self._waiting = False

            more = False
            for key, messages in response:
                if key.decode() == WAKE_KEY:
                    woken = messages[-1][0].decode()
                    continue
                self._deliver(int(key.decode().rsplit(':', 1)[1]), messages)
                more = more or len(messages) == READ_COUNT
            if response and not more:
                time.sleep(GATHER_SECONDS)

    def _deliver(self, user_id: int, messages) -> None:
        with self._lock:
            tabs = list(self._tabs.get(user_id, []))
        for raw_id, fields in messages:
            stream_id = raw_id.decode()
            position, event = _parse_id(stream_id), _public_event(fields)
            for tab in tabs:
                # Tabs of one user can be at different places: one that reconnects still gets what it missed.
                if position > tab.cursor:
                    tab.cursor = position
                    if event is not None:
                        tab.events.put((stream_id, event))

    def _close_all(self) -> None:
        with self._lock:
            tabs = [tab for of_user in self._tabs.values() for tab in of_user]
            self._tabs.clear()
            self._reader = None
        for tab in tabs:
            tab.events.put(None)


def _public_event(fields) -> Optional[Dict[str, Any]]:
    try:
        return EventTranslator.translate_to_public(json.loads(fields[b'event']))
    except Exception as e:
        logger.warning(f"live_event_unreadable: {e}")   # skipped: raising would stop every other tab's events too
        return None


live_events = LiveEvents()
