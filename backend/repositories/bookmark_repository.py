from typing import List, Optional, Tuple
from sqlalchemy import case, func, literal_column
from sqlalchemy.orm import defer, undefer
from sqlalchemy.sql.elements import ColumnElement
from models import SavedContent, db
from utils.query_sanitizer import sanitize_like_query


# Scraped text (up to hundreds of KB) and the 384-d embedding: never needed to show or match bookmarks.
_HEAVY_COLUMNS = (defer(SavedContent.extracted_text), defer(SavedContent.embedding))


def fully_processed():
    """SQL condition: nothing is left to do for the bookmark. SKIPPED is a post that was read but says too
    little to describe, GAVE_UP one that Gemini could not describe in several tries; a page with no text is
    unreadable instead, whatever became of its analysis."""
    return (SavedContent.analysis_status == 'SUCCESS') | (
        SavedContent.analysis_status.in_(('SKIPPED', 'GAVE_UP')) & (func.coalesce(SavedContent.extracted_text, '') != ''))


class BookmarkRepository:
    """Core repository for Bookmark/SavedContent aggregate."""

    def __init__(self, session):
        self._session = session

    # --- CRUD ---

    def get_by_id(self, content_id: int) -> Optional[SavedContent]:
        """Fetch bookmark by ID using modern SQLAlchemy 2.0 session.get()"""
        return self._session.get(SavedContent, content_id)

    def add(self, content: SavedContent):
        """Persist a new bookmark"""
        self._session.add(content)

    def delete(self, content: SavedContent):
        """Delete a bookmark"""
        self._session.delete(content)

    def delete_all_for_user(self, user_id: int) -> int:
        """Delete all bookmarks for a specific user. Returns number of deleted rows."""
        return self._session.query(SavedContent).filter_by(user_id=user_id).delete()

    # --- Lookup ---

    def get_by_url(self, user_id: int, url: str) -> Optional[SavedContent]:
        """Find exact URL match for user"""
        if not url:
            return None
        return self._session.query(SavedContent).filter_by(user_id=user_id, url=url).first()

    def get_variants_of_page(self, user_id: int, page: str) -> List[SavedContent]:
        """Bookmarks of `page` (scheme, host and path) however they were saved: with a trailing slash, a query or a fragment."""
        page = page.rstrip('/')
        if not page:
            return []
        pattern = sanitize_like_query(page, max_length=2048)
        return self._session.query(SavedContent).options(*_HEAVY_COLUMNS).filter(
            SavedContent.user_id == user_id,
            db.or_(
                SavedContent.url.in_([page, page + '/']),
                *[SavedContent.url.like(f"{pattern}{rest}%", escape='\\') for rest in ('?', '#', '/?', '/#')]
            )
        ).all()

    def count_for_user(self, user_id: int) -> int:
        return self._session.query(func.count(SavedContent.id)).filter(SavedContent.user_id == user_id).scalar()

    def get_mentioning(self, user_id: int, text: str) -> List[SavedContent]:
        """Bookmarks whose address contains `text`, such as a video's id."""
        pattern = sanitize_like_query(text)
        return self._session.query(SavedContent).options(*_HEAVY_COLUMNS).filter(
            SavedContent.user_id == user_id, SavedContent.url.like(f'%{pattern}%', escape='\\')).all()

    def search_bookmarks(self, user_id: int, safe_query: str, limit: int = 10) -> List[SavedContent]:
        """Simple text search across title, notes, and tags"""
        clean_query = sanitize_like_query(safe_query) if safe_query else ''
        if not clean_query:
            return []
        return self._session.query(SavedContent).filter_by(user_id=user_id).filter(
            db.or_(
                SavedContent.title.ilike(f'%{clean_query}%', escape='\\'),
                SavedContent.notes.ilike(f'%{clean_query}%', escape='\\'),
                SavedContent.tags.ilike(f'%{clean_query}%', escape='\\')
            )
        ).order_by(SavedContent.saved_at.desc()).limit(limit).all()

    def list_bookmarks(self, user_id: int, search: Optional[str] = None, category: Optional[str] = None, page: int = 1, per_page: int = 10):
        """List bookmarks with pagination and filtering without unnecessary joins.

        Rows come without extracted_text/embedding; use has_extracted_text instead of the text.
        """
        query = self._session.query(SavedContent).options(
            *_HEAVY_COLUMNS, undefer(SavedContent.has_extracted_text)
        ).filter_by(user_id=user_id)

        order_by = [SavedContent.saved_at.desc(), SavedContent.id.desc()]
        if search:
            safe_search = sanitize_like_query(search)
            if safe_search:
                pattern = f'%{safe_search}%'
                title_hit = SavedContent.title.ilike(pattern, escape='\\')
                substring_hits = [
                    title_hit,
                    SavedContent.notes.ilike(pattern, escape='\\'),
                    SavedContent.url.ilike(pattern, escape='\\'),
                ]
                if self._session.get_bind().dialect.name == 'postgresql':
                    # Words anywhere in the page match the stored search_vector (migration 0014), the same
                    # matching as /api/search/text; substrings still match the short fields, so "kube" finds
                    # "Kubernetes" and "github.com" finds a link. Notes and links have no substring index, so
                    # this OR is checked row by row over the user's bookmarks rather than through the GIN index.
                    vector: ColumnElement = literal_column('saved_content.search_vector')
                    words = func.websearch_to_tsquery('english', search.strip()[:200])
                    query = query.filter(db.or_(vector.op('@@')(words), *substring_hits))
                    # 1|32 maps the rank into [0, 1), so a title containing the query always comes first.
                    rank = func.ts_rank_cd(vector, words, 33) + case((title_hit, 1), else_=0)
                    order_by = [rank.desc(), *order_by]
                else:
                    # No tsvector on SQLite (tests, local dev): substring match on the page text too.
                    query = query.filter(db.or_(*substring_hits, SavedContent.extracted_text.ilike(pattern, escape='\\')))
                    order_by = [title_hit.desc(), *order_by]

        if category and category != 'all':
            if category.lower() in ('none', 'other', ''):
                query = query.filter(
                    db.or_(
                        SavedContent.category == category,
                        SavedContent.category.is_(None),
                        SavedContent.category == ''
                    )
                )
            else:
                query = query.filter(SavedContent.category == category)

        return query.order_by(*order_by).paginate(page=page, per_page=per_page, error_out=False)

    def get_url_index(self, user_id: int):
        """(id, url, title) rows for all of a user's bookmarks: enough for duplicate checks on import."""
        return self._session.query(SavedContent.id, SavedContent.url, SavedContent.title).filter_by(
            user_id=user_id
        ).all()

    def get_user_bookmarks(self, user_id: int, limit: int = 10) -> List[SavedContent]:
        """Fetch user bookmarks ordered by saved_at desc with limit."""
        return self._session.query(SavedContent).filter_by(user_id=user_id).order_by(SavedContent.saved_at.desc()).limit(limit).all()

    # --- Bookmark Stats ---

    def get_totals(self, user_id: int, since) -> Tuple[int, int, int]:
        """All of the user's bookmarks, those saved since `since`, and those fully processed (the dashboard's Done stage)."""
        total, recent, processed = self._session.query(
            func.count(SavedContent.id),
            func.sum(case((SavedContent.saved_at >= since, 1), else_=0)),
            func.sum(case((fully_processed(), 1), else_=0)),
        ).filter(SavedContent.user_id == user_id).one()
        return total, int(recent or 0), int(processed or 0)
