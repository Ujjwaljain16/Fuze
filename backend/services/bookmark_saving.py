"""Saving one page: a new bookmark, or an update of the one the user already has."""
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.exc import IntegrityError

from core import cache_keys
from core.logging_config import get_logger
from models import SavedContent
from services import task_queue
from services.bookmark_processing_service import truncate_title
from services.bookmark_service import BookmarkService
from services.cache_invalidation_service import cache_invalidator
from services.captured_content import capture_replaces, store_captured_document
from services.pipeline_orchestrator import PipelineOrchestrator
from uow.unit_of_work import UnitOfWork
from utils.redis_utils import redis_cache

logger = get_logger(__name__)

MAX_CATEGORY_LENGTH = SavedContent.__table__.c.category.type.length


@dataclass
class SavedPage:
    id: int
    url: str
    duplicate_type: Optional[str] = None  # 'exact' or 'normalized' when the page was saved before
    content_captured: bool = False


def save_page(user_id: int, url: str, title: str = '', notes: str = '', tags: Optional[str] = None,
              category: str = 'other', captured=None, refetch_duplicate: bool = False) -> SavedPage:
    """
    captured: the page content the extension sent, stored instead of fetching the page.
    tags: None leaves a saved page's tags alone; '' removes them.
    refetch_duplicate: fetch a page again that was already saved.
    """
    url = url.strip()
    try:
        with UnitOfWork() as uow:
            service = BookmarkService(uow)
            bookmark, duplicate_type = service.find_saved_page(user_id, url)
            if bookmark:
                if title:
                    bookmark.title = truncate_title(title)
                if notes:
                    bookmark.notes = notes
                if tags is not None:
                    bookmark.tags = tags
                store = captured is not None and capture_replaces(bookmark, captured)
            else:
                bookmark = service.create_bookmark(
                    user_id=user_id, url=url, title=truncate_title(title), notes=notes, tags=tags,
                    category=category[:MAX_CATEGORY_LENGTH], content_captured=captured is not None)
                store = captured is not None
            if store:
                store_captured_document(uow, bookmark, captured)
            uow.flush()
            page = SavedPage(bookmark.id, bookmark.url, duplicate_type, store)
    except IntegrityError:
        # Another request saved this address between the lookup and the insert.
        with UnitOfWork() as uow:
            bookmark = BookmarkService(uow).get_bookmark_by_url(user_id, url)
            if bookmark is None:
                raise
            return SavedPage(bookmark.id, bookmark.url, 'exact')

    if page.duplicate_type:
        cache_invalidator.after_content_update(page.id, user_id)
        # With a capture in hand there is nothing to fetch: it was stored, or what is stored is better.
        if refetch_duplicate and captured is None:
            task_queue.process_bookmark_content_async(page.id, page.url, user_id)
    else:
        cache_invalidator.after_content_save(page.id, user_id)
        redis_cache.invalidate_query_cache(cache_keys.bookmarks_pattern(user_id))
    if page.content_captured:
        _request_embedding(page.id, user_id)
    return page


def _request_embedding(bookmark_id: int, user_id: int) -> None:
    """After storing captured content: embed it now, or leave it to the reconciler."""
    try:
        PipelineOrchestrator().request_embedding(bookmark_id, user_id)
    except Exception as e:
        logger.warning("captured_embedding_not_requested", extra={"bookmark_id": bookmark_id, "error": str(e)})
