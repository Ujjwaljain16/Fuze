"""Instagram read by a worker on another host, for when this one can't reach it; and previews that ask it nothing."""
import os
import subprocess
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from services import task_queue
from tests.test_instagram import URL, add_bookmark, answer, embed_page, fetch, media  # noqa: F401  (fetch is a fixture)

PAGE = 'https://example.com/a'
SHARE_LINK = 'https://www.instagram.com/share/reel/BAJ1abcdEFg/'
APP_LINK = 'https://www.instagram.com/share/I8z3lD3S4'


@pytest.fixture
def queues():
    """Every queue that was opened, by name."""
    opened = {}
    with patch('services.task_queue.get_redis_connection', return_value=MagicMock()), \
            patch('services.task_queue.Queue', side_effect=lambda name, connection: opened.setdefault(name, MagicMock())) as cls:
        cls.prepare_data = lambda task, args, **options: args
        yield opened


@pytest.mark.parametrize('setting,url,queue', [
    (None, URL, 'default'), ('false', URL, 'default'), ('true', URL, 'instagram'), ('true', SHARE_LINK, 'instagram'),
    ('true', APP_LINK, 'instagram'), ('true', 'https://www.instagram.com/share/', 'default'),
    ('true', PAGE, 'default'), ('true', 'https://www.instagram.com/someone/', 'default'),
    ('true', 'https://huggingface.co/BAAI/bge-small-en-v1.5', 'instagram'), ('true', 'https://hf.co/papers/2310.06825', 'instagram'),
    ('false', 'https://huggingface.co/blog/open-r1', 'default'), ('true', 'https://discuss.huggingface.co/latest', 'default'),
    ('true', 'https://huggingface.co.example.com/a', 'default'),
    ('true', 'https://t.me/durov/342', 'instagram'), ('false', 'https://t.me/durov/342', 'default'),
    ('true', 'https://youtu.be/dQw4w9WgXcQ', 'instagram'), ('true', 'https://www.youtube.com/@someone', 'instagram'),
    ('false', 'https://www.youtube.com/shorts/dQw4w9WgXcQ', 'default'), ('true', 'https://notyoutube.com/watch', 'default'),
])
def test_only_pages_this_host_cannot_reach_go_to_the_other_worker_and_only_when_there_is_one(monkeypatch, queues, setting, url, queue):
    monkeypatch.delenv('INSTAGRAM_OWN_WORKER', raising=False)
    if setting:
        monkeypatch.setenv('INSTAGRAM_OWN_WORKER', setting)
    with patch('services.task_queue.enqueue_unique') as enqueue:
        task_queue.enqueue_bookmark_processing(1, url, 7)
    assert enqueue.call_args.args[0] is queues[queue] and list(queues) == [queue]


def test_an_import_is_split_between_the_workers(monkeypatch, queues):
    monkeypatch.setenv('INSTAGRAM_OWN_WORKER', 'true')
    assert task_queue.enqueue_bookmarks_bulk([(1, PAGE, 7), (2, URL, 7), (3, PAGE, 7)]) == 3
    sent = {name: [job[0] for job in queue.enqueue_many.call_args.args[0]] for name, queue in queues.items()}
    assert sent == {'default': [1, 3], 'instagram': [2]}


def test_an_added_video_stays_on_the_host_that_has_the_file(monkeypatch, queues):
    monkeypatch.setenv('INSTAGRAM_OWN_WORKER', 'true')
    task_queue.enqueue_uploaded_video(1, 7, '/tmp/fuze_video_x')
    assert list(queues) == ['default']


@pytest.mark.parametrize('setting,queue', [('false', 'default'), ('true', 'instagram')])
def test_a_video_is_tried_again_by_the_worker_that_reaches_instagram(app, test_user, monkeypatch, setting, queue):
    from services import pipeline_reconciler as pr
    from tests.test_video_reader import waiting_reel
    monkeypatch.setenv('INSTAGRAM_OWN_WORKER', setting)
    waiting_reel(app, test_user['id'], 'unavailable', tries=1, hours_ago=2)
    with app.app_context(), patch.object(pr, '_redis') as redis, patch.object(pr, 'move_due_retries', return_value=0), \
            patch('services.task_queue.get_queue', side_effect=lambda name='default': name), \
            patch('services.task_queue.is_job_active', return_value=False), \
            patch('services.task_queue.enqueue_unique') as enqueue, patch.object(pr, '_retry_analyses'), \
            patch('services.multi_user_api_manager.has_gemini_allowance', return_value=True):
        redis.return_value.mget.side_effect = lambda keys: [None] * len(keys)
        pr.reconcile()
    assert [c.args[0] for c in enqueue.call_args_list] == [queue]


def test_retries_of_the_other_worker_are_moved_too():
    import inspect
    from services.pipeline_reconciler import move_due_retries
    assert task_queue.INSTAGRAM_QUEUE in inspect.signature(move_due_retries).parameters['queue_names'].default


@pytest.mark.parametrize('queue,loads_model', [('instagram', False), ('high', True)])
def test_the_instagram_worker_needs_no_embedding_model(queue, loads_model):
    import worker
    with patch('worker.build_worker'), patch('services.task_queue.get_queue_connection'), patch('worker.os.register_at_fork', create=True), \
            patch('core.sentry_setup.init_sentry'), patch('run_production.create_app'), \
            patch('utils.embedding_utils.get_embedding_model') as load:
        worker.run_single_worker(MagicMock(queue=queue, burst=False))
    assert queue in worker.ALLOWED_QUEUES and load.called is loads_model


@pytest.mark.parametrize('queue,starts', [('default', True), ('high', False), ('instagram', False)])
def test_the_default_worker_starts_the_reconciler(queue, starts):
    """Without it nothing retries a lost page and no delayed job ever runs again."""
    import worker
    with patch('worker.build_worker'), patch('services.task_queue.get_queue_connection'), patch('worker.os.register_at_fork', create=True), \
            patch('core.sentry_setup.init_sentry'), patch('run_production.create_app') as create_app, \
            patch('utils.embedding_utils.get_embedding_model'), patch('threading.Thread') as thread, \
            patch('services.pipeline_reconciler.run_forever') as run_forever:
        worker.run_single_worker(MagicMock(queue=queue, burst=False))
    started = [c.kwargs for c in thread.call_args_list if c.kwargs.get('target') is run_forever]
    assert [c['args'] for c in started] == ([(create_app.return_value,)] if starts else [])
    assert thread.return_value.start.called is starts


@pytest.mark.parametrize('url', [URL, SHARE_LINK, APP_LINK])
def test_a_preview_does_not_ask_instagram(client, auth_headers, url):
    with patch('blueprints.bookmarks.scrape_url_summary') as scrape:
        response = client.post('/api/bookmarks/extract-url', json={'url': url}, headers=auth_headers)
    scrape.assert_not_called()
    assert response.status_code == 200 and response.json['title'] == '' and response.json['success'] is False


def test_a_page_that_cannot_be_read_has_no_title_to_offer(client, auth_headers):
    with patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
            patch('scrapers.fetchers.http_fetcher.safe_get', side_effect=ConnectionError('reset')):
        response = client.post('/api/bookmarks/extract-url', json={'url': PAGE}, headers=auth_headers)
    assert response.json['title'] == 'Untitled'


def test_a_caption_and_a_video_stored_at_the_same_time_are_both_kept(app, test_user, fetch):  # noqa: F811
    """The caption is stored by one worker and the video its owner added by another."""
    from models import SavedContent, db
    from services.bookmark_processing_service import process_bookmark_content_task
    from services.video_reader import with_video
    from tests.test_video_reader import SPOKEN
    with app.app_context():
        if db.engine.dialect.name != 'postgresql':
            pytest.skip('needs Postgres (run with TEST_DATABASE_URL=postgresql://...localhost...)')
        engine = db.engine
    fetch.return_value = answer(text=embed_page(media()))
    bookmark_id = add_bookmark(app, test_user['id'], scrape_status='PENDING')

    def store_caption():
        with app.app_context():
            process_bookmark_content_task(bookmark_id, URL, test_user['id'])

    table = SavedContent.__table__
    with patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
            patch('services.bookmark_processing_service.PipelineOrchestrator'):
        with engine.connect() as other, other.begin():
            other.execute(table.update().where(table.c.id == bookmark_id).values(extracted_text=with_video(None, SPOKEN)))
            job = threading.Thread(target=store_caption)
            job.start()
            time.sleep(2)  # the job reaches the row while it is being written
            assert job.is_alive()
        job.join(20)
    with app.app_context():
        text = db.session.get(SavedContent, bookmark_id).extracted_text
    assert 'Bridge, host and overlay' in text and 'Said in the video: Use git switch' in text


def test_a_process_that_embeds_nothing_does_not_load_the_model_library():
    """It takes about 350 MB, and the host of the Instagram worker has 512 MB."""
    code = ("import sys, run_production, services.bookmark_processing_service, services.pipeline_reconciler;"
            "sys.exit(' '.join({'torch', 'sentence_transformers'} & set(sys.modules)) or 0)")
    nowhere = {'DATABASE_URL': 'postgresql://x:x@127.0.0.1:1/x', 'REDIS_URL': 'redis://127.0.0.1:1/0', 'SENTRY_DSN': ''}
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    run = subprocess.run([sys.executable, '-c', code], cwd=backend, env={**os.environ, **nowhere},
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr[-500:]
