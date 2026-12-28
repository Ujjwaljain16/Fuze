"""Transcripts that a user's own Chrome fetches for videos saved elsewhere, such as from a phone.

YouTube shows a transcript to a browser and nothing to a server. Someone who turned this on in the extension has their
new videos wait for it, because Gemini's notes cost a request and say less. The extension asks for the waiting videos
every half hour while Chrome is open; when it has not asked for a day, videos are read by Gemini at once.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Set

from core.logging_config import get_logger
from services.video_reader import MAY_PASS, OUT_OF_QUOTA, WAITING_FOR_BROWSER, YOUTUBE

logger = get_logger(__name__)

_SEEN_KEY = "fuze:browser_transcripts:{}"
_SEEN_FOR = timedelta(days=1)
_AT_ONCE = 3  # each one opens a tab for some seconds
_SAVED_WITHIN = timedelta(days=30)


def _redis():
    from services.task_queue import get_redis_connection
    return get_redis_connection()


def browser_is_around(user_id: int) -> bool:
    try:
        return bool(_redis().exists(_SEEN_KEY.format(user_id)))
    except Exception:
        logger.warning("browser_transcripts_unknown", exc_info=True)
        return False


def waiting_for_browser(session, bookmarks) -> Set[int]:
    """Ids of those bookmarks whose video is kept for the user's browser."""
    from models import BookmarkMetadata
    videos = [b.id for b in bookmarks if b.strategy_used == YOUTUBE]
    if not videos:
        return set()
    payload = BookmarkMetadata.jsonb_payload
    rows = session.query(BookmarkMetadata.bookmark_id).filter(
        BookmarkMetadata.bookmark_id.in_(videos), payload['video_read'].as_string() == WAITING_FOR_BROWSER,
        payload['no_transcript'].as_string().is_(None))
    return {bookmark_id for bookmark_id, in rows}


def videos_for_browser(session, user_id: int) -> List[Dict[str, Any]]:
    """The user's newest videos without their words that a browser has not tried, also those too long for Gemini.
    Asking is what tells Fuze that the browser is there."""
    from models import BookmarkMetadata, SavedContent
    try:
        _redis().set(_SEEN_KEY.format(user_id), "1", ex=int(_SEEN_FOR.total_seconds()))
    except Exception:
        logger.warning("browser_transcripts_not_noted", exc_info=True)
    payload = BookmarkMetadata.jsonb_payload
    rows = (session.query(SavedContent.id, payload['video_id'].as_string())
            .join(BookmarkMetadata, BookmarkMetadata.bookmark_id == SavedContent.id)
            .filter(SavedContent.user_id == user_id, SavedContent.strategy_used == YOUTUBE,
                    SavedContent.saved_at > datetime.utcnow() - _SAVED_WITHIN,
                    payload['video_read'].as_string().in_((WAITING_FOR_BROWSER, 'too_long') + OUT_OF_QUOTA + MAY_PASS),
                    payload['no_transcript'].as_string().is_(None))
            .order_by(SavedContent.saved_at.desc()).limit(_AT_ONCE).all())
    return [{'id': bookmark_id, 'video_id': video_id} for bookmark_id, video_id in rows]
