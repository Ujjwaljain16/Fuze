"""Saving one page: a new bookmark, or an update of the one the user already has."""
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.exc import IntegrityError

from core.logging_config import get_logger
from models import SavedContent
from services import task_queue
from services.bookmark_processing_service import add_transcript, needs_title, truncate_title
from services.bookmark_service import BookmarkService
from services.cache_invalidation_service import cache_invalidator
from services.captured_content import CAPTURE_STRATEGY, capture_replaces, store_captured_document
from services.pipeline_orchestrator import PipelineOrchestrator
from services.video_reader import YOUTUBE, video_part
from uow.unit_of_work import UnitOfWork
from utils.content_version import bump_lists_version
from utils.urls import is_instagram_post, youtube_id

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
    tags: replace a saved page's tags; blank leaves them alone, as the extension and the form always send the field.
    refetch_duplicate: fetch a page again that was already saved.
    """
    url = url.strip()
    index_now = already_read = False
    transcript = captured.provider_raw_payload.pop('transcript', None) if captured is not None else None
    # Its page is mostly comments and menus: what the extension captured is kept only if the post or video can't be read.
    is_post = is_instagram_post(url) or youtube_id(url) is not None
    try:
        with UnitOfWork() as uow:
            service = BookmarkService(uow)
            bookmark, duplicate_type = service.find_saved_page(user_id, url)
            if bookmark:
                if title and not needs_title(title):
                    bookmark.title = truncate_title(title)
                if notes:
                    index_now = service.set_notes(bookmark, notes)
                if tags:
                    bookmark.tags = tags
                bookmark.source = None  # someone wants this one, so its video may be read
                # A post does not change, but it may be gone by now, and that would mark the bookmark unreadable.
                already_read = bool(is_post and bookmark.extracted_text and bookmark.strategy_used != CAPTURE_STRATEGY)
                if already_read and bookmark.strategy_used == YOUTUBE:
                    # Saving it again is how the video of an imported link gets read.
                    already_read = bool(video_part(bookmark.extracted_text))
                if transcript and bookmark.extracted_text and bookmark.strategy_used == YOUTUBE:
                    index_now = add_transcript(uow, bookmark, transcript) or index_now
                    already_read = True
                store = captured is not None and not already_read and (bool(transcript) or capture_replaces(bookmark, captured))
            else:
                bookmark = service.create_bookmark(
                    user_id=user_id, url=url, title=truncate_title(title), notes=notes, tags=tags,
                    category=category[:MAX_CATEGORY_LENGTH], content_captured=captured is not None and not is_post)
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

    fetching = is_post
    if page.duplicate_type:
        cache_invalidator.after_content_update(page.id, user_id)
        # With a capture in hand there is nothing to fetch: it was stored, or what is stored is better.
        fetching = refetch_duplicate and (captured is None or is_post) and not already_read
        if fetching:
            task_queue.process_bookmark_content_async(page.id, page.url, user_id)
    else:
        cache_invalidator.after_content_save(page.id, user_id)
        bump_lists_version(user_id)
    if index_now or (page.content_captured and not fetching):
        request_indexing(page.id, user_id)
    return page


def update_notes(user_id: int, bookmark_id: int, notes: str) -> bool:
    """Replace a bookmark's note and index it again. False when the user has no such bookmark."""
    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        bookmark = service.get_bookmark(bookmark_id)
        if not bookmark or bookmark.user_id != user_id:
            return False
        index_now = service.set_notes(bookmark, notes)
    cache_invalidator.after_content_update(bookmark_id, user_id)
    bump_lists_version(user_id)
    if index_now:
        request_indexing(bookmark_id, user_id)
    return True


def request_indexing(bookmark_id: int, user_id: int) -> None:
    """After storing captured content or a note: embed it now, or leave it to the reconciler."""
    try:
        PipelineOrchestrator().request_embedding(bookmark_id, user_id)
    except Exception as e:
        logger.warning("embedding_not_requested", extra={"bookmark_id": bookmark_id, "error": str(e)})
