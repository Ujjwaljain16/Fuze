"""Fetching a saved page again must never leave the bookmark with less than it had."""
from contextlib import ExitStack
from unittest.mock import patch

import pytest

from scrapers.fetchers.reader_fetcher import ReaderResult
from tests.test_acquisition_tiers import ARTICLE, _engine, _page

URL = "https://example.com/saved-article"
SHELL = "Just a short note here."
CONSENT = " ".join(["We and our partners store cookies on your device, choose what you allow."] * 7)


def _html(text):
    return f"<html><head><title>Example</title></head><body><p>{text}</p></body></html>".encode()


def _fetch(html, reader):
    with ExitStack() as stack:
        engine, _ = _engine(stack, _page(html, url=URL), reader_result=reader)
        return engine.acquire_and_normalize(URL)


def _saved(app, user_id, text, **fields):
    from models import SavedContent, db
    with app.app_context():
        row = SavedContent(**{**dict(user_id=user_id, url=URL, title='Vector indexes', extracted_text=text,
                                     scrape_status='SUCCESS', embedding_status='SUCCESS', analysis_status='SUCCESS',
                                     strategy_used='READER', content_hash='old'), **fields})
        db.session.add(row)
        db.session.commit()
        return row.id


def _refetch(app, user_id, bookmark_id, doc):
    from models import SavedContent, db
    from services import bookmark_processing_service as processing
    with app.app_context():
        with patch.object(processing, 'extract_article_content', return_value=doc), \
             patch('services.pipeline_orchestrator.PipelineOrchestrator.handle_event'), \
             patch('services.pipeline_orchestrator.PipelineOrchestrator.request_embedding'), \
             patch('utils.event_bus.publish_pipeline_event'):
            processing.process_bookmark_content_task(bookmark_id, URL, user_id)
        db.session.expire_all()
        row = db.session.get(SavedContent, bookmark_id)
        db.session.expunge(row)
        return row


@pytest.mark.parametrize('page', [SHELL, CONSENT], ids=['empty shell', 'consent page'])
def test_a_poor_page_does_not_replace_the_article(app, test_user, monkeypatch, page):
    monkeypatch.setenv("ENABLE_READER_FALLBACK", "true")
    doc = _fetch(_html(page), ReaderResult(ok=False, retryable=True))
    assert doc.outcome == "ok" and 0 < len(doc.markdown_content.split()) < len(ARTICLE.split())
    row = _refetch(app, test_user['id'], _saved(app, test_user['id'], ARTICLE), doc)
    assert row.extracted_text == ARTICLE
    assert (row.content_hash, row.strategy_used, row.title) == ('old', 'READER', 'Vector indexes')
    assert (row.scrape_status, row.embedding_status, row.analysis_status) == ('SUCCESS',) * 3


def test_a_poor_page_is_still_stored_when_there_is_nothing_better(app, test_user, monkeypatch):
    monkeypatch.setenv("ENABLE_READER_FALLBACK", "true")
    doc = _fetch(_html(SHELL), ReaderResult(ok=False, retryable=True))
    row = _refetch(app, test_user['id'], _saved(app, test_user['id'], None, content_hash=None), doc)
    assert SHELL in row.extracted_text


def test_a_good_page_that_got_shorter_replaces_the_article_and_is_described_again(app, test_user):
    shorter = " ".join(ARTICLE.split()[:300])
    doc = _fetch(b"<html><head><title>x</title></head><body>x</body></html>",
                 ReaderResult(ok=True, content=shorter, title="Vector indexes", final_url=URL, http_status=200))
    if doc.quality_metrics.score < 70:
        from dataclasses import replace
        doc = replace(doc, quality_metrics=replace(doc.quality_metrics, score=80))
    row = _refetch(app, test_user['id'], _saved(app, test_user['id'], ARTICLE), doc)
    assert row.extracted_text == doc.markdown_content != ARTICLE
    assert (row.embedding_status, row.analysis_status) == ('PENDING', 'PENDING')


def test_a_url_as_title_is_replaced_by_the_pages_own(app, test_user, monkeypatch):
    monkeypatch.setenv("ENABLE_READER_FALLBACK", "true")
    doc = _fetch(_html(CONSENT), ReaderResult(ok=False, retryable=True))
    row = _refetch(app, test_user['id'], _saved(app, test_user['id'], None, title=URL, content_hash=None), doc)
    assert row.title == 'Example'


def test_a_page_read_in_part_because_the_reader_was_down_is_read_again(app, test_user, monkeypatch):
    monkeypatch.setenv("ENABLE_READER_FALLBACK", "true")
    reader_down = _fetch(_html(SHELL), ReaderResult(ok=False, retryable=True))
    bookmark_id = _saved(app, test_user['id'], None, content_hash=None, scrape_status='PENDING')
    for _ in range(2):
        row = _refetch(app, test_user['id'], bookmark_id, reader_down)
        assert SHELL in row.extracted_text and row.scrape_status == 'FAILED_FETCH'
    row = _refetch(app, test_user['id'], bookmark_id,
                   _fetch(_html(SHELL), ReaderResult(ok=True, content=ARTICLE, title="x", final_url=URL, http_status=200)))
    assert len(row.extracted_text) > len(SHELL) * 5 and row.scrape_status == 'SUCCESS'


def test_a_short_page_that_the_reader_did_answer_for_is_final(app, test_user, monkeypatch):
    monkeypatch.setenv("ENABLE_READER_FALLBACK", "true")
    doc = _fetch(_html(SHELL), ReaderResult(ok=False, retryable=False))
    row = _refetch(app, test_user['id'], _saved(app, test_user['id'], None, content_hash=None), doc)
    assert row.scrape_status == 'SUCCESS'
