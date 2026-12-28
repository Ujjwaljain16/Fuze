from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List, Tuple
from urllib.parse import urlparse

from sqlalchemy import func, text

from core.logging_config import get_logger
from models import SavedContent
from scrapers.source_adapters import known_instagram_post
from services.content_profile import remove_profile
from services.page_queue import DESCRIBE
from uow.unit_of_work import UnitOfWork
from core.events import BookmarkCreated, BookmarkDeleted
from utils.urls import media_key, normalize_url

logger = get_logger(__name__)

# The free database plan holds 500 MB. Past that Supabase stops the whole project, sign-in included.
BYTES_PER_BOOKMARK = 32 * 1024                # measured on real ones
IMPORTS_STOP_AT_BYTES = 400 * 1024 ** 2       # leaves room for single saves
SAVES_STOP_AT_BYTES = 470 * 1024 ** 2
MAX_BOOKMARKS_PER_USER = 2000                 # about 65 MB


class LibraryFull(Exception):
    """The user already has MAX_BOOKMARKS_PER_USER bookmarks."""


class StorageFull(Exception):
    """The database has no room for more bookmarks from anybody."""


class BookmarkService:
    """
    Orchestrates the persistence of Bookmark/SavedContent aggregates.
    Enforces domain invariants, input validation, duplicate protection,
    and event emissions.
    """

    def __init__(self, uow: UnitOfWork):
        self.uow = uow

    # --- Reads ---

    def get_bookmark(self, content_id: int) -> Optional[SavedContent]:
        """Fetch bookmark by ID"""
        return self.uow.bookmarks.get_by_id(content_id)

    def get_bookmark_by_url(self, user_id: int, url: str) -> Optional[SavedContent]:
        """Find exact URL match for user"""
        if not user_id or not url:
            return None
        return self.uow.bookmarks.get_by_url(user_id, url.strip())

    def find_saved_page(self, user_id: int, url: str) -> Tuple[Optional[SavedContent], Optional[str]]:
        """The bookmark of this page and how it matched ('exact' or 'normalized'), or (None, None)."""
        exact = self.get_bookmark_by_url(user_id, url)
        if exact:
            return exact, 'exact'

        url = known_instagram_post(url) or url
        # Stored URLs are kept as the user saved them, so gather the bookmarks on the same
        # host+path and compare canonical forms (this also catches a saved URL that carried tracking params).
        normalized_url = normalize_url(url)
        if (media := media_key(url)):
            candidates = self.uow.bookmarks.get_mentioning(user_id, media[1])
        else:
            parsed = urlparse(normalized_url)
            candidates = self.uow.bookmarks.get_variants_of_page(user_id, f"{parsed.scheme}://{parsed.netloc}{parsed.path}")
        for bookmark in candidates:
            if normalize_url(bookmark.url) == normalized_url:
                return bookmark, 'normalized'
        return None, None

    def room_left(self, user_id: int) -> int:
        """How many more bookmarks the user can save."""
        return MAX_BOOKMARKS_PER_USER - self.uow.bookmarks.count_for_user(user_id)

    def storage_left(self, stop_at: int) -> int:
        """How many more bookmarks fit before the database reaches `stop_at` bytes. Saved pages that nobody
        has read yet count at their full size."""
        session = self.uow.session
        if session.get_bind().dialect.name != 'postgresql':
            return MAX_BOOKMARKS_PER_USER
        size = session.execute(text('SELECT pg_database_size(current_database())')).scalar()
        waiting = session.query(func.count()).filter(
            SavedContent.import_queued_at.isnot(None), SavedContent.queued_for.is_distinct_from(DESCRIBE)).scalar()
        left = max(0, (stop_at - size) // BYTES_PER_BOOKMARK - waiting)
        if not left:
            logger.error("database_storage_full", extra={"bytes": size, "waiting": waiting, "stop_at": stop_at})
        return left

    def search_bookmarks(self, user_id: int, query: str, limit: int = 10) -> List[SavedContent]:
        """Search bookmarks"""
        if not user_id or not query:
            return []
        return self.uow.bookmarks.search_bookmarks(user_id, query, limit)

    def list_bookmarks(self, user_id: int, search: Optional[str] = None, category: Optional[str] = None, page: int = 1, per_page: int = 10):
        """List bookmarks with pagination and filtering"""
        return self.uow.bookmarks.list_bookmarks(user_id, search, category, page, per_page)

    def get_user_bookmarks(self, user_id: int, limit: int = 10, offset: int = 0) -> List[SavedContent]:
        """Fetch user bookmarks with limit and offset."""
        return self.uow.bookmarks.get_user_bookmarks(user_id=user_id, limit=limit)

    def get_bookmark_stats(self, user_id: int) -> Dict[str, Any]:
        """How many bookmarks the user has, saved in the last 7 days, and what share is fully processed."""
        today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        total, weekly, processed = self.uow.bookmarks.get_totals(user_id, today - timedelta(days=7))
        return {
            'total_bookmarks': {'value': total},
            'weekly_saves': {'value': weekly},
            'success_rate': {'value': round(processed / total * 100) if total else 0},
        }

    # --- Writes ---

    def create_bookmark(
        self,
        user_id: int,
        url: str,
        title: Optional[str] = None,
        notes: Optional[str] = None,
        tags: Optional[str] = None,
        category: Optional[str] = None,
        extracted_text: Optional[str] = None,
        content_captured: bool = False
    ) -> SavedContent:
        """
        Create a new bookmark with input validation and duplicate URL protection.
        content_captured: the caller stores the page content itself, so no fetch is queued.
        """
        if not user_id or user_id <= 0:
            raise ValueError("Valid user_id is required")

        if not url or not isinstance(url, str) or not url.strip():
            raise ValueError("Valid URL is required")

        clean_url = url.strip()

        # Duplicate protection at service boundary
        existing = self.uow.bookmarks.get_by_url(user_id, clean_url)
        if existing:
            return existing

        if self.room_left(user_id) <= 0:
            raise LibraryFull
        if self.storage_left(SAVES_STOP_AT_BYTES) <= 0:
            raise StorageFull

        bookmark = SavedContent(
            user_id=user_id,
            url=clean_url,
            title=(title or '').strip(),
            notes=(notes or '').strip(),
            tags=(tags or '').strip(),
            category=(category or 'other').strip(),
            extracted_text=extracted_text,
            quality_score=0
        )
        self.uow.bookmarks.add(bookmark)
        self.uow.flush()

        self.uow.emit(BookmarkCreated(
            bookmark_id=bookmark.id,
            user_id=user_id,
            url=clean_url,
            content_captured=content_captured
        ))

        return bookmark

    def set_notes(self, bookmark: SavedContent, notes: str) -> bool:
        """Change the owner's note. True when it must be indexed now: the note is part of what search and
        recommendations read. A page still waiting to be fetched is indexed, with its note, after that."""
        if (bookmark.notes or '') == notes:
            return False
        bookmark.notes = notes
        bookmark.embedding_status = 'PENDING'
        bookmark.analysis_status = 'PENDING'
        if not notes.strip() and not bookmark.extracted_text:
            # Nothing is left to describe, so no analysis would replace the one made from the old note.
            bookmark.analysis_status = 'SKIPPED'
            remove_profile(self.uow.session, bookmark.id)
        return bookmark.scrape_status != 'PENDING'

    def delete_bookmark(self, bookmark: SavedContent):
        """Delete a single bookmark and emit BookmarkDeleted event."""
        if not bookmark:
            return
        bookmark_id = bookmark.id
        user_id = bookmark.user_id

        self.uow.bookmarks.delete(bookmark)
        self.uow.flush()

        self.uow.emit(BookmarkDeleted(
            bookmark_id=bookmark_id,
            user_id=user_id
        ))

    def delete_all_for_user(self, user_id: int) -> int:
        """Delete all bookmarks for a user."""
        if not user_id:
            return 0
        return self.uow.bookmarks.delete_all_for_user(user_id)
