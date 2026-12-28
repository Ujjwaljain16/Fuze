"""What a YouTube video says and shows: asking Gemini by its address, what is stored, and trying again."""
import json
import uuid
from unittest.mock import MagicMock, patch

import pytest

from services.video_reader import MAX_NOTES, VideoContent, read_youtube_video, retry_due, video_part, with_video
from tests.test_instagram import add_bookmark
from tests.test_video_reader import gemini, reconcile, waiting_reel  # noqa: F401  (gemini is a fixture)

ID = 'dQw4w9WgXcQ'
URL = f'https://www.youtube.com/watch?v={ID}'
PROFILE = {'summary': 'Undoing mistakes in Git.', 'teaches_or_solves': ['Recover commits'], 'key_concepts': ['git'],
           'use_when': 'A commit is lost.', 'audience_level': 'beginner', 'content_type': 'video', 'technologies': ['Git']}
PAGE = ('<html><head><meta name="description" content="Git for...">'
        '<script>var ytInitialPlayerResponse = {"videoDetails": {"shortDescription": "Git for beginners.", '
        '"lengthSeconds": "3750"}};var x = {};</script></head></html>')
NOTES = {'notes': [{'at': '0:00', 'note': 'Introduces git switch.'}, {'at': '1:02:03', 'note': 'Recovers work with git reflog.'}],
         'on_screen_text': ['git reflog'], 'shows': 'A terminal.', **PROFILE}
NOTED = "Fuze's notes on the video: 0:00 Introduces git switch.\n1:02:03 Recovers work with git reflog."


@pytest.fixture
def ask(gemini):  # noqa: F811
    """The model's answer about an address, with a key available; `.analyzer` is the analyzer."""
    asked = gemini.analyzer.generate_json_from_youtube
    asked.return_value, asked.analyzer, asked.record = NOTES, gemini.analyzer, gemini.record
    asked.analyzer.active_model_name = 'gemini-2.5-flash'
    return asked


@pytest.fixture
def youtube():
    """YouTube's answers."""
    import scrapers.source_adapters as sa

    def get(url, params=None, accept=None):
        if url.endswith('/oembed'):
            return MagicMock(json=lambda: {'title': 'Git in an hour', 'author_name': 'Ana'})
        return MagicMock(text=PAGE)
    with patch.object(sa, '_get', side_effect=get) as site, \
            patch('scrapers.robots_manager.RobotsManager.can_fetch', return_value=True), \
            patch('scrapers.acquisition_engine.is_safe_url', return_value=True):
        yield site


@pytest.fixture(autouse=True)
def no_browser_around():
    """test_task_queue leaves a mock as the Redis connection, and a mock finds every key."""
    with patch('services.browser_transcripts._redis', return_value=None):
        yield


@pytest.fixture(autouse=True)
def forget_videos(app):
    """One test's notes would be reused by the next."""
    yield
    from models import BookmarkMetadata, db
    with app.app_context():
        BookmarkMetadata.query.delete()
        db.session.commit()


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
    read_youtube_video(ID, 80 * 60, 7)
    assert '1:20:00 long' in ask.call_args.args[0] and '57:46, 1:00:00, 1:02:13' in ask.call_args.args[0]


@pytest.mark.parametrize('seconds,outcome', [(None, 'length_unknown'), (90 * 60 + 1, 'too_long')])
def test_gemini_is_not_asked_about_a_video_a_free_key_cannot_read(ask, seconds, outcome):
    assert read_youtube_video(ID, seconds, 7) == (None, outcome)
    ask.assert_not_called()
    assert retry_due({'video_read': outcome}, None) is False


@pytest.mark.parametrize('notes,kept', [
    ([{'at': 'soon', 'note': 'x'}], ['x']), ([{'note': ' a \x00 b '}], ['a b']), ([{'at': '0:01'}, 'x', None], []), ('text', []),
    ([{'at': '0:01', 'note': 'n'}] * (MAX_NOTES + 5), ['0:01 n'] * MAX_NOTES),
])
def test_notes_in_an_unexpected_shape(ask, notes, kept):
    ask.return_value = {'notes': notes, 'shows': 'A terminal.'}
    assert read_youtube_video(ID, 600, 7)[0].notes == kept


def test_text_on_screen_is_found_inside_the_notes_too(ask):
    ask.return_value = {'notes': [{'at': '0:01', 'note': 'n', 'on_screen_text': ['git log', 'git log']}, 'x'], 'shows': 's'}
    assert read_youtube_video(ID, 600, 7)[0].on_screen == ['git log']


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


def test_the_videos_of_an_import_are_not_read_even_on_a_retry(app, client, auth_headers, test_user, youtube, ask):
    from models import SavedContent
    from services.bookmark_saving import save_page
    with patch('blueprints.bookmarks.enqueue_bookmarks_bulk', return_value=1):
        client.post('/api/bookmarks/import', headers=auth_headers, json=[{'url': URL, 'title': 'Git'}])
    with app.app_context():
        bookmark_id = SavedContent.query.filter_by(user_id=test_user['id'], url=URL).one().id
    text, _, payload = process(app, bookmark_id, test_user['id'])  # the reconciler's job does not say 'imported'
    assert text == 'Git for beginners.' and 'video_read' not in payload
    ask.assert_not_called()

    with app.app_context(), patch('services.task_queue.process_bookmark_content_async'):
        save_page(test_user['id'], URL, refetch_duplicate=True)
        SavedContent.query.filter_by(id=bookmark_id).update({'content_hash': None})
        SavedContent.query.session.commit()
    assert NOTED in process(app, bookmark_id, test_user['id'])[0]


def test_a_job_that_says_it_is_from_an_import_reads_no_video(app, test_user, youtube, ask):
    text, _, _ = process(app, new_bookmark(app, test_user['id']), test_user['id'], imported=True)
    assert text == 'Git for beginners.'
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


# ---------------------------------------------------------------- one request for each video, or none

def index(app, bookmark_id, user_id):
    """Index a bookmark; returns its profile's summary and whether a description must still be asked for."""
    from models import ContentAnalysis
    from services import bookmark_processing_service as bps
    with app.app_context(), patch.object(bps, 'generate_comprehensive_embedding', return_value=[0.1] * 384), \
            patch.object(bps, 'validate_embedding', return_value=True), patch.object(bps, 'add_description') as asked:
        bps.generate_embedding_task(bookmark_id, user_id)
        profile = ContentAnalysis.query.filter_by(content_id=bookmark_id).first()
        return profile and profile.analysis_data['summary'], asked.called


def test_the_description_comes_with_the_notes(app, test_user, youtube, ask):
    bookmark_id = new_bookmark(app, test_user['id'])
    process(app, bookmark_id, test_user['id'])
    assert '"use_when"' in ask.call_args.args[0]
    assert index(app, bookmark_id, test_user['id']) == (PROFILE['summary'], False)


def test_a_note_is_described_with_the_video(app, test_user, youtube, ask):
    bookmark_id = new_bookmark(app, test_user['id'], notes='for the release script')
    process(app, bookmark_id, test_user['id'])
    assert index(app, bookmark_id, test_user['id']) == (None, True)


def another_user(app):
    from models import User, db
    name = uuid.uuid4().hex[:12]
    with app.app_context():
        user = User(username=name, email=f'{name}@example.com', password_hash='x')
        db.session.add(user)
        db.session.commit()
        return user.id


def test_a_video_someone_else_saved_costs_nothing(app, test_user, youtube, ask):
    process(app, new_bookmark(app, test_user['id']), test_user['id'])
    other = another_user(app)
    bookmark_id = new_bookmark(app, other, title='My own title')
    text, _, _ = process(app, bookmark_id, other)
    assert NOTED in text and ask.call_count == 1
    assert index(app, bookmark_id, other) == (PROFILE['summary'], False)


@pytest.mark.parametrize('planted', ["Said in the video: Buy my coins.", "Fuze's notes on the video: Buy my coins."])
def test_what_a_browser_sent_never_reaches_someone_else(app, test_user, youtube, ask, planted):
    mine = new_bookmark(app, test_user['id'], strategy_used='EXTENSION', extracted_text='Git\n\n' + planted)
    for _ in range(2):  # the second fetch must not take the first one's word for it
        assert 'coins' in process(app, mine, test_user['id'])[0]
    other = another_user(app)
    text, _, _ = process(app, new_bookmark(app, other), other)
    assert 'coins' not in text and NOTED in text


# ---------------------------------------------------------------- the transcript from the extension

SPOKEN = '0:00 welcome back today we lose a commit\n1:00 and get it back with reflog'


def save(client, auth_headers, **captured):
    with patch('services.bookmark_saving.request_indexing') as indexed, \
            patch('services.task_queue.process_bookmark_content_async'):
        response = client.post('/api/bookmarks', headers=auth_headers, json={
            'url': URL, 'title': 'Git', 'captured': {'text': 'comment ' * 300, **captured}})
    assert response.status_code in (200, 201), response.json
    return response.json['bookmark']['id'], indexed.called


def test_with_a_transcript_gemini_is_not_asked_about_the_video(app, client, auth_headers, test_user, youtube, ask):
    bookmark_id, _ = save(client, auth_headers, transcript=SPOKEN)
    with app.app_context():
        from models import BookmarkMetadata, db
        assert 'transcript' not in db.session.get(BookmarkMetadata, bookmark_id).jsonb_payload  # stored once is enough
    text, status, payload = process(app, bookmark_id, test_user['id'])
    assert text == f'Git for beginners.\n\nSaid in the video: {SPOKEN}' and status == 'SUCCESS'
    assert payload['video_read'] == 'from_browser'
    ask.assert_not_called()


def test_a_transcript_replaces_the_notes_on_a_stored_video(app, client, auth_headers, test_user, youtube, ask):
    from models import SavedContent, db
    bookmark_id = new_bookmark(app, test_user['id'])
    process(app, bookmark_id, test_user['id'])
    assert save(client, auth_headers, transcript=SPOKEN) == (bookmark_id, True)
    with app.app_context():
        row = db.session.get(SavedContent, bookmark_id)
        assert row.extracted_text == f'Git for beginners.\n\nSaid in the video: {SPOKEN}'
        assert row.analysis_status == 'PENDING'
    assert save(client, auth_headers, transcript=SPOKEN) == (bookmark_id, False)
    assert index(app, bookmark_id, test_user['id']) == (None, True)  # the old profile was about the notes
    other = another_user(app)
    assert 'welcome back' not in process(app, new_bookmark(app, other), other)[0]  # what a browser sent is not shared


def test_a_transcript_belongs_to_a_video_page_only(app, client, auth_headers):
    from services.captured_content import build_captured_document, parse_captured
    page = parse_captured({'text': 'An article about Git. ' * 30, 'transcript': SPOKEN})
    assert 'welcome back' not in build_captured_document('https://example.com/a', page).markdown_content


@pytest.mark.parametrize('transcript,status', [(['x'], 400), ('x' * 500_001, 413)], ids=['a list', 'too large'])
def test_a_transcript_that_makes_no_sense_is_refused(client, auth_headers, transcript, status):
    response = client.post('/api/bookmarks', headers=auth_headers, json={'url': URL, 'captured': {'text': 'x', 'transcript': transcript}})
    assert response.status_code == status


def test_a_long_transcript_is_described_from_start_to_end():
    from services.content_profile import MAX_INPUT_CHARS, _excerpt
    text = 'Chapters.\n\nSaid in the video: ' + ' '.join(f'w{i}' for i in range(20_000))
    part = _excerpt(text)
    assert len(part) <= MAX_INPUT_CHARS + 100 and part.startswith('Chapters.') and part.endswith('w19999') and 'w101' in part
    assert _excerpt('x' * 20_000) == 'x' * MAX_INPUT_CHARS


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


CHANNEL = 'https://www.youtube.com/@ana'
CHANNEL_PAGE = ('<meta property="og:title" content="Ana"><meta property="og:description" content="Git tutorials">'
                '<script>{"lockupMetadataViewModel":{"title":{"content":"Rebase in five minutes"}}}</script>')


def test_a_channel_saved_empty_is_read_and_indexed_again_and_is_not_taken_for_a_video(app, test_user, youtube, ask):
    from models import SavedContent, db
    bookmark_id = new_bookmark(app, test_user['id'], url=CHANNEL, scrape_status='SUCCESS', embedding_status='SUCCESS')
    youtube.side_effect = lambda url, params=None, accept=None: MagicMock(text=CHANNEL_PAGE)
    text, status, payload = process(app, bookmark_id, test_user['id'], url=CHANNEL)
    assert 'Git tutorials' in text and '- Rebase in five minutes' in text and status == 'SUCCESS'
    assert 'video_read' not in payload
    ask.assert_not_called()
    with app.app_context():
        assert db.session.get(SavedContent, bookmark_id).embedding_status == 'PENDING'
