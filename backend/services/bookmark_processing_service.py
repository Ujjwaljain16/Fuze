"""
Bookmark Processing Service
Handles asynchronous worker task execution for bookmark content acquisition, embedding, and analysis
using the decoupled 5-stage ContentAcquisitionEngine and PipelineOrchestrator.
"""

import html
import os
import re
import time
from datetime import datetime

import numpy as np
from typing import Any, Callable, Dict, Optional, Tuple
from uow.unit_of_work import UnitOfWork
from services.bookmark_service import BookmarkService
from scrapers.acquisition_engine import ContentAcquisitionEngine
from scrapers.instagram import STRATEGY as INSTAGRAM, VIDEO_SAID, note_says_enough
from scrapers.models import ContentDocument, compute_content_hash
from core.events import ScrapingCompleted, ScrapingSkipped
from models import IMPORTED
from services.page_queue import add_description, importing
from services.pipeline_orchestrator import PipelineOrchestrator
from services.content_profile import reuse_profile, use_video_profile
from services.captured_content import fetch_beats_capture, fetch_is_worse, has_captured_content
from services.browser_transcripts import browser_is_around
from services.video_reader import (MAY_PASS, OUT_OF_QUOTA, READ, VIDEO_SOURCES, WAITING_FOR_BROWSER, YOUTUBE, VideoContent,
                                   read_instagram_video, read_video, read_youtube_video, reading_record, video_part,
                                   with_video, youtube_notes_of_another_bookmark)
from utils.content_version import bump_lists_version
from utils.redis_utils import redis_cache
from utils.embedding_utils import active_embedding_model_name, get_embedding
from utils.urls import is_instagram_share
from core.logging_config import get_logger

logger = get_logger(__name__)

EXPECTED_EMBEDDING_DIM = 384
DEFAULT_QUALITY_SCORE = 10


class TransientFetchError(RuntimeError):
    """The page couldn't be fetched for a reason that may pass (timeout, 5xx, 429): let RQ retry."""


def _keeps_its_text(bookmark) -> bool:
    """Its text came from the extension, or from a post that was read or whose owner added the video: a fetch
    that fails later says nothing about it."""
    return has_captured_content(bookmark) or (bookmark.strategy_used in VIDEO_SOURCES and bool(bookmark.extracted_text))


def _lock_row(uow, bookmark) -> None:
    """Wait for, then see, what another job is writing to this bookmark: its page and its video may be read on
    different workers, and each adds to the text that is there."""
    uow.session.refresh(bookmark, with_for_update=True)


def merged_into(bookmark_id: int) -> int:
    """The bookmark that took this one's place, else the same id: a video may arrive just after the merge."""
    return redis_cache.get_cache(f'merged_bookmark:{bookmark_id}') or bookmark_id


def _settle_share_link(bookmark_id: int, user_id: int, post_url: str) -> bool:
    """Give a bookmark that was saved by a share link its post's address. True when the post was saved before: that
    bookmark is kept, with the new note, tags and video, as when a full address is shared again."""
    from models import BookmarkMetadata
    from services.cache_invalidation_service import cache_invalidator
    from services import task_queue
    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        repeat = service.get_bookmark(bookmark_id)
        if not repeat:
            return False
        _lock_row(uow, repeat)
        kept, _ = service.find_saved_page(user_id, post_url)
        if kept is None:
            repeat.url = post_url
            return False
        _lock_row(uow, kept)
        kept_id, kept_url, was_read = kept.id, kept.url, bool(kept.extracted_text)
        changed = bool(repeat.notes) and service.set_notes(kept, repeat.notes)
        if repeat.tags:
            kept.tags = repeat.tags
        if (video_text := video_part(repeat.extracted_text)) and not video_part(kept.extracted_text):
            kept.extracted_text = f"{kept.extracted_text or ''}{video_text}"
            kept.content_hash = compute_content_hash(kept.extracted_text)
            kept.embedding_status = kept.analysis_status = 'PENDING'
            if (meta := uow.session.get(BookmarkMetadata, kept_id)):
                meta.jsonb_payload = {**meta.jsonb_payload, **reading_record('ok')}
            changed = True
        redis_cache.set_cache(f'merged_bookmark:{bookmark_id}', kept_id, ttl=3600)
        service.delete_bookmark(repeat)
    logger.info("share_link_merged", extra={"bookmark_id": bookmark_id, "kept_id": kept_id})
    cache_invalidator.after_content_delete(bookmark_id, user_id)
    cache_invalidator.after_content_update(kept_id, user_id)
    bump_lists_version(user_id)
    if not was_read:
        task_queue.process_bookmark_content_async(kept_id, kept_url, user_id)
    elif changed:
        PipelineOrchestrator().request_embedding(kept_id, user_id)
    return True


def _record_failed_fetch(bookmark_id: int, user_id: int, doc: ContentDocument, pipeline_run_id: str) -> bool:
    """Keep what the user saved, mark the fetch as failed and still make the bookmark searchable.

    Failure documents used to be stored as SUCCESS: empty text, its hash (which then blocked any
    later re-fetch from storing real content) and titles like "Failed to Acquire Content".

    Returns False when nothing was recorded (bookmark gone, or it has text already), in which case there is
    nothing to retry either.
    """
    from utils.event_bus import publish_pipeline_event
    status = {'blocked': 'BLOCKED', 'disallowed': 'DISALLOWED'}.get(doc.outcome, 'FAILED_FETCH')
    with UnitOfWork() as uow:
        bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
        if not bookmark:
            return False
        needs_embedding = bookmark.embedding_status != 'SUCCESS'
        kept = _keeps_its_text(bookmark)
        if not kept:
            bookmark.scrape_status = status
            bookmark.strategy_used = doc.fetch_metadata.strategy
            bookmark.scraped_at = datetime.utcnow()

    if kept:
        logger.info("bg_acquisition_kept_captured_content", extra={"bookmark_id": bookmark_id, "outcome": doc.outcome})
        if needs_embedding:
            PipelineOrchestrator().request_embedding(bookmark_id, user_id)
        return False

    logger.warning("bg_acquisition_fetch_failed", extra={
        "bookmark_id": bookmark_id, "status": status, "http_status": doc.fetch_metadata.http_status,
        "retryable": doc.retryable})
    publish_pipeline_event(
        event_type="bookmark.pipeline.scraping.failed",
        bookmark_id=bookmark_id,
        user_id=user_id,
        pipeline_run_id=pipeline_run_id,
        sequence=2,
        error={"error_code": status, "http_status": doc.fetch_metadata.http_status, "retryable": doc.retryable},
    )
    # Title, notes and URL still describe the bookmark; embed them so search can find it.
    if needs_embedding:
        PipelineOrchestrator().request_embedding(bookmark_id, user_id)
    return True


# A browser tab's unread count, e.g. "(381) System Design Interview - YouTube". Up to three digits or
# "99+", so a title that starts with a year such as "(2024) Year in review" is left alone.
_TAB_COUNTER = re.compile(r'^\((?:\d{1,3}|\d+\+)\)\s+(?=\S)')


def clean_title(title: str) -> str:
    """A page title as people read it: entities decoded, a tab's unread count dropped."""
    # Some sites encode their <title> or og:title twice, so one round of HTML parsing still leaves
    # "It&#39;s". Decoding once more costs only titles that really spell out an entity, which are rare.
    text = html.unescape(title or '').strip()
    return _TAB_COUNTER.sub('', text)


def needs_title(title: Optional[str]) -> bool:
    """No title yet, or one that only names the app a link was shared from or repeats an address."""
    title = (title or '').strip().lower()
    return title in ('', 'untitled', 'untitled bookmark', 'instagram') or bool(re.fullmatch(r'https?://\S+', title))


def truncate_title(title: str, max_len: int = 200) -> str:
    """Helper to cleanly truncate long titles on word boundaries."""
    title = clean_title(title)
    if not title or len(title) <= max_len:
        return title or "Untitled Bookmark"

    truncated = title[:max_len - 3]
    last_space = truncated.rfind(' ')
    if last_space > 150:
        return truncated[:last_space] + "..."
    return truncated + "..."


def extract_article_content(url: str, wait_for_turn: bool = True) -> ContentDocument:
    """
    Acquires and normalizes content from a URL using ContentAcquisitionEngine. Pass wait_for_turn=False in a
    web request: it can't wait for a busy site.
    """
    engine = ContentAcquisitionEngine()
    return engine.acquire_and_normalize(url, wait_for_turn=wait_for_turn)


def scrape_url_summary(url: str) -> Dict[str, Any]:
    """Run the acquisition engine and return the flat dict shape used by previews and scripts."""
    doc = extract_article_content(url, wait_for_turn=False)
    content = doc.markdown_content or ""
    headings = [line.lstrip("#").strip() for line in content.splitlines() if line.startswith("#")]
    return {
        "title": (doc.metadata.title or "") if doc.outcome == "ok" else "",
        "content": content,
        "headings": headings[:20],
        "meta_description": doc.metadata.description or "",
        # quality_metrics.score is 0-100; callers of this shape expect 1-10
        "quality_score": max(1, min(10, round(doc.quality_metrics.score / 10))),
    }


def validate_embedding(embedding, expected_dim: int = EXPECTED_EMBEDDING_DIM) -> bool:
    """Validate shape and values. Accepts lists/tuples and numpy arrays (what the model returns).

    Rejects all-zero vectors: get_embedding() returns zeros when the model fails, and a zero
    vector makes cosine distance undefined in pgvector.
    """
    if embedding is None:
        return False
    try:
        arr = np.asarray(embedding, dtype=np.float32)
    except (TypeError, ValueError):
        return False
    if arr.ndim != 1 or arr.shape[0] != expected_dim:
        return False
    return bool(np.all(np.isfinite(arr)) and np.any(arr))


def generate_comprehensive_embedding(
    title: str,
    description: str,
    meta_description: str,
    headings: list,
    extracted_text: str,
    url: Optional[str] = None
) -> Optional[np.ndarray]:
    """
    Generate comprehensive embedding.
    Priority: title > meta_description > headings > notes > extracted_text
    """
    embedding_parts = []

    if title and title.strip():
        embedding_parts.append(title.strip())

    if meta_description and meta_description.strip():
        embedding_parts.append(meta_description.strip())

    if headings:
        embedding_parts.append(' '.join(headings[:10]))

    if description and description.strip():
        embedding_parts.append(description.strip())

    if extracted_text and extracted_text.strip():
        text_sample = extracted_text[:5000]
        if len(extracted_text) > 6000:
            text_sample += " " + extracted_text[-1000:]
        embedding_parts.append(text_sample.strip())

    full_text = " | ".join(embedding_parts) if embedding_parts else (title or "Untitled")
    return get_embedding(full_text)


def process_bookmark_content_task(bookmark_id: int, url: str, user_id: int, imported: bool = False):
    """
    RQ Task function executing the 5-Stage Content Acquisition Engine.
    Acquires, quality-evaluates, normalizes, fingerprint-checks, and persists content,
    then notifies PipelineOrchestrator for downstream processing.
    """
    from utils.event_bus import publish_pipeline_event, generate_pipeline_run_id
    pipeline_run_id = generate_pipeline_run_id()

    logger.info("bg_acquisition_task_started", extra={"bookmark_id": bookmark_id, "user_id": user_id, "url": url, "run_id": pipeline_run_id})

    # Step 1: Initial existence check
    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        bookmark = service.get_bookmark(bookmark_id)
        if not bookmark:
            logger.error("bg_bookmark_not_found", extra={"bookmark_id": bookmark_id})
            return
        if bookmark.user_id != user_id:
            logger.error("bg_job_user_mismatch", extra={"bookmark_id": bookmark_id, "job_user_id": user_id,
                                                        "owner_id": bookmark.user_id})
            return
        # The job carries its own copy of the URL, and a job once ran with its neighbour's: four bookmarks
        # (a Wix page, a Netlify page, neetcode.io, a GitHub repo) were stored with the text of the
        # bookmark saved just before them. The row is the truth about which page this bookmark is.
        if bookmark.url and bookmark.url != url:
            logger.error("bg_job_url_mismatch", extra={"bookmark_id": bookmark_id, "job_url": url,
                                                      "stored_url": bookmark.url})
            url = bookmark.url
        bookmark_title = bookmark.title

    publish_pipeline_event(
        event_type="bookmark.pipeline.scraping.started",
        bookmark_id=bookmark_id,
        user_id=user_id,
        pipeline_run_id=pipeline_run_id,
        sequence=1,
        data={"url": url}
    )

    try:
        # Step 2: Execute extraction via extract_article_content
        scraped = extract_article_content(url)

        if isinstance(scraped, ContentDocument) and scraped.outcome != "ok":
            recorded = _record_failed_fetch(bookmark_id, user_id, scraped, pipeline_run_id)
            if recorded and scraped.retryable:
                raise TransientFetchError(f"fetch failed with HTTP {scraped.fetch_metadata.http_status}")
            return

        if isinstance(scraped, ContentDocument):
            extracted_text_raw = scraped.markdown_content
            scraped_title = scraped.metadata.title
            quality_score = scraped.quality_metrics.score
            author = scraped.metadata.author
            reading_time = scraped.metadata.reading_time_minutes
            language = scraped.metadata.language
            content_hash = scraped.content_hash
            strategy_used = scraped.fetch_metadata.strategy
            scrapling_version = scraped.fetch_metadata.scrapling_version
            extractor_version = scraped.extractor_version
            provider_raw_payload = scraped.provider_raw_payload
            if strategy_used == INSTAGRAM:
                provider_raw_payload = dict(provider_raw_payload)
                video_url, partial = provider_raw_payload.pop('video_url'), provider_raw_payload.pop('partial')
                provider_raw_payload['has_video_url'] = bool(video_url)
                if is_instagram_share(url):
                    kind = 'reel' if provider_raw_payload['kind'] == 'Reel' else 'p'
                    url = f"https://www.instagram.com/{kind}/{provider_raw_payload['code']}/"
                    if _settle_share_link(bookmark_id, user_id, url):
                        return
        elif isinstance(scraped, dict):
            extracted_text_raw = scraped.get('content', '')
            scraped_title = scraped.get('title', '')
            quality_score = scraped.get('quality_score', DEFAULT_QUALITY_SCORE)
            author = None
            reading_time = 0
            language = None
            content_hash = compute_content_hash(str(extracted_text_raw))
            strategy_used = "HTTP"
            scrapling_version = "0.2.0"
            extractor_version = "2.0.0"
            provider_raw_payload = {}
        else:
            extracted_text_raw = str(scraped)
            scraped_title = ''
            quality_score = DEFAULT_QUALITY_SCORE
            author = None
            reading_time = 0
            language = None
            content_hash = compute_content_hash(extracted_text_raw)
            strategy_used = "HTTP"
            scrapling_version = "0.2.0"
            extractor_version = "2.0.0"
            provider_raw_payload = {}

        final_title = bookmark_title
        if scraped_title and needs_title(bookmark_title):
            final_title = truncate_title(scraped_title.strip())

        extracted_text = None
        if extracted_text_raw is not None:
            extracted_text = str(extracted_text_raw).replace('\x00', '')

        # Step 3: Check Idempotency & Save to Database
        is_skipped = read_already = False
        with UnitOfWork() as uow:
            service = BookmarkService(uow)
            bookmark = service.get_bookmark(bookmark_id)
            if not bookmark or getattr(bookmark, 'scrape_status', None) == 'CANCELLED':
                logger.info("bg_bookmark_cancelled_during_acquisition", extra={"bookmark_id": bookmark_id})
                return
            if strategy_used in VIDEO_SOURCES:
                _lock_row(uow, bookmark)
            imported = imported or bookmark.source == IMPORTED  # the row knows it on a retry too

            if strategy_used in VIDEO_SOURCES and (video_text := video_part(bookmark.extracted_text)):
                # Read before, or its owner added the video while this fetch was waiting its turn.
                read_already = True
                extracted_text = f"{extracted_text}{video_text}"
                content_hash = compute_content_hash(extracted_text)
                provider_raw_payload.update(_record_of_kept_video(uow, bookmark_id, strategy_used))

            # A poor page, because the reader was down: it is kept, and FAILED_FETCH has the reconciler ask again.
            poor_for_now = isinstance(scraped, ContentDocument) and scraped.retryable
            asked_again = poor_for_now and bookmark.scrape_status == 'FAILED_FETCH'

            # Idempotency check: Content hash unchanged?
            needs_embedding = bookmark.embedding_status != 'SUCCESS'
            if getattr(bookmark, 'content_hash', None) == content_hash and content_hash:
                logger.info("bg_acquisition_idempotency_skip", extra={"bookmark_id": bookmark_id, "hash": content_hash})
                bookmark.scrape_status = 'FAILED_FETCH' if asked_again else 'SUCCESS'
                bookmark.scraped_at = datetime.utcnow()
                is_skipped = True
            elif has_captured_content(bookmark) and strategy_used not in VIDEO_SOURCES and not (
                    isinstance(scraped, ContentDocument) and fetch_beats_capture(bookmark.extracted_text, scraped)):
                # What the extension captured is what the user saw (signed in, rendered); a server
                # fetch only replaces it when clearly better, never with a thinner or challenge page.
                logger.info("bg_acquisition_kept_captured_content", extra={"bookmark_id": bookmark_id})
                content_hash = bookmark.content_hash
                is_skipped = True
            elif (isinstance(scraped, ContentDocument) and strategy_used not in VIDEO_SOURCES
                    and fetch_is_worse(bookmark.extracted_text, scraped)):
                logger.info("bg_acquisition_kept_better_text", extra={"bookmark_id": bookmark_id})
                content_hash = bookmark.content_hash
                bookmark.scrape_status = 'FAILED_FETCH' if asked_again else 'SUCCESS'
                bookmark.scraped_at = datetime.utcnow()
                is_skipped = True
            else:
                if needs_title(bookmark.title):
                    bookmark.title = final_title

                bookmark.extracted_text = extracted_text
                # With the text, not later: if this job is cut off, the reconciler still indexes and describes it.
                bookmark.embedding_status = bookmark.analysis_status = 'PENDING'
                bookmark.quality_score = quality_score
                bookmark.author = author
                bookmark.reading_time = reading_time
                bookmark.language = language
                bookmark.content_hash = content_hash
                bookmark.strategy_used = strategy_used
                bookmark.scrapling_version = scrapling_version
                bookmark.extractor_version = extractor_version
                bookmark.scrape_status = 'FAILED_FETCH' if poor_for_now else 'SUCCESS'
                bookmark.scraped_at = datetime.utcnow()

                # Persist raw provider JSON payload into bookmark_metadata table if payload exists
                if provider_raw_payload:
                    try:
                        from models import BookmarkMetadata
                        existing_meta = uow.session.query(BookmarkMetadata).filter_by(bookmark_id=bookmark_id).first()
                        if existing_meta:
                            existing_meta.jsonb_payload = provider_raw_payload
                            existing_meta.updated_at = datetime.utcnow()
                        else:
                            new_meta = BookmarkMetadata(bookmark_id=bookmark_id, jsonb_payload=provider_raw_payload)
                            uow.session.add(new_meta)
                    except Exception as meta_err:
                        logger.warning("bg_bookmark_metadata_persistence_warning", extra={"bookmark_id": bookmark_id, "error": str(meta_err)})


        if strategy_used == INSTAGRAM and not is_skipped and not read_already:
            # The caption is safe by now. Indexing waits for the video, so the post is indexed and described once.
            def address():
                if partial:
                    from scrapers.source_adapters import SourceUnavailable
                    raise SourceUnavailable("no video details")
                return video_url
            _read_post_video(bookmark_id, user_id,
                             lambda post: read_instagram_video(address(), post.get('duration'), user_id))
        elif strategy_used == YOUTUBE and not is_skipped and not read_already and not imported:
            # One Gemini request per video: a large import would use up its owner's day.
            _read_post_video(bookmark_id, user_id, lambda post: _notes_on_youtube_video(post, user_id))

        # Step 4: Publish Scraping Events & Trigger Pipeline Orchestrator
        orchestrator = PipelineOrchestrator()

        if is_skipped:
            skipped_event = ScrapingSkipped(bookmark_id=bookmark_id, user_id=user_id, url=url, content_hash=content_hash)
            orchestrator.handle_event(skipped_event)
            # Same content as last time, but an earlier embedding may have failed or been deferred.
            if needs_embedding:
                orchestrator.request_embedding(bookmark_id, user_id)
        else:
            completed_event = ScrapingCompleted(
                bookmark_id=bookmark_id,
                user_id=user_id,
                url=url,
                content_hash=content_hash,
                quality_score=quality_score,
                strategy_used=strategy_used
            )
            orchestrator.handle_event(completed_event)

        publish_pipeline_event(
            event_type="bookmark.pipeline.scraping.completed",
            bookmark_id=bookmark_id,
            user_id=user_id,
            pipeline_run_id=pipeline_run_id,
            sequence=2,
            data={
                "title": final_title,
                "content_length": len(extracted_text) if extracted_text else 0,
                "quality_score": quality_score,
                "strategy": strategy_used
            }
        )

    except TransientFetchError:
        raise
    except Exception:
        logger.exception("bg_acquisition_task_failed", extra={"bookmark_id": bookmark_id, "user_id": user_id})
        with UnitOfWork() as uow:
            service = BookmarkService(uow)
            bookmark = service.get_bookmark(bookmark_id)
            if bookmark and not _keeps_its_text(bookmark):
                # An error of ours says nothing about the page, so leave it to the reconciler's retries.
                bookmark.scrape_status = 'FAILED_FETCH'
                bookmark.scraped_at = datetime.utcnow()
        raise


class VideoNotReadYet(RuntimeError):
    """The added video could not be read for now; RQ tries again while the file is kept."""


def _will_be_retried() -> bool:
    from rq import get_current_job
    job = get_current_job()
    return bool(job and job.retries_left)


def read_uploaded_video_task(bookmark_id: int, user_id: int, path: str) -> None:
    """RQ task: read the video its owner added to an Instagram bookmark, then index and describe it again.

    The file is on the disk that the web and worker processes share. It is deleted unless another try follows."""
    video, outcome = None, 'interrupted'
    try:
        with open(path, 'rb') as file:
            data = file.read()
        video, outcome = read_video(data, user_id, source='upload')
    except FileNotFoundError:
        logger.warning("uploaded_video_missing", extra={"bookmark_id": bookmark_id})  # the container restarted
        return
    finally:
        try_again = video is None and outcome in OUT_OF_QUOTA + MAY_PASS and _will_be_retried()
        if not try_again and os.path.exists(path):
            os.remove(path)
    if try_again:
        raise VideoNotReadYet(outcome)
    if video is None:
        return
    bookmark_id = merged_into(bookmark_id)
    with UnitOfWork() as uow:
        bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
        if not bookmark or bookmark.user_id != user_id:
            return
        _lock_row(uow, bookmark)
        _store_video(uow, bookmark, video)
        if needs_title(bookmark.title):
            words = (video.on_screen or [video.speech or video.shows])[0]
            bookmark.title = truncate_title(f"Instagram Reel: {words if len(words) <= 80 else words[:80].rsplit(' ', 1)[0] + '…'}")
        bookmark.strategy_used = INSTAGRAM
        bookmark.scrape_status = 'SUCCESS'
        bookmark.scraped_at = datetime.utcnow()
    _index_with_video(bookmark_id, user_id)


def _store_video(uow, bookmark, video: VideoContent, outcome: str = 'ok') -> None:
    from models import BookmarkMetadata
    bookmark.extracted_text = with_video(bookmark.extracted_text, video)
    bookmark.content_hash = compute_content_hash(bookmark.extracted_text)
    bookmark.embedding_status = 'PENDING'
    bookmark.analysis_status = 'PENDING'
    meta = uow.session.get(BookmarkMetadata, bookmark.id)
    if meta:
        # Nothing left to retry
        meta.jsonb_payload = {**meta.jsonb_payload, **reading_record(outcome), 'video_profile': video.profile}


def add_transcript(uow, bookmark, transcript: str) -> bool:
    """Put the transcript from its owner's browser in place of notes on a stored video. False when it has one."""
    if VIDEO_SAID in video_part(bookmark.extracted_text):
        return False
    _lock_row(uow, bookmark)
    _store_video(uow, bookmark, VideoContent(transcript), 'from_browser')
    return True


def take_transcript(bookmark_id: int, user_id: int, transcript: str) -> bool:
    """Store what the user's browser found for a video that waits to be read, '' for nothing: Gemini may read it then.
    False when there is no such video."""
    from models import BookmarkMetadata
    stored = False
    with UnitOfWork() as uow:
        bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
        meta = uow.session.get(BookmarkMetadata, bookmark_id)
        if not bookmark or bookmark.user_id != user_id or bookmark.strategy_used != YOUTUBE or not meta:
            return False
        _lock_row(uow, bookmark)
        uow.session.refresh(meta)
        if meta.jsonb_payload.get('video_read') in READ:
            return True  # read meanwhile, and described: a second description would cost another request
        if transcript:
            stored = add_transcript(uow, bookmark, transcript)
        else:
            meta.jsonb_payload = {**meta.jsonb_payload, 'no_transcript': True}
    if stored:
        _index_with_video(bookmark_id, user_id)
    return True


def _waits_for_browser(bookmark_id: int) -> bool:
    from models import BookmarkMetadata
    with UnitOfWork() as uow:
        meta = uow.session.get(BookmarkMetadata, bookmark_id)
        return bool(meta and (meta.jsonb_payload or {}).get('video_read') == WAITING_FOR_BROWSER)


def _index_with_video(bookmark_id: int, user_id: int) -> None:
    from services.cache_invalidation_service import cache_invalidator
    cache_invalidator.after_content_update(bookmark_id, user_id)
    PipelineOrchestrator().request_embedding(bookmark_id, user_id)


def _read_post_video(bookmark_id: int, user_id: int,
                     read: Callable[[Dict[str, Any]], Tuple[Optional[VideoContent], str]]) -> bool:
    """Read the video of a stored post and add it to the text. True when there is something new to index.
    `read` gets what the bookmark's metadata keeps about the post, and answers as services.video_reader does.

    The try is recorded before it starts: one that is cut off must not look as if it never happened, or the
    reconciler would repeat it every few minutes."""
    from core.job_timeout import JobTimeoutException
    from models import BookmarkMetadata
    from scrapers.source_adapters import SourceUnavailable
    with UnitOfWork() as uow:
        bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
        meta = uow.session.get(BookmarkMetadata, bookmark_id)
        if not bookmark or bookmark.user_id != user_id or not meta or meta.jsonb_payload.get('video_read') in READ:
            return False
        earlier = dict(meta.jsonb_payload)
        meta.jsonb_payload = {**earlier, **reading_record('interrupted', earlier)}
    video = None
    try:
        video, outcome = read(earlier)
    except SourceUnavailable as e:
        outcome = 'gone' if e.gone else 'download_failed'
    except JobTimeoutException:
        # What is left of the job takes a second, and RQ allows a minute more.
        logger.warning("video_timed_out", extra={"bookmark_id": bookmark_id})
        return False
    with UnitOfWork() as uow:
        bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
        if bookmark:
            _lock_row(uow, bookmark)
        meta = uow.session.get(BookmarkMetadata, bookmark_id)
        if not bookmark or not meta or meta.jsonb_payload.get('video_read') in READ:
            return False  # deleted, or its owner added the video meanwhile
        if video is None:
            meta.jsonb_payload = {**meta.jsonb_payload, **reading_record(outcome, earlier)}
            return False
        _store_video(uow, bookmark, video)
    return True


def _record_of_kept_video(uow, bookmark_id: int, strategy: str) -> Dict[str, Any]:
    """The reading record of a video whose text outlives a new fetch of its page. A YouTube video counts as read by
    Gemini, and may be reused for other people, only when it is on record: the extension's text could say anything."""
    from models import BookmarkMetadata
    meta = uow.session.get(BookmarkMetadata, bookmark_id)
    earlier = (meta.jsonb_payload or {}) if meta else {}
    if strategy == YOUTUBE and earlier.get('video_read') != 'ok':
        return reading_record('from_browser')
    return {**reading_record('ok'), 'video_profile': earlier.get('video_profile')}


def _notes_on_youtube_video(post: Dict[str, Any], user_id: int) -> Tuple[Optional[VideoContent], str]:
    with UnitOfWork() as uow:
        video = youtube_notes_of_another_bookmark(uow.session, post['video_id'])
    if video:
        logger.info("video_read", extra={"outcome": "reused", "source": "youtube"})
        return video, 'ok'
    if post.get('duration') and 'video_read' not in post and browser_is_around(user_id):
        return None, WAITING_FOR_BROWSER
    return read_youtube_video(post['video_id'], post.get('duration'), user_id)


def retry_reel_video_task(bookmark_id: int, user_id: int) -> None:
    """RQ task: read the video of a Reel or YouTube link that was stored without it, then index and describe it again."""
    from scrapers.source_adapters import fresh_instagram_video
    with UnitOfWork() as uow:
        bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
        url = bookmark.url if bookmark else ''

    def read(post):
        if post.get('video_id'):
            return _notes_on_youtube_video(post, user_id)
        return read_instagram_video(fresh_instagram_video(url), post.get('duration'), user_id)
    if _read_post_video(bookmark_id, user_id, read):
        _index_with_video(bookmark_id, user_id)


def generate_embedding_task(bookmark_id: int, user_id: int):
    """
    Decoupled RQ Task function for vector embedding generation.
    Enqueued by PipelineOrchestrator on scraping completion.
    """
    from utils.event_bus import publish_pipeline_event, generate_pipeline_run_id
    pipeline_run_id = generate_pipeline_run_id()

    logger.info("bg_embedding_task_started", extra={"bookmark_id": bookmark_id, "user_id": user_id})

    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        bookmark = service.get_bookmark(bookmark_id)
        if not bookmark:
            return

        title = bookmark.title
        notes = bookmark.notes or ''
        text = bookmark.extracted_text or ''
        url = bookmark.url
        has_content = bool(text.strip()) or note_says_enough(notes)

    publish_pipeline_event(
        event_type="bookmark.pipeline.embedding.started",
        bookmark_id=bookmark_id,
        user_id=user_id,
        pipeline_run_id=pipeline_run_id,
        sequence=3,
    )

    def _failed(code, message):
        publish_pipeline_event(
            event_type="bookmark.pipeline.embedding.failed",
            bookmark_id=bookmark_id,
            user_id=user_id,
            pipeline_run_id=pipeline_run_id,
            sequence=4,
            error={"code": code, "message": message},
        )

    start_embed = time.time()
    try:
        embedding = generate_comprehensive_embedding(
            title=title,
            description=notes,
            meta_description="",
            headings=[],
            extracted_text=text,
            url=url
        )
    except Exception as e:
        # RQ retries the job; the dashboard still learns this attempt failed.
        _failed("embedding_unavailable", str(e)[:200])
        raise
    embed_duration_ms = round((time.time() - start_embed) * 1000)

    is_embedded = False
    with UnitOfWork() as uow:
        service = BookmarkService(uow)
        bookmark = service.get_bookmark(bookmark_id)
        if bookmark and ((bookmark.notes or ''), (bookmark.extracted_text or '')) != (notes, text):
            # A new note or video arrived meanwhile, and could not queue a second job while this one ran.
            logger.info("bg_embedding_outdated", extra={"bookmark_id": bookmark_id})
            bookmark.embedding_status = 'PENDING'
        elif bookmark:
            if validate_embedding(embedding):
                bookmark.embedding = embedding
                bookmark.embedding_metadata = {"model": active_embedding_model_name()}
                bookmark.embedding_status = 'SUCCESS'
                bookmark.embedded_at = datetime.utcnow()
                is_embedded = True
            else:
                bookmark.embedding_status = 'FAILED'

    if is_embedded:
        publish_pipeline_event(
            event_type="bookmark.pipeline.embedding.completed",
            bookmark_id=bookmark_id,
            user_id=user_id,
            pipeline_run_id=pipeline_run_id,
            sequence=4,
            data={"model": active_embedding_model_name(), "duration_ms": embed_duration_ms},
        )
    elif not validate_embedding(embedding):
        _failed("invalid_embedding", "The model returned an unusable vector")

    # Passage chunks (full-text coverage beyond the model's input limit). Separate transaction so a
    # chunking failure never loses the document embedding above.
    if is_embedded:
        try:
            with UnitOfWork() as uow:
                if uow.session.get_bind().dialect.name == 'postgresql':
                    from services.hybrid_search import index_content_chunks
                    n_chunks = index_content_chunks(uow.session, bookmark_id)
                    logger.info("bg_chunks_indexed", extra={"bookmark_id": bookmark_id, "chunks": n_chunks})
        except Exception as chunk_err:
            logger.warning("bg_chunk_indexing_failed", extra={"bookmark_id": bookmark_id, "error": str(chunk_err)})
            # Search reads the passages: FAILED makes the reconciler embed the bookmark again. The analysis
            # waits for that too, or every failed round would spend another Gemini call.
            is_embedded = False
            with UnitOfWork() as uow:
                bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
                if bookmark:
                    bookmark.embedding_status = 'FAILED'

    described = False
    if has_content and is_embedded:
        try:
            with UnitOfWork() as uow:
                bookmark = BookmarkService(uow).get_bookmark(bookmark_id)
                if bookmark and bookmark.analysis_status != 'SUCCESS':
                    _lock_row(uow, bookmark)  # a note added meanwhile must be described too
                    described = use_video_profile(uow.session, bookmark) or reuse_profile(uow.session, bookmark)
        except Exception:
            logger.exception("bg_profile_reuse_failed", extra={"bookmark_id": bookmark_id})
        if described:
            logger.info("bg_profile_reused", extra={"bookmark_id": bookmark_id})

    if importing():
        return  # the page worker clears the caches once for many bookmarks, and the reconciler paces the analyses

    # Selective cache invalidation
    try:
        from services.cache_invalidation_service import cache_invalidator
        cache_invalidator.after_content_update(bookmark_id, user_id)
    except Exception as cache_err:
        logger.warning("bg_embedding_cache_invalidation_warning", extra={"bookmark_id": bookmark_id, "error": str(cache_err)})

    # Not written here: the next bookmarks would wait to become searchable for as long as Gemini takes.
    # A video whose transcript is on its way is described once, with it.
    if has_content and is_embedded and not described and not _waits_for_browser(bookmark_id):
        add_description(bookmark_id)


def analyze_bookmark_task(bookmark_id: int, user_id: int):
    """
    Run the AI analysis for one bookmark that waited for it in services/page_queue.py.
    """
    from services.background_analysis_service import analyze_content
    logger.info("bg_analysis_task_started", extra={"bookmark_id": bookmark_id, "user_id": user_id})
    analyze_content(bookmark_id, user_id)
