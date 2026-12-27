"""Per-user version numbers used in cache keys.

Bumping one makes every result cached under it unreachable at once, in one command, without having to know or
find the keys: they expire by themselves. Finding them means a SCAN over everybody's keys.

The content version covers results computed from a user's content or context. The lists version covers pages of
bookmarks and projects, which also change when nothing a recommendation depends on does.
"""

from core.logging_config import get_logger

logger = get_logger(__name__)


def _key(user_id) -> str:
    return f"content_version:{user_id}"


def _lists_key(user_id) -> str:
    return f"lists_version:{user_id}"


def _read(key: str) -> int:
    try:
        from utils.redis_utils import redis_cache
        client = getattr(redis_cache, "redis_client", None)
        value = client.get(key) if client is not None else None
        return int(value) if value else 0
    except Exception as e:
        logger.warning("content_version_read_failed", extra={"key": key, "error": str(e)})
        return -1  # unknown version: callers' cache keys won't match anything stored


def _bump(key: str) -> None:
    try:
        from utils.redis_utils import redis_cache
        client = getattr(redis_cache, "redis_client", None)
        if client is not None:
            client.incr(key)
    except Exception as e:
        logger.warning("content_version_bump_failed", extra={"key": key, "error": str(e)})


def get_content_version(user_id) -> int:
    return _read(_key(user_id))


def bump_content_version(user_id) -> None:
    _bump(_key(user_id))


def get_lists_version(user_id) -> int:
    return _read(_lists_key(user_id))


def bump_lists_version(user_id) -> None:
    _bump(_lists_key(user_id))
