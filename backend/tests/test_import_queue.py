"""Bulk imports wait in Postgres and are processed one user at a time, without a Redis job per bookmark."""
import threading
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import numpy as np
import pytest
from sqlalchemy import func

from models import SavedContent, User, db
from services import bookmark_processing_service as pipeline
from services import import_queue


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


def _waiting(user_id, n, queued_at=None):
    rows = [SavedContent(user_id=user_id, url=f'https://e.com/{uuid.uuid4().hex}', title=f'Page {i}',
                         import_queued_at=queued_at or datetime.utcnow()) for i in range(n)]
    db.session.add_all(rows)
    db.session.commit()
    return [r.id for r in rows]


def _read(url):
    return {'title': 'A page', 'content': f'Vectors live in Postgres. {url} ' * 20, 'quality_score': 8}


def _run(app, limit):
    return import_queue.run(app, threading.Event(), limit=limit)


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
    with patch.object(import_queue, 'process', side_effect=lambda bookmark: seen.append(bookmark.id)):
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
        assert db.session.get(SavedContent, broken).scrape_status == 'FAILED'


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


def test_outside_the_import_worker_an_embedding_is_still_a_job():
    assert not import_queue.importing()
    assert import_queue.embed_after_fetch(1) is False


@pytest.mark.parametrize('queued_ago, being_read_ago, requeued', [
    (timedelta(hours=2), None, False),                      # waiting its turn
    (timedelta(days=2), None, True),                        # nobody is taking imports on this host
    (None, timedelta(minutes=1), False),                    # the import worker is reading it now
    (None, timedelta(hours=1), True),                       # the import worker died while reading it
])
def test_the_reconciler_only_takes_over_lost_imports(app, queued_ago, being_read_ago, requeued):
    from services.pipeline_reconciler import _ATTEMPTS_KEY, _LOCK_KEY, _redis, reconcile
    now = datetime.utcnow()
    with app.app_context():
        [bookmark_id] = _waiting(_user(), 1)
        db.session.query(SavedContent).filter_by(id=bookmark_id).update({
            SavedContent.saved_at: now - timedelta(days=3),
            SavedContent.import_queued_at: queued_ago and now - queued_ago,
            SavedContent.scraped_at: being_read_ago and now - being_read_ago})
        db.session.commit()
        _redis().delete(_LOCK_KEY, _ATTEMPTS_KEY.format(bookmark_id))
        with patch('services.task_queue.enqueue_bookmark_processing') as enqueue:
            reconcile(now)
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
