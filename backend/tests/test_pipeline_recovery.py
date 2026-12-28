"""Failed fetches are recorded honestly, retried when that can help, and nothing stays stuck."""
from contextlib import contextmanager
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import delete

from scrapers.models import (ContentDocument, FetchMetadata, NormalizedMetadata, QualityMetrics,
                             RawFetchResult, compute_content_hash)


def _failed_doc(status, retryable, outcome='failed'):
    return ContentDocument(
        url='https://example.com/a', canonical_url='https://example.com/a', content_hash=compute_content_hash(''),
        markdown_content='', metadata=NormalizedMetadata(title='Failed to Acquire Content'), provider_raw_payload={},
        quality_metrics=QualityMetrics(score=0, has_title=False, has_article_body=False, word_count=0,
                                       hydration_detected=False, challenge_detected=True),
        fetch_metadata=FetchMetadata(strategy='HTTP', attempts=1, http_status=status, redirected=False),
        outcome=outcome, retryable=retryable)


@pytest.fixture(autouse=True)
def no_bookmarks_from_other_tests(app):
    """A reconciler pass covers every user, so a bookmark another test file left behind is real work to it."""
    from models import db, SavedContent
    with app.app_context():
        db.session.execute(delete(SavedContent))
        db.session.commit()


@pytest.fixture
def saved_bookmark(app, test_user):
    from models import db, SavedContent
    with app.app_context():
        bm = SavedContent(user_id=test_user['id'], url='https://example.com/a', title='My own title',
                          notes='why I saved it', extracted_text='earlier text', content_hash='earlier-hash')
        db.session.add(bm)
        db.session.commit()
        yield bm.id


def _bookmark(app, bookmark_id):
    from models import db, SavedContent
    with app.app_context():
        db.session.expire_all()
        return db.session.get(SavedContent, bookmark_id)


@pytest.mark.parametrize('status,retryable', [(503, True), (404, False)])
def test_failed_fetch_keeps_user_data_and_is_marked_failed(app, test_user, saved_bookmark, status, retryable):
    from services.bookmark_processing_service import TransientFetchError, process_bookmark_content_task
    with patch('services.bookmark_processing_service.extract_article_content', return_value=_failed_doc(status, retryable)), \
         patch('services.pipeline_orchestrator.PipelineOrchestrator.request_embedding') as request_embedding, \
         app.app_context():
        if retryable:
            with pytest.raises(TransientFetchError):  # RQ retries the job
                process_bookmark_content_task(saved_bookmark, 'https://example.com/a', test_user['id'])
        else:
            process_bookmark_content_task(saved_bookmark, 'https://example.com/a', test_user['id'])

    bm = _bookmark(app, saved_bookmark)
    assert bm.scrape_status == 'FAILED_FETCH'
    assert bm.title == 'My own title' and bm.extracted_text == 'earlier text' and bm.content_hash == 'earlier-hash'
    request_embedding.assert_called_once()  # still searchable by title/notes


def test_challenge_page_is_marked_blocked(app, test_user, saved_bookmark):
    from services.bookmark_processing_service import process_bookmark_content_task
    with patch('services.bookmark_processing_service.extract_article_content',
               return_value=_failed_doc(200, False, outcome='blocked')), \
         patch('services.pipeline_orchestrator.PipelineOrchestrator.request_embedding'), app.app_context():
        process_bookmark_content_task(saved_bookmark, 'https://example.com/a', test_user['id'])
    assert _bookmark(app, saved_bookmark).scrape_status == 'BLOCKED'


def test_blocked_page_whose_reader_timed_out_is_retried(app, test_user, saved_bookmark):
    # Our fetch got a challenge page and the reader tier timed out: a later attempt may get through.
    from services.bookmark_processing_service import TransientFetchError, process_bookmark_content_task
    with patch('services.bookmark_processing_service.extract_article_content',
               return_value=_failed_doc(200, True, outcome='blocked')), \
         patch('services.pipeline_orchestrator.PipelineOrchestrator.request_embedding'), app.app_context():
        with pytest.raises(TransientFetchError):
            process_bookmark_content_task(saved_bookmark, 'https://example.com/a', test_user['id'])
    bm = _bookmark(app, saved_bookmark)
    assert bm.scrape_status == 'BLOCKED' and bm.extracted_text == 'earlier text'


def test_engine_escalates_a_challenge_page_to_the_reader(monkeypatch):
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    from scrapers.fetchers.reader_fetcher import ReaderResult
    monkeypatch.setenv('ENABLE_READER_FALLBACK', 'true')
    challenge = b'<html><head><title>Just a moment...</title></head><body>Checking your browser before accessing</body></html>'
    meta = FetchMetadata(strategy='HTTP', attempts=1, http_status=200, redirected=False)
    page = RawFetchResult(url='https://example.com/x', final_url='https://example.com/x', http_status=200,
                          headers={}, raw_content=challenge, fetch_metadata=meta)
    article = 'Rendered by the reader service with the full article text. ' * 40
    engine = ContentAcquisitionEngine()
    with patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
         patch('scrapers.rate_limiter.DomainRateLimiter.acquire', return_value=(True, 0.0)), \
         patch('scrapers.robots_manager.RobotsManager.can_fetch', return_value=True), \
         patch('core.circuit_breaker.RedisCircuitBreaker.allow_request', return_value=True), \
         patch('scrapers.source_adapters.fetch_from_source', return_value=None), \
         patch.object(engine.fetchers['HTTP'], 'fetch', return_value=page), \
         patch.object(engine.reader, 'fetch', return_value=ReaderResult(ok=True, content=article, title='Article',
                                                                        http_status=200)):
        doc = engine.acquire_and_normalize('https://example.com/x')
    assert doc.outcome == 'ok' and doc.retryable is False
    assert doc.fetch_metadata.strategy == 'READER' and doc.markdown_content.startswith('Rendered by the reader')


def test_article_mentioning_access_denied_is_not_a_challenge_page():
    from scrapers.quality_evaluator import QualityEvaluator
    article = ("When S3 returns Access Denied, check the bucket policy and the IAM role. " * 60)
    html = f"<html><body><article><h1>Fixing S3 403 Forbidden</h1><p>{article}</p></article></body></html>"
    metrics = QualityEvaluator().evaluate(html=html, clean_text=article, title="Fixing S3 403 Forbidden errors")
    assert not metrics.challenge_detected and metrics.score >= 70

    short = QualityEvaluator().evaluate(html="<html><title>Just a moment...</title></html>",
                                        clean_text="Checking your browser before accessing", title="Just a moment...")
    assert short.challenge_detected


@pytest.mark.parametrize('status,retryable', [(404, False), (503, True), (429, True)])
def test_engine_reports_fetch_failures(status, retryable):
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    meta = FetchMetadata(strategy='HTTP', attempts=1, http_status=status, redirected=False)
    page = RawFetchResult(url='https://example.com/x', final_url='https://example.com/x', http_status=status,
                          headers={}, raw_content=b'<html><body><h1>Error</h1><p>Not here</p></body></html>',
                          fetch_metadata=meta)
    engine = ContentAcquisitionEngine()
    with patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
         patch('scrapers.rate_limiter.DomainRateLimiter.acquire', return_value=(True, 0.0)), \
         patch('scrapers.robots_manager.RobotsManager.can_fetch', return_value=True), \
         patch('core.circuit_breaker.RedisCircuitBreaker.allow_request', return_value=True), \
         patch('scrapers.source_adapters.fetch_from_source', return_value=None), \
         patch.object(engine.fetchers['HTTP'], 'fetch', return_value=page):
        doc = engine.acquire_and_normalize('https://example.com/x')
    assert doc.outcome == 'failed' and doc.retryable is retryable
    assert doc.markdown_content == ''  # the error page is not stored as the bookmark's content


class _FakeRedis:
    def __init__(self):
        self.data = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return False
        self.data[key] = value
        return True

    def get(self, key):
        return self.data.get(key)

    def mget(self, keys):
        return [self.data.get(key) for key in keys]

    def zrangebyscore(self, *args, **kwargs):
        return []   # no retries waiting

    def incr(self, key):
        self.data[key] = int(self.data.get(key, 0)) + 1
        return self.data[key]

    def expire(self, key, seconds):
        return True

    def delete(self, *keys):
        return sum(self.data.pop(key, None) is not None for key in keys)


def test_reconciler_requeues_stuck_and_failed_work(app, test_user):
    from models import db, SavedContent
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        rows = {
            'stuck_pending': SavedContent(user_id=test_user['id'], url='https://e.com/1', title='1',
                                          scrape_status='PENDING', saved_at=now - timedelta(hours=1)),
            'fresh_pending': SavedContent(user_id=test_user['id'], url='https://e.com/2', title='2',
                                          scrape_status='PENDING', saved_at=now),
            'failed_due': SavedContent(user_id=test_user['id'], url='https://e.com/3', title='3',
                                       scrape_status='FAILED_FETCH', saved_at=now - timedelta(days=1),
                                       scraped_at=now - timedelta(hours=2), embedding_status='SUCCESS'),
            'failed_recent': SavedContent(user_id=test_user['id'], url='https://e.com/4', title='4',
                                          scrape_status='FAILED_FETCH', saved_at=now - timedelta(days=1),
                                          scraped_at=now - timedelta(minutes=5), embedding_status='SUCCESS'),
            'not_embedded': SavedContent(user_id=test_user['id'], url='https://e.com/5', title='5',
                                         scrape_status='SUCCESS', embedding_status='FAILED',
                                         saved_at=now - timedelta(hours=1), scraped_at=now - timedelta(hours=1)),
        }
        db.session.add_all(rows.values())
        db.session.commit()
        ids = {name: row.id for name, row in rows.items()}

        fake = _FakeRedis()
        with patch.object(pipeline_reconciler, '_redis', return_value=fake), \
             patch('services.task_queue.enqueue_bookmark_processing', return_value=MagicMock()) as enqueue_fetch, \
             patch('services.pipeline_orchestrator.PipelineOrchestrator.enqueue_embedding', return_value=True) as embed:
            counts = pipeline_reconciler.reconcile(now)
            requeued = {call.args[0] for call in enqueue_fetch.call_args_list}
            embedded = {call.args[0] for call in embed.call_args_list}

            # a second pass inside the same interval is a no-op (lock)
            assert pipeline_reconciler.reconcile(now) == {k: 0 for k in counts}

    assert requeued == {ids['stuck_pending'], ids['failed_due']}
    assert ids['not_embedded'] in embedded
    assert ids['fresh_pending'] not in requeued and ids['failed_recent'] not in requeued


def test_reconciler_gives_up_after_the_backoff_schedule(app, test_user):
    from models import db, SavedContent
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        row = SavedContent(user_id=test_user['id'], url='https://e.com/dead', title='dead',
                           scrape_status='FAILED_FETCH', embedding_status='SUCCESS',
                           saved_at=now - timedelta(days=5), scraped_at=now - timedelta(days=2))
        db.session.add(row)
        db.session.commit()
        row_id = row.id
        fake = _FakeRedis()
        fake.data[pipeline_reconciler._ATTEMPTS_KEY.format(row_id)] = len(pipeline_reconciler.FETCH_RETRY_BACKOFF)
        with patch.object(pipeline_reconciler, '_redis', return_value=fake), \
             patch('services.task_queue.enqueue_bookmark_processing') as enqueue_fetch:
            counts = pipeline_reconciler.reconcile(now)
    enqueue_fetch.assert_not_called()
    assert counts['fetch_gave_up'] >= 1
    with app.app_context():
        assert db.session.get(SavedContent, row_id).scrape_status == 'FAILED'  # out of the retry window


def test_an_error_of_ours_is_retried_like_a_fetch_that_failed(app, test_user):
    from models import db, SavedContent
    from services import bookmark_processing_service as processing
    with app.app_context():
        row = SavedContent(user_id=test_user['id'], url='https://e.com/crash', title='crash')
        db.session.add(row)
        db.session.commit()
        row_id = row.id
        with patch.object(processing, 'extract_article_content', side_effect=KeyError('a bug')), \
             patch('utils.event_bus.publish_pipeline_event'), pytest.raises(KeyError):
            processing.process_bookmark_content_task(row_id, 'https://e.com/crash', test_user['id'])
    row = _bookmark(app, row_id)
    assert row.scrape_status == 'FAILED_FETCH' and row.scraped_at  # the wait before the retry counts from here


def test_a_page_read_in_part_is_tried_again_without_an_rq_job_and_keeps_its_text(app, test_user):
    from models import db, SavedContent
    from services import pipeline_reconciler
    from services.page_queue import claim_next
    now = datetime.utcnow()
    with app.app_context():
        row = SavedContent(user_id=test_user['id'], url='https://e.com/part', title='part', extracted_text='a part',
                           scrape_status='FAILED_FETCH', embedding_status='SUCCESS', analysis_status='SUCCESS',
                           saved_at=now - timedelta(days=1), scraped_at=now - timedelta(hours=2))
        db.session.add(row)
        db.session.commit()
        row_id = row.id
        fake = _FakeRedis()
        with patch.object(pipeline_reconciler, '_redis', return_value=fake), \
             patch('services.task_queue.enqueue_bookmark_processing') as enqueue_fetch:
            assert pipeline_reconciler.reconcile(now)['fetch_requeued'] == 1
            waiting = claim_next()
            assert waiting.id == row_id and waiting.imported  # behind what people just saved

            fake.data.pop(pipeline_reconciler._LOCK_KEY)
            fake.data[pipeline_reconciler._ATTEMPTS_KEY.format(row_id)] = len(pipeline_reconciler.FETCH_RETRY_BACKOFF)
            assert pipeline_reconciler.reconcile(now + timedelta(days=2))['fetch_gave_up'] == 1
        enqueue_fetch.assert_not_called()
        row = db.session.get(SavedContent, row_id)
        assert (row.scrape_status, row.extracted_text) == ('SUCCESS', 'a part')


def _analysis_row(test_user, url, now, **fields):
    from models import SavedContent
    values = dict(user_id=test_user['id'], url=url, title='t', scrape_status='SUCCESS',
                  embedding_status='SUCCESS', extracted_text='article text', analysis_status='PENDING',
                  saved_at=now - timedelta(days=1), scraped_at=now - timedelta(days=1),
                  embedded_at=now - timedelta(hours=1))
    values.update(fields)
    return SavedContent(**values)


def _run_analysis_pass(fake, now, allowance=True):
    """One reconcile pass with every queue mocked; returns (counts, analysed bookmark ids)."""
    from services import pipeline_reconciler
    from services.pipeline_reconciler import _LOCK_KEY
    fake.data.pop(_LOCK_KEY, None)  # each call is a new interval
    queue = MagicMock()
    queue.__len__.return_value = 0
    with patch.object(pipeline_reconciler, '_redis', return_value=fake), \
         patch('services.task_queue.enqueue_bookmark_processing', return_value=MagicMock()), \
         patch('services.pipeline_orchestrator.PipelineOrchestrator.enqueue_embedding', return_value=True), \
         patch('services.task_queue.get_queue', return_value=queue), \
         patch('services.multi_user_api_manager.has_gemini_allowance', return_value=allowance), \
         patch.object(pipeline_reconciler, 'add_description') as describe:
        counts = pipeline_reconciler.reconcile(now)
    return counts, {call.args[0] for call in describe.call_args_list}


def test_reconciler_retries_failed_and_deferred_analyses(app, test_user):
    from models import db
    now = datetime.utcnow()
    with app.app_context():
        rows = {
            'pending': _analysis_row(test_user, 'https://e.com/a1', now),  # deferred: daily allowance ran out
            'failed': _analysis_row(test_user, 'https://e.com/a2', now, analysis_status='FAILED'),
            'fresh': _analysis_row(test_user, 'https://e.com/a3', now, embedded_at=now - timedelta(minutes=2)),
            'no_text': _analysis_row(test_user, 'https://e.com/a4', now, extracted_text=None),
            'not_embedded': _analysis_row(test_user, 'https://e.com/a5', now, embedding_status='PENDING'),
            'done': _analysis_row(test_user, 'https://e.com/a6', now, analysis_status='SUCCESS'),
        }
        db.session.add_all(rows.values())
        db.session.commit()
        ids = {name: row.id for name, row in rows.items()}

        counts, analysed = _run_analysis_pass(_FakeRedis(), now)

    assert {ids['pending'], ids['failed']} <= analysed
    assert not analysed & {ids['fresh'], ids['no_text'], ids['not_embedded'], ids['done']}
    assert counts['analysis_requeued'] >= 2


def test_analysis_retries_back_off_then_give_up(app, test_user):
    from models import SavedContent, db
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        row = _analysis_row(test_user, 'https://e.com/flaky', now, analysis_status='FAILED',
                            saved_at=now + timedelta(days=1))  # newest, so it is always in the window
        db.session.add(row)
        db.session.commit()
        row_id = row.id
        fake = _FakeRedis()

        schedule = [now]
        for wait in pipeline_reconciler.ANALYSIS_RETRY_BACKOFF:
            schedule.append(schedule[-1] + wait)
        for attempt_at in schedule:
            # just before the backoff has passed: not yet
            if attempt_at != now:
                assert row_id not in _run_analysis_pass(fake, attempt_at - timedelta(minutes=1))[1]
            assert row_id in _run_analysis_pass(fake, attempt_at)[1]
            with patch.object(pipeline_reconciler, '_redis', return_value=fake):
                pipeline_reconciler.count_failed_analysis(row_id, attempt_at)

        counts, analysed = _run_analysis_pass(fake, schedule[-1] + timedelta(days=7))
        assert row_id not in analysed
        assert counts['analysis_gave_up'] == 1
        assert row_id not in _run_analysis_pass(fake, schedule[-1] + timedelta(days=60))[1]

        # A new text is a new start.
        row = db.session.get(SavedContent, row_id)
        assert row.analysis_status == 'GAVE_UP'
        row.analysis_status = 'PENDING'
        db.session.commit()
        assert row_id in _run_analysis_pass(fake, schedule[-1] + timedelta(days=61))[1]


def test_one_users_backlog_does_not_keep_other_users_out(app, test_user, monkeypatch):
    from models import User, db
    from services import pipeline_reconciler
    monkeypatch.setattr(pipeline_reconciler, 'CANDIDATE_WINDOW', 4)
    now = datetime.utcnow()
    with app.app_context():
        other = User(username='small_library', email='small@example.com', password_hash='x')
        db.session.add(other)
        db.session.flush()
        backlog = [_analysis_row(test_user, f'https://e.com/backlog-{i}', now) for i in range(10)]
        single = _analysis_row({'id': other.id}, 'https://e.com/single', now, saved_at=now - timedelta(days=9))
        db.session.add_all([*backlog, single])
        db.session.commit()
        assert single.id in _run_analysis_pass(_FakeRedis(), now)[1]
        db.session.delete(single)
        db.session.delete(other)
        db.session.commit()


def test_an_analysis_that_is_only_postponed_never_runs_out_of_tries(app, test_user):
    from models import db
    now = datetime.utcnow()
    with app.app_context():
        row = _analysis_row(test_user, 'https://e.com/postponed', now)
        db.session.add(row)
        db.session.commit()
        fake = _FakeRedis()
        for hours in range(10):  # queued, and postponed again before the model was asked
            assert row.id in _run_analysis_pass(fake, now + timedelta(hours=hours))[1]
            assert row.id not in _run_analysis_pass(fake, now + timedelta(hours=hours, minutes=50))[1]


def test_analysis_retry_waits_for_the_users_gemini_allowance(app, test_user):
    from models import db
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        row = _analysis_row(test_user, 'https://e.com/over-quota', now)
        db.session.add(row)
        db.session.commit()
        row_id = row.id
        fake = _FakeRedis()

        counts, analysed = _run_analysis_pass(fake, now, allowance=False)
        assert row_id not in analysed and counts['deferred'] >= 1
        # a skipped pass doesn't use up an attempt
        assert fake.get(pipeline_reconciler._ANALYSIS_ATTEMPTS_KEY.format(row_id)) is None

        assert row_id in _run_analysis_pass(fake, now + timedelta(minutes=5))[1]


def test_analysis_retries_are_capped_per_pass(app, test_user, monkeypatch):
    from models import db
    from services import pipeline_reconciler
    monkeypatch.setattr(pipeline_reconciler, 'ANALYSIS_BATCH_LIMIT', 2)
    now = datetime.utcnow()
    with app.app_context():
        db.session.add_all(_analysis_row(test_user, f'https://e.com/many-{i}', now) for i in range(5))
        db.session.commit()
        counts, analysed = _run_analysis_pass(_FakeRedis(), now)
    assert len(analysed) == 2 and counts['analysis_requeued'] == 2


def test_analyze_bookmark_task_runs_the_analysis():
    from services.bookmark_processing_service import analyze_bookmark_task
    with patch('services.background_analysis_service.analyze_content') as analyze:
        analyze_bookmark_task(bookmark_id=12, user_id=3)
    analyze.assert_called_once_with(12, 3)


def test_gemini_allowance_check_spends_nothing(monkeypatch):
    from services import multi_user_api_manager as m
    monkeypatch.setenv('GEMINI_API_KEY', 'system-key')
    manager = m.MultiUserAPIManager.__new__(m.MultiUserAPIManager)
    uses = {}
    client = MagicMock()
    client.get.side_effect = lambda key: uses.get(key)
    manager.redis = MagicMock(redis_client=client, connected=True)
    monkeypatch.setattr(manager, 'check_user_rate_limit', lambda user_id: {'can_make_request': True})
    monkeypatch.setattr(manager, 'get_user_api_key', lambda user_id, for_use=True: 'system-key')

    assert manager.has_gemini_allowance(5) is True
    client.incr.assert_not_called()
    uses[m._system_key_uses_key(5)] = str(m.SYSTEM_KEY_DAILY_LIMIT)
    assert manager.has_gemini_allowance(5) is False

    monkeypatch.setattr(manager, 'get_user_api_key', lambda user_id, for_use=True: 'own-key')
    assert manager.has_gemini_allowance(5) is True  # their own key isn't limited by the shared allowance
    monkeypatch.setattr(manager, 'check_user_rate_limit', lambda user_id: {'can_make_request': False})
    assert manager.has_gemini_allowance(5) is False


def _event_ids(app):
    from models import db, BookmarkEvent
    with app.app_context():
        # Only this test's rows: real pipeline events from other tests are persisted too.
        return {row.event_id for row in db.session.query(BookmarkEvent.event_id)
                .filter(BookmarkEvent.type == 'bookmark.pipeline.test')}


def test_old_bookmark_events_are_pruned_once_a_day(app, test_user, saved_bookmark, monkeypatch):
    from models import db, BookmarkEvent
    from services import pipeline_reconciler
    monkeypatch.setenv('BOOKMARK_EVENTS_RETENTION_DAYS', '30')
    now = datetime(2026, 10, 12, 3, 0, 0)
    ages = {'old-1': 400, 'old-2': 31, 'old-3': 30.01, 'new-1': 28.5, 'new-2': 1, 'new-3': 0}
    with app.app_context():
        db.session.add_all(BookmarkEvent(event_id=name, bookmark_id=saved_bookmark, user_id=test_user['id'],
                                         pipeline_run_id='run', type='bookmark.pipeline.test',
                                         created_at=now - timedelta(days=days))
                           for name, days in ages.items())
        db.session.commit()

    fake = _FakeRedis()
    with patch.object(pipeline_reconciler, '_redis', return_value=fake):
        with app.app_context():
            assert pipeline_reconciler.prune_bookmark_events(now, batch_size=2) == 3  # several batches
        assert _event_ids(app) == {'new-1', 'new-2', 'new-3'}

        # Later the same day nothing runs, even though another row has aged out by then.
        with app.app_context():
            db.session.add(BookmarkEvent(event_id='old-4', bookmark_id=saved_bookmark, user_id=test_user['id'],
                                         pipeline_run_id='run', type='bookmark.pipeline.test',
                                         created_at=now - timedelta(days=90)))
            db.session.commit()
            assert pipeline_reconciler.prune_bookmark_events(now + timedelta(hours=20)) is None
        assert 'old-4' in _event_ids(app)

        # The next day it runs again.
        with app.app_context():
            assert pipeline_reconciler.prune_bookmark_events(now + timedelta(days=1)) == 1
        assert _event_ids(app) == {'new-1', 'new-2', 'new-3'}


def test_event_retention_can_be_disabled(app, monkeypatch):
    from services import pipeline_reconciler
    monkeypatch.setenv('BOOKMARK_EVENTS_RETENTION_DAYS', '0')
    with patch.object(pipeline_reconciler, '_redis', return_value=_FakeRedis()), app.app_context():
        assert pipeline_reconciler.prune_bookmark_events() is None


def test_backpressure_defers_instead_of_dropping():
    from services.pipeline_orchestrator import PipelineOrchestrator
    queue = MagicMock()
    queue.__len__.return_value = 10_000
    with patch('services.pipeline_orchestrator.get_queue', return_value=queue), \
         patch('services.pipeline_orchestrator.enqueue_unique') as enqueue, \
         patch('services.pipeline_orchestrator.publish_pipeline_event'):
        assert PipelineOrchestrator().enqueue_embedding(1, 1) is False
    enqueue.assert_not_called()  # embedding_status stays PENDING for the reconciler


def _engine_with(robots_ok=True, rate_ok=True):
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    engine = ContentAcquisitionEngine()
    patches = [
        patch('scrapers.acquisition_engine.is_safe_url', return_value=True),
        patch('scrapers.source_adapters.fetch_from_source', return_value=None),
        patch.object(engine.robots_manager, 'can_fetch', return_value=robots_ok),
        patch.object(engine.rate_limiter, 'acquire', return_value=(rate_ok, 0.0 if rate_ok else 30.0)),
        patch.object(engine.fetchers['HTTP'], 'fetch'),
    ]
    return engine, patches


@contextmanager
def _busy_site():
    """A site that was read too often just now, and lets the next request through after 3.5 seconds."""
    html = f"<html><head><title>Post</title></head><body><article><p>{'Indexes trade space for time. ' * 60}</p></article></body></html>"
    page = RawFetchResult(url='https://example.com/a', final_url='https://example.com/a', http_status=200, headers={},
                          raw_content=html.encode(),
                          fetch_metadata=FetchMetadata(strategy='HTTP', attempts=1, http_status=200, redirected=False))
    with patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
         patch('scrapers.source_adapters.fetch_from_source', return_value=None), \
         patch('scrapers.robots_manager.RobotsManager.can_fetch', return_value=True), \
         patch('core.circuit_breaker.RedisCircuitBreaker.allow_request', return_value=True), \
         patch('scrapers.fetchers.http_fetcher.HTTPFetcher.fetch', return_value=page), \
         patch('scrapers.rate_limiter.DomainRateLimiter.acquire', side_effect=[(False, 3.5), (True, 0.0)]), \
         patch('scrapers.acquisition_engine.time.sleep') as sleep:
        yield sleep


def test_a_job_waits_for_its_turn_at_a_busy_site(app, test_user, saved_bookmark):
    """Turned away instead, most of an import of many links to one site stays unread for an hour."""
    from services.bookmark_processing_service import process_bookmark_content_task
    with _busy_site() as sleep, app.app_context(), \
         patch('services.pipeline_orchestrator.PipelineOrchestrator.request_embedding'):
        process_bookmark_content_task(saved_bookmark, 'https://example.com/a', test_user['id'])
    sleep.assert_called_once_with(3.5)
    bm = _bookmark(app, saved_bookmark)
    assert bm.scrape_status == 'SUCCESS' and 'Indexes trade space for time.' in bm.extracted_text


def test_a_preview_does_not_wait_at_a_busy_site():
    """Someone is looking at the save form, and a web worker is serving them."""
    from services.bookmark_processing_service import scrape_url_summary
    with _busy_site() as sleep:
        assert scrape_url_summary('https://example.com/a')['content'] == ''
    sleep.assert_not_called()


def test_waiting_as_long_as_the_limiter_says_is_enough():
    """The wait was rounded to the nearest hundredth, so half the time it ended just before there was room."""
    from scrapers.rate_limiter import DomainRateLimiter
    limiter = DomainRateLimiter(max_requests=5, window_seconds=10)
    limiter._redis = MagicMock()
    limiter._redis.pipeline.return_value.execute.return_value = [0, 5, [(b'oldest', 1000.0)], True]
    with patch('scrapers.rate_limiter.time.time', return_value=1003.496):
        allowed, wait = limiter.acquire('https://example.com/a')
    assert not allowed
    assert 6.504 <= wait < 6.52


@pytest.mark.parametrize('robots_ok,rate_ok,outcome,retryable', [
    (False, True, 'disallowed', False),
    (True, False, 'failed', True),
])
def test_robots_and_rate_limits_are_enforced_not_just_logged(robots_ok, rate_ok, outcome, retryable):
    engine, patches = _engine_with(robots_ok, rate_ok)
    for p in patches:
        p.start()
    try:
        doc = engine.acquire_and_normalize('https://example.com/page')
        fetch = engine.fetchers['HTTP'].fetch
        assert doc.outcome == outcome and doc.retryable is retryable
        fetch.assert_not_called()
    finally:
        for p in patches:
            p.stop()


def test_cached_robots_txt_disallow_is_still_enforced():
    # The shared Redis client returns bytes; parsing them used to raise and fail open.
    from scrapers.robots_manager import RobotsManager
    manager = RobotsManager()
    redis = MagicMock()
    redis.get.return_value = b'User-agent: *\nDisallow: /private/\n'
    manager._redis = redis
    with patch.object(manager, '_fetch_robots_txt') as fetch:
        assert manager.can_fetch('https://example.com/private/page') is False
        assert manager.can_fetch('https://example.com/public/page') is True
    fetch.assert_not_called()  # served from the cache


def test_robots_disallowed_bookmark_is_marked_and_still_embedded(app, test_user, saved_bookmark):
    from services.bookmark_processing_service import process_bookmark_content_task
    with patch('services.bookmark_processing_service.extract_article_content',
               return_value=_failed_doc(0, False, outcome='disallowed')), \
         patch('services.pipeline_orchestrator.PipelineOrchestrator.request_embedding') as request_embedding, \
         app.app_context():
        process_bookmark_content_task(saved_bookmark, 'https://example.com/a', test_user['id'])
    assert _bookmark(app, saved_bookmark).scrape_status == 'DISALLOWED'
    request_embedding.assert_called_once()


def test_embeddings_go_on_the_high_queue_not_behind_fetches():
    """On the default queue an embedding waited behind every fetch of a bulk import, so nothing
    imported was searchable until the whole import had been fetched."""
    from services.pipeline_orchestrator import PipelineOrchestrator
    queue = MagicMock()
    queue.__len__.return_value = 0
    with patch('services.pipeline_orchestrator.get_queue', return_value=queue) as get_queue, \
         patch('services.pipeline_orchestrator.enqueue_unique') as enqueue:
        assert PipelineOrchestrator().enqueue_embedding(1, 1) is True
    get_queue.assert_called_with('high')
    enqueue.assert_called_once()


def test_a_bookmark_waiting_in_a_long_queue_is_not_counted_as_failed(app, test_user):
    """The reconciler used to count every 5-minute pass as a failed try for each PENDING bookmark,
    even while its job was simply waiting its turn. A 200-bookmark import takes over half an hour,
    so the ones at the back were marked FAILED without ever being fetched."""
    from models import db, SavedContent
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        row = SavedContent(user_id=test_user['id'], url='https://e.com/queued', title='queued',
                           scrape_status='PENDING', saved_at=now - timedelta(hours=2))
        db.session.add(row)
        db.session.commit()
        row_id = row.id
        fake = _FakeRedis()
        for minutes in range(0, 60, 5):  # an hour of passes
            fake.data.pop(pipeline_reconciler._LOCK_KEY, None)
            with patch.object(pipeline_reconciler, '_redis', return_value=fake), \
                 patch('services.task_queue.is_job_active', return_value=True), \
                 patch('services.task_queue.enqueue_bookmark_processing') as enqueue_fetch:
                counts = pipeline_reconciler.reconcile(now + timedelta(minutes=minutes))
            enqueue_fetch.assert_not_called()
            assert counts['fetch_gave_up'] == 0 and counts['fetch_requeued'] == 0
        db.session.expire_all()
        assert db.session.get(SavedContent, row_id).scrape_status == 'PENDING'
        assert pipeline_reconciler._fetch_attempts(fake, row_id) == 0


def test_a_lost_job_is_still_retried(app, test_user):
    """The other half: with no job in any queue, stuck work is retried as before."""
    from models import db, SavedContent
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        row = SavedContent(user_id=test_user['id'], url='https://e.com/lost', title='lost',
                           scrape_status='PENDING', saved_at=now - timedelta(hours=2))
        db.session.add(row)
        db.session.commit()
        fake = _FakeRedis()
        with patch.object(pipeline_reconciler, '_redis', return_value=fake), \
             patch('services.task_queue.is_job_active', return_value=False), \
             patch('services.task_queue.enqueue_bookmark_processing', return_value=MagicMock()) as enqueue_fetch:
            counts = pipeline_reconciler.reconcile(now)
    enqueue_fetch.assert_called_once()
    assert counts['fetch_requeued'] == 1


def test_is_job_active_tells_waiting_from_finished():
    from rq.job import JobStatus
    from services import task_queue
    with patch.object(task_queue.Job, 'fetch') as fetch:
        for status, expected in [(JobStatus.QUEUED, True), (JobStatus.STARTED, True), (JobStatus.SCHEDULED, True),
                                 (JobStatus.FINISHED, False), (JobStatus.FAILED, False)]:
            fetch.return_value.get_status.return_value = status
            assert task_queue.is_job_active('bookmark_process_1', connection=MagicMock()) is expected
        fetch.side_effect = task_queue.NoSuchJobError()
        assert task_queue.is_job_active('bookmark_process_2', connection=MagicMock()) is False
        fetch.side_effect = ConnectionError('redis down')
        assert task_queue.is_job_active('bookmark_process_3', connection=MagicMock()) is False


class _CountingRedis(_FakeRedis):
    """Counts commands: on a metered Redis plan (Upstash free: 500,000 a month) every one is paid for."""
    def __init__(self):
        super().__init__()
        self.commands = 0

    def __getattribute__(self, name):
        value = super().__getattribute__(name)
        if name in ('set', 'get', 'mget', 'incr', 'expire', 'delete', 'zrangebyscore'):
            object.__setattr__(self, 'commands', object.__getattribute__(self, 'commands') + 1)
        return value


def test_an_idle_pass_over_a_big_backlog_costs_a_handful_of_redis_commands(app, test_user):
    """The reconciler asked Redis about every stuck bookmark on every pass, four commands each: with a
    backlog and the Gemini key out of quota that was over 100,000 commands a day, and Upstash's free plan
    allows 500,000 a month. A pass over 150 candidates that cannot be retried now must cost O(1) commands."""
    from models import db
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        rows = [_analysis_row(test_user, f'https://e.com/backlog-{i}', now,
                              analysis_status='FAILED' if i % 2 else 'PENDING') for i in range(150)]
        db.session.add_all(rows)
        db.session.commit()
        fake = _CountingRedis()
        # half have used every try; the other half are inside a backoff window
        for n, row in enumerate(rows):
            attempts = pipeline_reconciler.MAX_ANALYSIS_ATTEMPTS if n % 2 else 1
            fake.data[pipeline_reconciler._ANALYSIS_ATTEMPTS_KEY.format(row.id)] = str(attempts)
            fake.data[pipeline_reconciler._ANALYSIS_LAST_TRY_KEY.format(row.id)] = (now - timedelta(minutes=5)).isoformat()
        fake.commands = 0
        counts, analysed = _run_analysis_pass(fake, now)
    assert not analysed and counts['analysis_requeued'] == 0
    assert counts['analysis_gave_up'] == 75
    assert fake.commands <= 8, fake.commands    # the lock, a few reads: not one per bookmark


def test_a_fetch_inside_its_wait_is_decided_without_asking_redis_about_its_job(app, test_user):
    from models import db, SavedContent
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        rows = [SavedContent(user_id=test_user['id'], url=f'https://e.com/waiting-{i}', title='w',
                             scrape_status='FAILED_FETCH', saved_at=now - timedelta(days=1),
                             scraped_at=now - timedelta(minutes=5), embedding_status='SUCCESS') for i in range(40)]
        db.session.add_all(rows)
        db.session.commit()
        fake = _CountingRedis()
        with patch.object(pipeline_reconciler, '_redis', return_value=fake),              patch('services.task_queue.is_job_active') as active,              patch('services.task_queue.enqueue_bookmark_processing') as enqueue_fetch:
            pipeline_reconciler.reconcile(now)
    active.assert_not_called()
    enqueue_fetch.assert_not_called()
    assert fake.commands <= 8, fake.commands


def test_due_retries_go_back_on_their_queue_and_waiting_ones_stay():
    """RQ's scheduler (a Redis command pair every second) is replaced by this, run by the reconciler."""
    from services import pipeline_reconciler
    queue = MagicMock()
    registry = queue.scheduled_job_registry
    registry.get_jobs_to_schedule.return_value = ['job-a', 'job-b']
    job_a, job_b = MagicMock(), MagicMock()
    pipeline = MagicMock()
    connection = MagicMock()
    connection.pipeline.return_value.__enter__.return_value = pipeline
    with patch('rq.Queue', return_value=queue), patch('rq.job.Job.fetch_many', return_value=[job_a, job_b]):
        moved = pipeline_reconciler.move_due_retries(connection, queue_names=('default',))
    assert moved == 2
    assert queue._enqueue_job.call_count == 2
    assert [c.args[0] for c in registry.remove.call_args_list] == ['job-a', 'job-b']
    pipeline.execute.assert_called_once()

    registry.get_jobs_to_schedule.return_value = []
    queue._enqueue_job.reset_mock()
    with patch('rq.Queue', return_value=queue):
        assert pipeline_reconciler.move_due_retries(connection, queue_names=('default',)) == 0
    queue._enqueue_job.assert_not_called()


def test_an_embedding_that_keeps_failing_is_retried_less_and_less_often(app, test_user):
    """It was enqueued again on every pass, 288 times a day for each bookmark the model can't embed."""
    from models import db, SavedContent
    from services import pipeline_reconciler
    now = datetime.utcnow()
    with app.app_context():
        row = SavedContent(user_id=test_user['id'], url='https://e.com/unembeddable', title='u',
                           scrape_status='SUCCESS', embedding_status='FAILED',
                           saved_at=now - timedelta(hours=1), scraped_at=now - timedelta(hours=1))
        db.session.add(row)
        db.session.commit()
        row_id, fake, tried_at = row.id, _FakeRedis(), []
        with patch.object(pipeline_reconciler, '_redis', return_value=fake), \
             patch('services.task_queue.enqueue_bookmark_processing'), \
             patch('services.pipeline_orchestrator.PipelineOrchestrator.enqueue_embedding', return_value=True) as embed:
            for minutes in range(0, 3 * 24 * 60, 15):
                fake.data.pop(pipeline_reconciler._LOCK_KEY, None)
                embed.reset_mock()
                pipeline_reconciler.reconcile(now + timedelta(minutes=minutes))
                if any(call.args[0] == row_id for call in embed.call_args_list):
                    tried_at.append(minutes / 60)
    assert tried_at == [0, 0.5, 2.5, 10.5, 34.5, 58.5]


def test_waiting_rows_do_not_hide_due_work_behind_them(app, test_user, monkeypatch):
    from models import db, SavedContent
    from services import pipeline_reconciler
    now = datetime.utcnow()
    monkeypatch.setattr(pipeline_reconciler, 'BATCH_LIMIT', 3)
    with app.app_context():
        db.session.add_all([SavedContent(user_id=test_user['id'], url=f'https://e.com/wait-{i}', title='w',
                                         scrape_status='FAILED_FETCH', saved_at=now - timedelta(days=2),
                                         scraped_at=now - timedelta(minutes=20), embedding_status='SUCCESS')
                            for i in range(5)])
        due = SavedContent(user_id=test_user['id'], url='https://e.com/behind', title='b', scrape_status='PENDING',
                           saved_at=now - timedelta(hours=1), embedding_status='SUCCESS')
        db.session.add(due)
        db.session.commit()
        due_id = due.id
        with patch.object(pipeline_reconciler, '_redis', return_value=_FakeRedis()), \
             patch('services.task_queue.enqueue_bookmark_processing', return_value=MagicMock()) as enqueue_fetch:
            pipeline_reconciler.reconcile(now)
        assert due_id in {call.args[0] for call in enqueue_fetch.call_args_list}
