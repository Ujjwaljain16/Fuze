from flask import Blueprint, request, jsonify
from core.http_errors import error_response
from core.request_body import json_object
from flask_jwt_extended import jwt_required, get_jwt_identity
from models import IMPORTED, SavedContent
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from services.bookmark_processing_service import merged_into, scrape_url_summary, take_transcript, truncate_title
from services import page_queue, task_queue
from services.bookmark_saving import MAX_CATEGORY_LENGTH, save_page, update_notes
from services.bookmark_service import (IMPORTS_STOP_AT_BYTES, MAX_BOOKMARKS_PER_USER, BookmarkService, LibraryFull,
                                       StorageFull)
from services.browser_transcripts import videos_for_browser, waiting_for_browser
from services.cache_invalidation_service import cache_invalidator
from services.captured_content import CaptureRejected, clean_transcript
from services.multi_user_api_manager import has_gemini_allowance
from services.task_queue import INSTAGRAM_QUEUE, enqueue_bookmarks_bulk, is_rq_available, queue_for_page
from services.video_reader import video_mime
from uow.unit_of_work import UnitOfWork
from core import cache_keys
from utils.content_version import bump_lists_version
from utils.redis_utils import redis_cache
from middleware.rate_limiting import limiter
from middleware.security_middleware import validate_request_data, sanitize_string, is_web_url
from datetime import datetime
import logging
import os
import re
import tempfile
from utils.timefmt import iso_utc
from utils.urls import MAX_URL_BYTES, is_instagram_post, normalize_url, url_too_long

logger = logging.getLogger(__name__)

bookmarks_bp = Blueprint('bookmarks', __name__, url_prefix='/api/bookmarks')

MAX_IMPORT_ITEMS = 5000  # the extension imports 1000 at a time by default
MAX_PER_PAGE = 100


def url_error(url):
    """The 400 response for a URL that can't be bookmarked, or None when it is fine."""
    if not url:
        return error_response('url_required', 'URL is required', 400)
    if not is_web_url(url):
        return error_response('invalid_url', 'Enter a full web address starting with http:// or https://', 400)
    if url_too_long(url):
        return error_response('url_too_long', f'URL is longer than {MAX_URL_BYTES} bytes', 400)
    return None


# Rules for the fields of `captured` (page content sent by the extension), which has its own size
# limits. Page text and HTML are only parsed, never executed or served.
CAPTURE_FIELD_RULES = {
    'text': {'max_string_length': None},
    'html': {'max_string_length': None},
    'transcript': {'max_string_length': None},
}


def _captured_document(data, url, title):
    """Build a ContentDocument from the request's `captured` field.

    Returns (document or None, error response or None). A malformed or oversized payload is
    refused; a payload the extractor chokes on is dropped and the bookmark is fetched as before.
    """
    from services.captured_content import CaptureRejected, build_captured_document, parse_captured
    try:
        page = parse_captured(data.get('captured'))
    except CaptureRejected as e:
        return None, error_response('invalid_capture', str(e), e.status)
    if page is None:
        return None, None
    from utils.cooperative import run_cpu_bound
    try:
        return run_cpu_bound(build_captured_document, url, page, title), None
    except Exception:
        logger.exception("captured_content_extraction_failed")
        return None, None


def _save_response(data, tags=None, category='other', refetch_duplicate=False):
    """Save the page a request describes, and answer it."""
    user_id = int(get_jwt_identity())
    url = sanitize_string(data.get('url'))
    title = sanitize_string(data.get('title'))
    if (invalid := url_error(url)):
        return invalid
    captured, error = _captured_document(data, url, title)
    if error:
        return error

    try:
        page = save_page(user_id, url, title=title, notes=sanitize_string(data.get('description')), tags=tags,
                         category=category, captured=captured, refetch_duplicate=refetch_duplicate)
    except LibraryFull:
        return error_response('library_full', f'You have {MAX_BOOKMARKS_PER_USER:,} bookmarks, which is the most an account '
                              'can hold. Delete some to save more.', 409)
    except StorageFull:
        return error_response('storage_full', 'Fuze has run out of room for new bookmarks for now. The ones you '
                              'have are safe.', 507)
    except IntegrityError:
        logger.exception(f"Bookmark insert failed for user {user_id} with no existing row")
        return error_response('insert_conflict_unresolved', 'Failed to save bookmark', 500)

    duplicate = page.duplicate_type is not None
    body = {
        'message': 'Bookmark updated' if duplicate else 'Bookmark saved',
        'bookmark': {'id': page.id, 'url': page.url},
        'wasDuplicate': duplicate,
        'contentCaptured': page.content_captured,
    }
    if duplicate:
        body['duplicateType'] = page.duplicate_type
    if not duplicate or refetch_duplicate:
        body['processing'] = 'background'
    return jsonify(body), 200 if duplicate else 201


@bookmarks_bp.route('/quick-save', methods=['POST'])
@jwt_required()
@validate_request_data(required_fields=['url'], field_rules=CAPTURE_FIELD_RULES)
def quick_save_bookmark():
    """Save from the phone's share sheet or the extension. A page saved before is fetched again."""
    return _save_response(json_object(), refetch_duplicate=True)


@bookmarks_bp.route('', methods=['POST'])
@jwt_required()
@validate_request_data(required_fields=['url'], field_rules=CAPTURE_FIELD_RULES)
def save_bookmark():
    """Save from the form, which can also set tags and a category."""
    data = json_object()
    tags = data.get('tags', [])
    if isinstance(tags, list):
        tags = ','.join(tag for tag in map(sanitize_string, tags) if tag)
    elif not isinstance(tags, str):
        tags = ''
    return _save_response(data, tags=tags if 'tags' in data else None,
                          category=sanitize_string(data.get('category')) or 'other')


IMPORT_INSERT_CHUNK = 200


def _insert_import_rows(rows, skip_reasons):
    """Insert the import's new rows, skipping any row the database rejects.

    Each chunk goes in under its own savepoint, so the usual case stays a few batched
    INSERTs. When a chunk fails (a URL another request saved after the import read the
    user's bookmarks, or any other bad row) it is retried one row per savepoint, so only
    the bad rows are lost. Returns [(id, url)] for the rows that were saved.
    """

    inserted = []
    with UnitOfWork() as uow:
        session = uow.session
        for start in range(0, len(rows), IMPORT_INSERT_CHUNK):
            chunk = rows[start:start + IMPORT_INSERT_CHUNK]
            try:
                with session.begin_nested():
                    # Fresh objects per attempt: a rolled-back savepoint leaves its objects unusable.
                    bms = [SavedContent(**row) for row in chunk]
                    session.add_all(bms)
                inserted.extend((bm.id, bm.url) for bm in bms)
                continue
            except (SQLAlchemyError, ValueError) as chunk_err:  # ValueError: text the driver can't encode
                logger.info(f"[IMPORT] Chunk insert failed, retrying row by row: {chunk_err.__class__.__name__}")

            for row in chunk:
                try:
                    with session.begin_nested():
                        bm = SavedContent(**row)
                        session.add(bm)
                    inserted.append((bm.id, bm.url))
                except IntegrityError:
                    skip_reasons['duplicate'] = skip_reasons.get('duplicate', 0) + 1
                except (SQLAlchemyError, ValueError) as row_err:
                    logger.warning(f"[IMPORT] Skipping bookmark that could not be saved: {row_err.__class__.__name__}")
                    skip_reasons['insert_failed'] = skip_reasons.get('insert_failed', 0) + 1
    return inserted


@bookmarks_bp.route('/import', methods=['POST'])
@jwt_required()
@limiter.limit("30 per minute")
def bulk_import_bookmarks():
    """Bulk import bookmarks from Chrome extension (optimized with Redis and progress tracking)"""
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True)

    if not isinstance(data, list):
        return error_response('invalid_import_payload', 'Expected array of bookmarks', 400)
    logger.info(f"[IMPORT] Starting bulk import for user {user_id} - received {len(data)} bookmarks")
    if len(data) > MAX_IMPORT_ITEMS:
        return error_response('import_too_large', f'Import at most {MAX_IMPORT_ITEMS} bookmarks per request', 413)

    total_count = len(data)
    added_count = 0
    skipped_count = 0
    skip_reasons = {}  # Track skip reasons: {reason: count}

    # Store import progress in Redis for real-time updates. The extension polls this key,
    # so it must always end in a terminal state, even when the import fails.
    import_key = f"import_progress:{user_id}"
    progress = {
        'total': total_count,
        'processed': 0,
        'added': 0,
        'skipped': 0,
        'updated': 0,
        'errors': 0,
        'status': 'processing'
    }
    redis_cache.set_cache(import_key, progress, ttl=3600)  # Expire in 1 hour

    try:
        with UnitOfWork() as uow:
            existing_urls = {bm.url for bm in uow.bookmarks.get_url_index(user_id)}
        normalized_urls = {normalize_url(url) for url in existing_urls}

        new_rows = []

        for bm_data in data:
            if not isinstance(bm_data, dict):
                skipped_count += 1
                continue

            if any(not isinstance(bm_data.get(key), (str, type(None))) for key in ('url', 'title', 'category')):
                skipped_count += 1
                skip_reasons['invalid_format'] = skip_reasons.get('invalid_format', 0) + 1
                continue

            url = sanitize_string(bm_data.get('url'))
            title = truncate_title(sanitize_string(bm_data.get('title')))
            category = (sanitize_string(bm_data.get('category')) or 'other')[:MAX_CATEGORY_LENGTH]

            if not url:
                skipped_count += 1
                skip_reasons['empty_url'] = skip_reasons.get('empty_url', 0) + 1
                continue
            try:
                too_long, norm_url = url_too_long(url), normalize_url(url)
            except ValueError:
                skipped_count += 1
                skip_reasons['invalid_format'] = skip_reasons.get('invalid_format', 0) + 1
                continue
            if too_long:
                skipped_count += 1
                skip_reasons['url_too_long'] = skip_reasons.get('url_too_long', 0) + 1
                continue

            if not is_web_url(url):
                skipped_count += 1
                reason = 'invalid_scheme' if re.match(r'[a-z][a-z0-9+.-]*:', url, re.I) else 'invalid_format'
                skip_reasons[reason] = skip_reasons.get(reason, 0) + 1
                continue

            if url in existing_urls or norm_url in normalized_urls:
                skipped_count += 1
                skip_reasons['duplicate'] = skip_reasons.get('duplicate', 0) + 1
                continue

            new_rows.append({
                'user_id': user_id,
                'url': url[:2048],
                'title': title,
                'notes': '',
                'category': category,
                'quality_score': 0,
                'source': IMPORTED,
                'import_queued_at': None if queue_for_page(url) == INSTAGRAM_QUEUE else datetime.utcnow(),
            })
            existing_urls.add(url)
            normalized_urls.add(norm_url)

        if new_rows:
            with UnitOfWork() as uow:
                service = BookmarkService(uow)
                limits = {'library_full': max(0, service.room_left(user_id)),
                          'storage_full': service.storage_left(IMPORTS_STOP_AT_BYTES)}
            for reason, room in limits.items():
                if len(new_rows) > room:
                    skip_reasons[reason] = len(new_rows) - room
                    skipped_count += len(new_rows) - room
                    new_rows = new_rows[:room]

        if new_rows:
            created_ids_urls = _insert_import_rows(new_rows, skip_reasons)
            with UnitOfWork() as uow:
                page_queue.wake(uow.session)
            added_count = len(created_ids_urls)
            skipped_count += len(new_rows) - added_count

            # The page worker takes the rest from the database (services/page_queue.py).
            elsewhere = [(bm_id, bm_url) for bm_id, bm_url in created_ids_urls
                         if queue_for_page(bm_url) == INSTAGRAM_QUEUE]
            # One Redis transaction for all of them; one at a time only if that fails.
            if elsewhere and not (is_rq_available() and enqueue_bookmarks_bulk(
                    (bm_id, bm_url, user_id) for bm_id, bm_url in elsewhere)):
                for bm_id, bm_url in elsewhere:
                    try:
                        task_queue.process_bookmark_content_async(bm_id, bm_url, user_id)
                    except Exception as enqueue_err:
                        logger.warning(f"Could not enqueue bulk processing for bookmark {bm_id}: {enqueue_err}")

            cache_invalidator.invalidate_user_cache(user_id)

        progress.update({
            'processed': total_count,
            'added': added_count,
            'skipped': skipped_count,
            'skip_reasons': skip_reasons,
            'status': 'completed'
        })
    finally:
        if progress['status'] != 'completed':
            progress['status'] = 'failed'
        redis_cache.set_cache(import_key, progress, ttl=3600)

    logger.info(f"[IMPORT] Completed bulk import for user {user_id}: added={added_count}, skipped={skipped_count}")
    return jsonify({
        'message': f'Bulk import queued. {added_count} bookmarks enqueued for background processing.',
        'total': total_count,
        'added': added_count,
        'skipped': skipped_count,
        'updated': 0,
        'errors': 0,
        'skip_reasons': skip_reasons,
        'status': 'completed'
    }), 200

@bookmarks_bp.route('', methods=['GET'])
@jwt_required()
def list_bookmarks():
    user_id = int(get_jwt_identity())
    page = request.args.get('page', default=1, type=int)
    per_page = max(1, min(request.args.get('per_page', default=10, type=int) or 10, MAX_PER_PAGE))
    search = request.args.get('search', '').strip()
    category = request.args.get('category', '').strip()
    
    # PRODUCTION OPTIMIZATION: Check cache first
    cache_key = cache_keys.bookmarks_page(user_id, page, per_page, search, category)
    cached_result = redis_cache.get_cache(cache_key)
    if cached_result:
        return jsonify(cached_result), 200
    
    # Build query - SECURITY: Always filter by user_id
    # PRODUCTION OPTIMIZATION: Use eager loading to prevent N+1 queries
    
    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        pagination = service.list_bookmarks(
            user_id=user_id,
            search=search,
            category=category,
            page=page,
            per_page=per_page
        )
        
        waiting = waiting_for_browser(uow.session, pagination.items)
        bookmarks = [{
            'id': b.id,
            'url': b.url,
            'title': b.title,
            'description': b.notes,  # Map 'notes' to 'description' for API consistency
            'saved_at': iso_utc(b.saved_at),
            'category': b.category,
            'has_content': bool(b.has_extracted_text),
            # Why there is no text when there is none (e.g. DISALLOWED: the site forbids automated reading)
            'scrape_status': b.scrape_status,
            # Read, but too little in it to recommend: a line from the owner fixes that
            'needs_note': b.analysis_status == 'SKIPPED',
            # A video whose transcript the user's own Chrome will fetch
            'waiting_for_browser': b.id in waiting
        } for b in pagination.items]
        
        total = pagination.total
        page_num = pagination.page
        per_page_num = pagination.per_page
        pages = pagination.pages
    
    result = {
        'bookmarks': bookmarks,
        'total': total,
        'page': page_num,
        'per_page': per_page_num,
        'pages': pages
    }
    
    # PRODUCTION OPTIMIZATION: Cache result (shorter TTL for search results)
    cache_ttl = 60 if search else 300  # 1 min for search, 5 min for regular
    redis_cache.cache_query_result(cache_key, result, ttl=cache_ttl)
    
    return jsonify(result), 200

@bookmarks_bp.route('/<int:bookmark_id>/notes', methods=['PUT'])
@jwt_required()
@validate_request_data(required_fields=['notes'])
def set_bookmark_notes(bookmark_id):
    """Replace a bookmark's note. Search and recommendations then use the new one."""
    notes = json_object()['notes']
    if not isinstance(notes, str):
        return error_response('invalid_notes', 'notes must be a string', 400)
    notes = sanitize_string(notes)
    if not update_notes(int(get_jwt_identity()), bookmark_id, notes):
        return error_response('bookmark_not_found', 'Bookmark not found or unauthorized', 404)
    return jsonify({'message': 'Note saved', 'bookmark': {'id': bookmark_id, 'description': notes}}), 200


@bookmarks_bp.route('/<int:bookmark_id>/video', methods=['PUT'])
@limiter.limit("20 per hour")
@jwt_required()
def add_bookmark_video(bookmark_id):
    """Take the video of an Instagram bookmark, as the request body, for when Fuze could not get it itself."""
    user_id = int(get_jwt_identity())
    bookmark_id = merged_into(bookmark_id)
    with UnitOfWork() as uow:
        bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
        if not bookmark or bookmark.user_id != user_id:
            return error_response('bookmark_not_found', 'Bookmark not found or unauthorized', 404)
        if not is_instagram_post(bookmark.url):
            return error_response('not_an_instagram_post', 'A video can only be added to an Instagram bookmark', 400)
    if not has_gemini_allowance(user_id):
        return error_response('ai_quota_used_up', "Your Gemini quota is used up for now, so Fuze can't read the "
                              'video. Try again later.', 429)
    start = request.stream.read(12)
    if video_mime(start) is None:
        return error_response('not_a_video', 'Send an MP4, MOV or WebM video', 415)
    handle, path = tempfile.mkstemp(prefix='fuze_video_')
    queued = False
    try:
        with os.fdopen(handle, 'wb') as file:
            file.write(start)
            while chunk := request.stream.read(256 * 1024):
                file.write(chunk)
        queued = task_queue.enqueue_uploaded_video(bookmark_id, user_id, path) is not None
    finally:
        if not queued:
            os.remove(path)
    if not queued:
        return error_response('queue_unavailable', "The video can't be read right now. Try again later.", 503)
    return jsonify({'message': 'Reading the video'}), 202


@bookmarks_bp.route('/videos-for-browser', methods=['GET'])
@jwt_required()
def list_videos_for_browser():
    """YouTube videos whose transcript the user's Chrome extension can fetch. Asking tells Fuze that it does so."""
    with UnitOfWork() as uow:
        return jsonify({'videos': videos_for_browser(uow.session, int(get_jwt_identity()))}), 200


@bookmarks_bp.route('/<int:bookmark_id>/transcript', methods=['PUT'])
@limiter.limit("60 per hour")
@jwt_required()
@validate_request_data(required_fields=['transcript'], field_rules=CAPTURE_FIELD_RULES)
def set_video_transcript(bookmark_id):
    """Take the transcript of a waiting YouTube video from the user's browser; '' says that it has none."""
    try:
        transcript = clean_transcript(json_object()['transcript'])
    except CaptureRejected as e:
        return error_response('invalid_transcript', str(e), e.status)
    if not take_transcript(merged_into(bookmark_id), int(get_jwt_identity()), transcript):
        return error_response('bookmark_not_found', 'No such YouTube bookmark', 404)
    return jsonify({'message': 'Transcript received'}), 200


@bookmarks_bp.route('/<int:bookmark_id>', methods=['DELETE'])
@jwt_required()
def delete_bookmark(bookmark_id):
    user_id = int(get_jwt_identity())
    
    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        bm = service.get_bookmark(bookmark_id)
        if not bm or bm.user_id != user_id:
            return error_response('bookmark_not_found', 'Bookmark not found or unauthorized', 404)
            
        # Store user_id and bookmark_id before deletion for cache invalidation
        user_id_for_cache = bm.user_id
        bookmark_id_for_cache = bm.id
        
        service.delete_bookmark(bm)
        
    # Invalidate caches using comprehensive cache invalidation service (outside UoW)
    cache_invalidator.after_content_delete(bookmark_id_for_cache, user_id_for_cache)
    bump_lists_version(user_id)  # now, for the list this page is about to load
    
    return jsonify({'message': 'Bookmark deleted'}), 200

@bookmarks_bp.route('/url/<path:url>', methods=['DELETE'])
@jwt_required()
def delete_bookmark_by_url(url):
    """Delete bookmark by URL (kept for extension builds older than the /lookup + delete-by-id flow).

    Werkzeug has already percent-decoded the path once; decoding again would turn a saved
    '%2F' or '%20' into a different URL. Proxies may also collapse the scheme's '//' to '/'.
    """
    user_id = int(get_jwt_identity())
    decoded_url = re.sub(r'^(https?):/(?!/)', r'\1://', url)

    
    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        bm = service.get_bookmark_by_url(user_id, decoded_url)
        if not bm:
            return error_response('bookmark_not_found', 'Bookmark not found', 404)
            
        # Store user_id and bookmark_id before deletion for cache invalidation
        user_id_for_cache = bm.user_id
        bookmark_id_for_cache = bm.id
        
        service.delete_bookmark(bm)
        
    # Invalidate caches using comprehensive cache invalidation service (outside UoW)
    cache_invalidator.after_content_delete(bookmark_id_for_cache, user_id_for_cache)
    
    bump_lists_version(user_id)  # now, for the list this page is about to load
    
    return jsonify({'message': 'Bookmark deleted'}), 200

@bookmarks_bp.route('/lookup', methods=['GET'])
@jwt_required()
def lookup_bookmark_by_url():
    """Find the caller's bookmark saved under exactly this URL (no normalization).

    The extension resolves a removed Chrome bookmark to its Fuze id here, then deletes by id.
    The URL travels as a query parameter: inside the path, proxies may collapse the '//' of
    the scheme and percent-escapes get decoded once more than intended.
    """
    user_id = int(get_jwt_identity())
    url = request.args.get('url', '')
    if not url:
        return error_response('url_required', 'url is required', 400)
    if url_too_long(url):
        return error_response('url_too_long', f'URL is longer than {MAX_URL_BYTES} bytes', 400)


    with UnitOfWork() as uow:
        bm = BookmarkService(uow).get_bookmark_by_url(user_id, url)
        if not bm:
            return error_response('bookmark_not_found', 'Bookmark not found', 404)
        result = {'id': bm.id, 'url': bm.url, 'title': bm.title}
    return jsonify({'bookmark': result}), 200


@bookmarks_bp.route('/check-duplicate', methods=['POST'])
@jwt_required()
def check_duplicate():
    """Check if a URL is already bookmarked by the user"""
    user_id = int(get_jwt_identity())
    data = json_object()
    url = data.get('url')
    
    if (invalid := url_error(url)):
        return invalid
    

    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        existing_bookmark, duplicate_type = service.find_saved_page(user_id, url)
        if existing_bookmark:
            bookmark_data = {
                'id': existing_bookmark.id,
                'title': existing_bookmark.title,
                'url': existing_bookmark.url,
                'notes': existing_bookmark.notes,
                'saved_at': iso_utc(existing_bookmark.saved_at)
            }
        else:
            bookmark_data = None
    
    if existing_bookmark:
        return jsonify({
            'isDuplicate': True,
            'duplicateType': duplicate_type,
            'existingBookmark': bookmark_data
        }), 200
    else:
        return jsonify({
            'isDuplicate': False,
            'duplicateType': None,
            'existingBookmark': None
        }), 200

@bookmarks_bp.route('/import/progress', methods=['GET'])
@jwt_required()
def get_import_progress():
    """Get current import progress for the user (legacy endpoint - use SSE instead)"""
    user_id = int(get_jwt_identity())
    import_key = f"import_progress:{user_id}"

    progress = redis_cache.get(import_key)
    if not progress:
        return jsonify({
            'status': 'no_import',
            'message': 'No import in progress'
        }), 200

    return jsonify(progress), 200

@bookmarks_bp.route('/dashboard/stats', methods=['GET'])
@jwt_required()
def get_dashboard_stats():
    """The three numbers beside the save form."""
    user_id = int(get_jwt_identity())
    cache_key = cache_keys.dashboard_stats(user_id)
    stats = redis_cache.get_cache(cache_key)
    if not stats:
        with UnitOfWork() as uow:
            stats = BookmarkService(uow).get_bookmark_stats(user_id)
        redis_cache.set_cache(cache_key, stats, ttl=120)
    return jsonify(stats)


@bookmarks_bp.route('/extract-url', methods=['POST'])
@jwt_required()
@limiter.limit("20 per minute")
def extract_url_content():
    """Extract content from a URL for preview purposes"""
    data = json_object()
    url = data.get('url')
    
    if (invalid := url_error(url)):
        return invalid

    if is_instagram_post(url) or queue_for_page(url) == INSTAGRAM_QUEUE:
        # Only the job that reads a saved post asks Instagram: a preview would spend one more of the few requests it
        # allows. And a site that this host can't reach would keep the user waiting for nothing.
        return jsonify({'title': '', 'description': '', 'url': url, 'success': False,
                        'message': 'Fuze reads and names this page after you save it'}), 200

    try:
        scraped = scrape_url_summary(url)
        extracted_text = scraped.get('content', '')
        scraped_title = scraped.get('title', '')
        headings = scraped.get('headings', [])
        meta_description = scraped.get('meta_description', '')
        quality_score = scraped.get('quality_score', 0)
        page_title = scraped_title or 'Untitled'

        return jsonify({
            'title': page_title,
            'description': extracted_text[:1000],  # Limit preview content
            'url': url,
            'success': True,
            'quality_score': quality_score,
            'scraped': {
                'title': scraped_title,
                'headings': headings,
                'meta_description': meta_description,
                'content_length': len(extracted_text)
            }
        }), 200
        
    except Exception as e:
        logger.error(f"Error in extract_url_content: {e}")
        import traceback
        logger.debug(traceback.format_exc())
        return jsonify({
            'title': 'Untitled',
            'description': '',
            'url': url,
            'success': False,
            'message': 'Could not extract content from this URL'
        }), 200  # Return 200 instead of 500 to avoid breaking the frontend 

@bookmarks_bp.route('/all', methods=['DELETE'])
@jwt_required()
def delete_all_bookmarks():
    user_id = int(get_jwt_identity())
    
    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        num_deleted = service.delete_all_for_user(user_id)

    # Synchronously: the import path dedupes against the cached bookmark list, so a re-import
    # right after "delete all" skipped every URL until the cache expired an hour later.
    cache_invalidator.invalidate_user_cache(user_id)
    return jsonify({'message': f'Deleted {num_deleted} bookmarks'}), 200 