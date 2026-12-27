"""What a YouTube video says and shows: asking Gemini by its address, what is stored, and trying again."""
import json
from unittest.mock import MagicMock, patch

import pytest

from services.video_reader import MAX_NOTES, VideoContent, read_youtube_video, retry_due, video_part, with_video
from tests.test_instagram import add_bookmark
from tests.test_video_reader import ANSWER, gemini, reconcile, waiting_reel  # noqa: F401  (gemini is a fixture)

ID = 'dQw4w9WgXcQ'
URL = f'https://www.youtube.com/watch?v={ID}'
PAGE = ('<html><head><meta name="description" content="Git for beginners.">'
        '<meta itemprop="duration" content="PT{}"></head></html>')
NOTES = {'notes': [{'at': '0:00', 'note': 'Introduces git switch.'}, {'at': '1:02:03', 'note': 'Recovers work with git reflog.'}],
         'on_screen_text': ['git reflog'], 'shows': 'A terminal.'}
NOTED = "Fuze's notes on the video: 0:00 Introduces git switch.\n1:02:03 Recovers work with git reflog."


@pytest.fixture
def ask(gemini):  # noqa: F811
    """The model's answer about an address, with a key available; `.analyzer` is the analyzer."""
    asked = gemini.analyzer.generate_json_from_youtube
    asked.return_value, asked.analyzer, asked.record = NOTES, gemini.analyzer, gemini.record
    return asked


@pytest.fixture
def youtube():
    """YouTube's answers; set `.length` to the video's."""
    import scrapers.source_adapters as sa

    def get(url, params=None, accept=None):
        if url.endswith('/oembed'):
            return MagicMock(json=lambda: {'title': 'Git in an hour', 'author_name': 'Ana'})
        return MagicMock(text=PAGE.format(site.length))
    with patch.object(sa, '_get', side_effect=get) as site, \
            patch('scrapers.robots_manager.RobotsManager.can_fetch', return_value=True), \
            patch('scrapers.acquisition_engine.is_safe_url', return_value=True):
        site.length = '1H2M30S'
        yield site


def process(app, bookmark_id, user_id, url=URL, **options):
    from models import BookmarkMetadata, SavedContent, db
    from services.bookmark_processing_service import process_bookmark_content_task
    with app.app_context(), patch('services.bookmark_processing_service.PipelineOrchestrator') as orchestrator:
        process_bookmark_content_task(bookmark_id, url, user_id, **options)
        assert orchestrator.return_value.handle_event.call_count == 1
        db.session.expire_all()
        row = db.session.get(SavedContent, bookmark_id)
        return row.extracted_text, row.scrape_status, db.session.get(BookmarkMetadata, bookmark_id).jsonb_payload


def new_bookmark(app, user_id, **fields):
    return add_bookmark(app, user_id, **{'url': URL, 'scrape_status': 'PENDING', 'embedding_status': 'PENDING',
                                         'analysis_status': 'PENDING', **fields})


# ---------------------------------------------------------------- asking Gemini

def test_a_long_video_becomes_notes_from_start_to_end(ask):
    video, outcome = read_youtube_video(ID, 3588, 7)
    assert outcome == 'ok' and video.as_text().startswith(NOTED)
    prompt, url, fps = ask.call_args.args
    assert url == URL and '59:48 long' in prompt and ': 0:00, 2:03, 4:07,' in prompt and '55:40, 57:44.' in prompt and fps == 0.2
    assert ask.analyzer.max_retries == 0
    ask.record.assert_called_once_with(7)
    read_youtube_video(ID, 2 * 3600, 7)
    assert '2:00:00 long' in ask.call_args.args[0] and '57:00, 1:00:00, 1:03:00' in ask.call_args.args[0]


def test_a_short_is_read_word_for_word(ask):
    ask.return_value = ANSWER
    video, outcome = read_youtube_video(ID, 45, 7)
    assert outcome == 'ok' and video.speech == ANSWER['speech'] and video.notes == []
    assert ask.call_count == 1 and 'word for word' in ask.call_args.args[0]


def test_a_short_gemini_will_not_copy_becomes_notes(ask):
    ask.side_effect, ask.analyzer.last_failure = [None, NOTES], 'failed'
    video, outcome = read_youtube_video(ID, 45, 7)
    assert outcome == 'ok' and len(video.notes) == 2 and ask.call_count == 2


def test_a_short_is_not_asked_about_twice_when_quota_is_gone(ask):
    ask.return_value, ask.analyzer.last_failure = None, 'quota'
    assert read_youtube_video(ID, 45, 7) == (None, 'quota') and ask.call_count == 1


def test_a_video_of_unknown_length_is_read_sparingly_and_a_very_long_one_not_at_all(ask):
    assert read_youtube_video(ID, None, 7)[1] == 'ok' and ask.call_args.args[2] == 0.2
    ask.reset_mock()
    assert read_youtube_video(ID, 3 * 3600 + 1, 7) == (None, 'too_long')
    ask.assert_not_called()


@pytest.mark.parametrize('notes,kept', [
    ([{'at': 'soon', 'note': 'x'}], ['x']), ([{'note': ' a \x00 b '}], ['a b']), ([{'at': '0:01'}, 'x', None], []), ('text', []),
    ([{'at': '0:01', 'note': 'n'}] * (MAX_NOTES + 5), ['0:01 n'] * MAX_NOTES),
])
def test_notes_in_an_unexpected_shape(ask, notes, kept):
    ask.return_value = {'notes': notes, 'shows': 'A terminal.'}
    assert read_youtube_video(ID, 600, 7)[0].notes == kept


@pytest.mark.parametrize('code,message,failure', [
    (403, 'The caller does not have permission', 'not_public'), (403, 'Your API key was reported as leaked.', 'key_rejected'),
    (400, 'API key not valid.', 'key_rejected'), (429, 'RESOURCE_EXHAUSTED', 'quota'),
])
def test_a_private_video_does_not_look_like_a_refused_key(code, message, failure):
    from google.genai import errors
    from utils import gemini_utils
    with patch('utils.gemini_utils.genai.Client') as client, patch('utils.gemini_utils.gemini_circuit_breaker'), \
            patch('core.gemini_quota.mark_exhausted'):
        client.return_value.models.generate_content.side_effect = errors.ClientError(
            code, {'error': {'code': code, 'message': message}})
        analyzer = gemini_utils.GeminiAnalyzer(api_key='k', provider='gemini')
        assert analyzer.generate_json_from_youtube('p', URL, 0.2) is None
        video = client.return_value.models.generate_content.call_args.kwargs['contents'][0]
    assert analyzer.last_failure == failure
    assert video.file_data.file_uri == URL and video.video_metadata.fps == 0.2
    assert retry_due({'video_read': 'not_public'}, None) is False


def test_the_notes_are_found_again_in_the_text():
    text = with_video('Git for beginners.', VideoContent(notes=['0:00 One.', '0:30 Two.']))
    assert video_part(text) and with_video(text, VideoContent(notes=['0:00 New.'])) == \
        "Git for beginners.\n\nFuze's notes on the video: 0:00 New."


# ---------------------------------------------------------------- the job

def test_a_saved_video_has_its_description_and_its_notes(app, test_user, youtube, ask):
    bookmark_id = new_bookmark(app, test_user['id'], title='Untitled')
    text, status, payload = process(app, bookmark_id, test_user['id'])
    assert status == 'SUCCESS' and text.startswith('Git for beginners.\n\n' + NOTED)
    assert (payload['duration'], payload['video_read']) == (3750, 'ok')


@pytest.mark.parametrize('failure', ['quota', 'not_public'])
def test_without_the_video_the_description_is_kept(app, test_user, youtube, ask, failure):
    ask.return_value, ask.analyzer.last_failure = None, failure
    bookmark_id = new_bookmark(app, test_user['id'])
    text, status, payload = process(app, bookmark_id, test_user['id'])
    assert (text, status, payload['video_read']) == ('Git for beginners.', 'SUCCESS', failure)


@pytest.mark.parametrize('queue', ['rq', 'page worker'])
def test_the_videos_of_an_import_are_not_read(app, test_user, youtube, ask, queue):
    bookmark_id = new_bookmark(app, test_user['id'])
    with patch('services.bookmark_processing_service.importing', return_value=queue == 'page worker'):
        text, _, payload = process(app, bookmark_id, test_user['id'], imported=queue == 'rq')
    assert text == 'Git for beginners.' and 'video_read' not in payload
    ask.assert_not_called()


def test_an_import_tells_the_job_that_it_is_one():
    from services import task_queue
    sent = []
    with patch('services.task_queue.get_queue'), \
            patch('services.task_queue.Queue.prepare_data', side_effect=lambda task, **job: sent.append(job)):
        assert task_queue.enqueue_bookmarks_bulk([(1, URL, 7)]) == 1
    assert sent[0]['kwargs'] == {'imported': True}


def test_what_the_extension_captured_is_replaced(app, test_user, youtube, ask):
    bookmark_id = new_bookmark(app, test_user['id'], strategy_used='EXTENSION',
                               extracted_text='Home Shorts Subscriptions ' + 'comment ' * 900)
    text, _, _ = process(app, bookmark_id, test_user['id'])
    assert text.startswith('Git for beginners.\n\n' + NOTED)


def test_reading_the_page_again_keeps_the_notes(app, test_user, youtube, ask):
    bookmark_id = new_bookmark(app, test_user['id'])
    first = process(app, bookmark_id, test_user['id'])[0]
    assert process(app, bookmark_id, test_user['id'])[0] == first
    assert ask.call_count == 1


def test_a_link_post_that_leads_to_a_video_has_its_notes(app, test_user, youtube, ask):
    import scrapers.source_adapters as sa
    post = 'https://news.ycombinator.com/item?id=1'
    bookmark_id = new_bookmark(app, test_user['id'], url=post)
    with patch('scrapers.source_adapters.fetch_from_source', side_effect=lambda url: sa.youtube(URL)):
        text, _, payload = process(app, bookmark_id, test_user['id'], url=post)
    assert NOTED in text and payload['video_id'] == ID


def test_a_video_is_tried_again_when_quota_is_back(app, test_user, ask):
    from models import BookmarkMetadata, SavedContent, db
    from services.bookmark_processing_service import retry_reel_video_task
    bookmark_id = waiting_reel(app, test_user['id'], 'quota', url=URL, strategy_used='API:youtube', extracted_text='Git.')
    with app.app_context():
        meta = db.session.get(BookmarkMetadata, bookmark_id)
        meta.jsonb_payload = {**meta.jsonb_payload, 'video_id': ID, 'duration': 600}
        db.session.commit()
    assert reconcile(app)[0] == [bookmark_id]
    with app.app_context(), patch('services.bookmark_processing_service.PipelineOrchestrator') as orchestrator:
        retry_reel_video_task(bookmark_id, test_user['id'])
        orchestrator.return_value.request_embedding.assert_called_once_with(bookmark_id, test_user['id'])
        db.session.expire_all()
        assert db.session.get(SavedContent, bookmark_id).extracted_text.startswith('Git.\n\n' + NOTED)
        assert json.dumps(db.session.get(BookmarkMetadata, bookmark_id).jsonb_payload).count('"ok"') == 1


# ---------------------------------------------------------------- saving

def test_a_video_saved_from_the_extension_is_still_read(app, client, auth_headers):
    captured = {'text': 'Home Shorts Subscriptions ' + 'comment ' * 300}
    with patch('services.task_queue.process_bookmark_content_async') as queued:
        response = client.post('/api/bookmarks', json={'url': URL, 'title': 'Git', 'captured': captured}, headers=auth_headers)
    assert response.status_code == 201 and queued.called


@pytest.mark.parametrize('text,read_again', [('Git for beginners.', True), ('Git for beginners.\n\n' + NOTED, False)])
def test_saving_an_imported_video_again_has_it_read(app, test_user, text, read_again):
    from services.bookmark_saving import save_page
    new_bookmark(app, test_user['id'], strategy_used='API:youtube', scrape_status='SUCCESS', extracted_text=text)
    with app.app_context(), patch('services.task_queue.process_bookmark_content_async') as queued:
        assert save_page(test_user['id'], URL, refetch_duplicate=True).duplicate_type
    assert queued.called is read_again


@pytest.mark.parametrize('own_worker', ['true', 'false'])
def test_a_preview_does_not_wait_for_a_site_this_host_cannot_reach(client, auth_headers, monkeypatch, own_worker):
    monkeypatch.setenv('INSTAGRAM_OWN_WORKER', own_worker)
    with patch('blueprints.bookmarks.scrape_url_summary', return_value={'title': 'Git', 'content': 'x'}) as scrape:
        response = client.post('/api/bookmarks/extract-url', json={'url': URL}, headers=auth_headers)
    assert response.status_code == 200 and scrape.called is (own_worker == 'false')
