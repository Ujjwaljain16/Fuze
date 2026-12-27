"""Saved and imported pages wait in Postgres and are processed one user at a time, without a Redis job for each."""
import threading
import time
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import numpy as np
import pytest
from sqlalchemy import func

from models import SavedContent, User, db
from services import bookmark_processing_service as pipeline
from services import page_queue


@pytest.fixture(autouse=True)
def only_its_own_rows(app):
    with app.app_context():
        db.session.query(SavedContent).update({SavedContent.import_queued_at: None})
        db.session.commit()
        last = db.session.query(func.max(SavedContent.id)).scalar() or 0
    yield
    with app.app_context():     # the reconciler would pick these up in other tests
        db.session.query(SavedContent).filter(SavedContent.id > last).delete()
        db.session.commit()


def _user():
    tag = uuid.uuid4().hex[:10]
    user = User(username=tag, email=f'{tag}@example.com', password_hash='x')
    db.session.add(user)
    db.session.commit()
    return user.id


def _waiting(user_id, n, queued_at=None, queued_for=None):
    rows = [SavedContent(user_id=user_id, url=f'https://e.com/{uuid.uuid4().hex}', title=f'Page {i}',
                         import_queued_at=queued_at or datetime.utcnow(), queued_for=queued_for) for i in range(n)]
    db.session.add_all(rows)
    db.session.commit()
    return [r.id for r in rows]


def _read(url):
    return {'title': 'A page', 'content': f'Vectors live in Postgres. {url} ' * 20, 'quality_score': 8}


def _run(app, limit):
    return page_queue.run(app, threading.Event(), limit=limit)


def test_an_import_waits_in_the_database_and_queues_no_redis_job(app, client, auth_headers):
    with patch('services.task_queue.enqueue_unique') as job, patch('blueprints.bookmarks.enqueue_bookmarks_bulk') as bulk:
        response = client.post('/api/bookmarks/import', headers=auth_headers, json=[
            {'url': f'https://e.com/{uuid.uuid4().hex}', 'title': 'Imported'} for _ in range(3)])
    assert response.json['added'] == 3
    job.assert_not_called()
    bulk.assert_not_called()
    with app.app_context():
        assert db.session.query(SavedContent).filter(SavedContent.import_queued_at.isnot(None)).count() == 3


def test_waiting_users_take_turns(app):
    """Someone importing two bookmarks does not wait for someone else's thousand."""
    with app.app_context():
        big, small = _user(), _user()
        first = _waiting(big, 5)
        second = _waiting(small, 2)
    seen = []
    with patch.object(page_queue, 'process', side_effect=lambda bookmark: seen.append(bookmark.id)):
        assert _run(app, limit=7) == 7
    assert seen == [first[0], second[0], first[1], second[1], *first[2:]]


def test_an_imported_bookmark_is_fetched_and_searchable_without_any_job(app):
    with app.app_context():
        [bookmark_id] = _waiting(_user(), 1)
    with patch.object(pipeline, 'extract_article_content', side_effect=_read), \
         patch.object(pipeline, 'get_embedding', return_value=np.ones(384, dtype=np.float32)), \
         patch('services.hybrid_search.get_embeddings_batch', side_effect=lambda texts: np.ones((len(texts), 384))), \
         patch('services.pipeline_orchestrator.get_queue') as embedding_queue, \
         patch('services.task_queue.get_queue') as any_queue:
        _run(app, limit=1)
    embedding_queue.assert_not_called()
    any_queue.assert_not_called()
    with app.app_context():
        bookmark = db.session.get(SavedContent, bookmark_id)
        assert (bookmark.scrape_status, bookmark.embedding_status) == ('SUCCESS', 'SUCCESS')
        assert bookmark.analysis_status == 'PENDING'     # the reconciler describes it, at the user's daily pace
        assert bookmark.import_queued_at is None


def test_a_page_that_breaks_does_not_stop_the_others(app):
    with app.app_context():
        user_id = _user()
        broken, fine = _waiting(user_id, 2)
        broken_url = db.session.get(SavedContent, broken).url

    def read(url):
        if url == broken_url:
            raise RuntimeError('parser crashed')
        return _read(url)

    with patch.object(pipeline, 'extract_article_content', side_effect=read), \
         patch.object(pipeline, 'generate_embedding_task') as embed:
        assert _run(app, limit=2) == 2
    embed.assert_called_once_with(fine, user_id)
    with app.app_context():
        # Not FAILED, which nothing tries again: the error was ours, not the page's.
        assert db.session.get(SavedContent, broken).scrape_status == 'FAILED_FETCH'


def test_a_retryable_failure_is_left_to_the_reconciler(app):
    with app.app_context():
        user_id = _user()
        [bookmark_id] = _waiting(user_id, 1)

    def give_up(bookmark_id, url, user_id):
        pipeline.PipelineOrchestrator().request_embedding(bookmark_id, user_id)   # by its title
        raise pipeline.TransientFetchError('HTTP 503')

    with patch.object(pipeline, 'process_bookmark_content_task', side_effect=give_up), \
         patch.object(pipeline, 'generate_embedding_task') as embed:
        _run(app, limit=1)
    embed.assert_called_once_with(bookmark_id, user_id)


def _state(app, bookmark_id):
    with app.app_context():
        b = db.session.get(SavedContent, bookmark_id)
        return b.import_queued_at is not None, b.queued_for


def test_a_saved_page_waits_in_the_database_and_queues_no_redis_job(app, client, auth_headers):
    with patch('services.task_queue.enqueue_unique') as job:
        saved = client.post('/api/bookmarks', headers=auth_headers, json={'url': f'https://e.com/{uuid.uuid4().hex}'})
    assert saved.status_code == 201
    job.assert_not_called()
    assert _state(app, saved.json['bookmark']['id']) == (True, 'fetch')


def test_a_changed_note_is_indexed_without_fetching_the_page_again(app, client, auth_headers, test_user):
    """The stored text may be what the extension captured behind a login, which a fetch would replace."""
    with app.app_context():
        [bookmark_id] = _waiting(test_user['id'], 1)
        db.session.query(SavedContent).filter_by(id=bookmark_id).update({SavedContent.import_queued_at: None})
        db.session.commit()
        page_queue.add(bookmark_id, page_queue.INDEX)
    with patch.object(pipeline, 'process_bookmark_content_task') as fetch, \
         patch.object(pipeline, 'generate_embedding_task') as embed:
        _run(app, limit=1)
    fetch.assert_not_called()
    embed.assert_called_once_with(bookmark_id, test_user['id'])


def test_a_note_on_a_page_that_waits_to_be_fetched_does_not_cancel_the_fetch(app):
    with app.app_context():
        user_id = _user()
        [imported] = _waiting(user_id, 1)
        [saved] = _waiting(user_id, 1, queued_for='fetch')
        for bookmark_id in (imported, saved):
            assert page_queue.add(bookmark_id, page_queue.INDEX)
    assert _state(app, imported) == _state(app, saved) == (True, 'fetch')


def test_a_saved_page_goes_before_everyones_imports(app):
    with app.app_context():
        importer, saver = _user(), _user()
        imported = _waiting(importer, 3)
        own = _waiting(importer, 1, queued_for='fetch')
        saved = _waiting(saver, 1, queued_for='index')
    seen = []
    with patch.object(page_queue, 'process', side_effect=lambda bookmark: seen.append(bookmark.id)):
        _run(app, limit=5)
    assert seen == [*own, *saved, *imported]


def test_a_saved_page_is_described_next_and_costs_no_redis_job(app):
    with app.app_context():
        [bookmark_id] = _waiting(_user(), 1, queued_for='fetch')
    with patch.object(pipeline, 'extract_article_content', side_effect=_read), \
         patch.object(pipeline, 'get_embedding', return_value=np.ones(384, dtype=np.float32)), \
         patch('services.hybrid_search.get_embeddings_batch', side_effect=lambda texts: np.ones((len(texts), 384))), \
         patch('services.task_queue.enqueue_unique') as job:
        _run(app, limit=1)
    job.assert_not_called()
    assert _state(app, bookmark_id) == (True, 'describe')


def _describe(app, until, **patched):
    """Run the description thread until `until` descriptions were asked for; returns (bookmark, user) in order."""
    stop, asked = threading.Event(), []

    def analyze(bookmark_id, user_id):
        asked.append((bookmark_id, user_id))
        if len(asked) >= until:
            stop.set()
        if patched.get('fail'):
            raise RuntimeError('Gemini said something odd')
    with patch.object(pipeline, 'analyze_bookmark_task', side_effect=analyze), patch.object(page_queue, 'IDLE_SECONDS', .05):
        thread = threading.Thread(target=page_queue.describe, args=(app, stop))
        thread.start()
        thread.join(20)
        stop.set()
    return asked


def test_descriptions_take_turns_between_users_and_leave_pages_alone(app):
    with app.app_context():
        a, b = sorted((_user(), _user()))
        many, one = _waiting(a, 3, queued_for='describe'), _waiting(b, 1, queued_for='describe')
        [page] = _waiting(a, 1, queued_for='fetch')
    assert _describe(app, until=4) == [(many[0], a), (one[0], b), (many[1], a), (many[2], a)]
    assert _state(app, page) == (True, 'fetch')
    with app.app_context():
        assert db.session.get(SavedContent, many[0]).scraped_at is None    # it says when the page was read
        assert page_queue.claim_next().id == page
        assert page_queue.claim_next() is None


def test_a_description_that_breaks_does_not_stop_the_others(app):
    with app.app_context():
        _waiting(_user(), 2, queued_for='describe')
    assert len(_describe(app, until=2, fail=True)) == 2


def test_the_page_worker_does_not_read_a_page_that_only_waits_for_its_description(app):
    with app.app_context():
        _waiting(_user(), 1, queued_for='describe')
        assert page_queue.claim_next() is None


@pytest.mark.parametrize('waits_for, then', [(None, None), ('fetch', 'fetch'), ('index', 'index')])
def test_a_description_does_not_replace_reading_or_indexing(app, waits_for, then):
    """Both end in a description of their own, made from the newer text."""
    with app.app_context():
        [bookmark_id] = _waiting(_user(), 1, queued_for=waits_for)
        page_queue.add_description(bookmark_id)
    assert _state(app, bookmark_id) == (True, then)


def test_a_new_note_is_indexed_although_the_old_one_waits_for_its_description(app):
    with app.app_context():
        [bookmark_id] = _waiting(_user(), 1, queued_for='describe')
        page_queue.add(bookmark_id, page_queue.INDEX)
    assert _state(app, bookmark_id) == (True, 'index')


def test_a_saved_page_that_may_work_soon_is_retried_by_rq(app):
    with app.app_context():
        user_id = _user()
        [bookmark_id] = _waiting(user_id, 1, queued_for='fetch')
        url = db.session.get(SavedContent, bookmark_id).url
    with patch.object(pipeline, 'process_bookmark_content_task', side_effect=pipeline.TransientFetchError('HTTP 503')), \
         patch('services.task_queue.enqueue_bookmark_processing') as retry:
        _run(app, limit=1)
    retry.assert_called_once_with(bookmark_id, url, user_id)


def test_a_page_goes_through_rq_when_the_database_queue_fails():
    """As on a worker that runs new code before the migration."""
    from services import task_queue
    with patch('services.page_queue.add', return_value=False), \
         patch('services.task_queue.is_rq_available', return_value=True), \
         patch('services.task_queue.enqueue_bookmark_processing') as rq:
        assert task_queue.process_bookmark_content_async(1, 'https://e.com/a', 1)
    rq.assert_called_once()


def test_a_save_wakes_the_sleeping_worker(app):
    if db.engine.dialect.name != 'postgresql':
        pytest.skip('needs Postgres (run with TEST_DATABASE_URL=postgresql://...localhost...)')
    with app.app_context():
        [bookmark_id] = _waiting(_user(), 1, queued_for='index')
        page_queue.claim_next()
        bell, stop = page_queue._Bell(), threading.Event()
        try:
            bell.wait(stop)                                       # starts listening
            page_queue.add(bookmark_id, page_queue.FETCH)
            started = time.monotonic()
            bell.wait(stop)
            assert time.monotonic() - started < page_queue.IDLE_SECONDS / 2
        finally:
            bell.close()


def test_outside_the_page_worker_nothing_is_embedded_inline():
    assert not page_queue.importing()
    assert page_queue.embed_after_fetch() is False


@pytest.mark.parametrize('queued_for, queued_ago, being_read_ago, requeued', [
    (None, timedelta(hours=2), None, False),                # an import waiting its turn
    (None, timedelta(days=2), None, True),                  # nobody is taking pages on this host
    ('fetch', timedelta(minutes=30), None, False),          # a busy hour is not a dead worker
    ('fetch', timedelta(hours=2), None, True),              # a single save never waits this long
    (None, None, timedelta(minutes=1), False),              # the page worker is reading it now
    (None, None, timedelta(hours=1), True),                 # the page worker died while reading it
])
def test_the_reconciler_only_takes_over_lost_pages(app, queued_for, queued_ago, being_read_ago, requeued):
    from services.pipeline_reconciler import _ATTEMPTS_KEY, _LOCK_KEY, _redis, reconcile
    now = datetime.utcnow()
    with app.app_context():
        [bookmark_id] = _waiting(_user(), 1, queued_for=queued_for)
        db.session.query(SavedContent).filter_by(id=bookmark_id).update({
            SavedContent.saved_at: now - timedelta(days=3),
            SavedContent.import_queued_at: queued_ago and now - queued_ago,
            SavedContent.scraped_at: being_read_ago and now - being_read_ago})
        db.session.commit()
        _redis().delete(_LOCK_KEY, _ATTEMPTS_KEY.format(bookmark_id))
        with patch('services.task_queue.enqueue_bookmark_processing') as enqueue:
            reconcile(now)
        # Still queued here too, it would be read twice, and go in front of newer saves.
        if requeued:
            assert db.session.query(SavedContent.import_queued_at).filter_by(id=bookmark_id).scalar() is None
    assert (bookmark_id in [call.args[0] for call in enqueue.call_args_list]) is requeued


def test_a_full_library_refuses_new_bookmarks_but_still_updates_saved_ones(client, auth_headers):
    url = f'https://e.com/{uuid.uuid4().hex}'
    with patch('services.bookmark_service.MAX_BOOKMARKS_PER_USER', 2), \
         patch('services.task_queue.process_bookmark_content_async'):
        assert client.post('/api/bookmarks', headers=auth_headers, json={'url': url}).status_code == 201
        imported = client.post('/api/bookmarks/import', headers=auth_headers, json=[
            {'url': f'https://e.com/{uuid.uuid4().hex}', 'title': 'x'} for _ in range(3)]).json
        assert (imported['added'], imported['skip_reasons']) == (1, {'library_full': 2})
        refused = client.post('/api/bookmarks', headers=auth_headers, json={'url': 'https://e.com/one-too-many'})
        assert refused.status_code == 409 and 'Delete some' in refused.get_data(as_text=True)
        assert client.post('/api/bookmarks', headers=auth_headers, json={'url': url, 'title': 'New'}).status_code == 200


def test_a_full_database_refuses_new_bookmarks(client, auth_headers):
    saved = f'https://e.com/{uuid.uuid4().hex}'
    with patch('services.task_queue.process_bookmark_content_async'):
        assert client.post('/api/bookmarks', headers=auth_headers, json={'url': saved}).status_code == 201
        with patch('services.bookmark_service.BookmarkService.storage_left', return_value=1):
            imported = client.post('/api/bookmarks/import', headers=auth_headers, json=[
                {'url': f'https://e.com/{uuid.uuid4().hex}', 'title': 'x'} for _ in range(3)]).json
        assert (imported['added'], imported['skip_reasons']) == (1, {'storage_full': 2})
        with patch('services.bookmark_service.BookmarkService.storage_left', return_value=0):
            refused = client.post('/api/bookmarks', headers=auth_headers, json={'url': 'https://e.com/no-room'})
            assert refused.status_code == 507 and 'run out of room' in refused.get_data(as_text=True)
            assert client.post('/api/bookmarks', headers=auth_headers, json={'url': saved}).status_code == 200


def test_storage_left_counts_pages_nobody_has_read_yet(app):
    from services.bookmark_service import BYTES_PER_BOOKMARK, BookmarkService
    from uow.unit_of_work import UnitOfWork
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('SQLite has no size limit')
        size = db.session.execute(db.text('SELECT pg_database_size(current_database())')).scalar()
        stop_at = size + 10 * BYTES_PER_BOOKMARK + 200 * 1024
        with UnitOfWork() as uow:
            before = BookmarkService(uow).storage_left(stop_at)
        _waiting(_user(), 4)
        with UnitOfWork() as uow:
            assert BookmarkService(uow).storage_left(stop_at) <= before - 4
            assert BookmarkService(uow).storage_left(size) == 0


@pytest.mark.parametrize('path, field', [('/api/bookmarks', 'description'), ('/api/bookmarks/quick-save', 'description')])
def test_a_note_has_a_length_limit(client, auth_headers, path, field):
    answer = client.post(path, headers=auth_headers, json={'url': 'https://e.com/long-note', field: 'x' * 10_001})
    assert answer.status_code == 400
