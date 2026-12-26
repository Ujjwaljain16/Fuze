"""What is said and shown in a Reel's video: reading it, what is stored, and adding the video by hand."""
import json
import os
from unittest.mock import MagicMock, patch

import pytest

from scrapers.instagram import InstagramPost, enough_to_describe, post_text
from services import video_reader
from services.video_reader import VideoContent, read_instagram_video, read_video, video_mime, with_video
from tests.test_instagram import URL, add_bookmark, answer, embed_page, fetch, media  # noqa: F401  (fetch is a fixture)

MP4 = b'\x00\x00\x00\x18ftypisom' + b'\x00' * 100
CDN = 'https://instagram.fdel1-3.fna.fbcdn.net/v.mp4?oe=1'
SPOKEN = VideoContent('Use git switch to change branches.', ['3 git commands', 'git reflog'], 'A terminal is shown.')
ANSWER = {'speech': SPOKEN.speech, 'on_screen_text': SPOKEN.on_screen, 'shows': SPOKEN.shows}


@pytest.fixture
def gemini():
    """The model's answer, with a key available; `.asked` is the analyzer's class."""
    with patch('utils.gemini_utils.GeminiAnalyzer') as analyzer, \
            patch('services.multi_user_api_manager.check_user_rate_limit', return_value={'can_make_request': True}), \
            patch('services.multi_user_api_manager.get_user_api_key', return_value='own-key'), \
            patch('services.multi_user_api_manager.record_user_request') as record:
        ask = analyzer.return_value.generate_json_from_video
        ask.return_value = ANSWER
        ask.asked, ask.record, ask.analyzer = analyzer, record, analyzer.return_value
        yield ask


# ---------------------------------------------------------------- reading a video

def test_a_video_is_read_with_its_owners_key(gemini):
    assert read_video(MP4, 7, 'upload') == (SPOKEN, 'ok')
    assert gemini.asked.call_args.kwargs['api_key'] == 'own-key' and gemini.asked.call_args.kwargs['provider'] == 'gemini'
    assert gemini.call_args.args[1:] == (MP4, 'video/mp4')
    gemini.record.assert_called_once_with(7)


@pytest.mark.parametrize('model_answer', [
    None, [], 'text', {}, {'speech': '', 'on_screen_text': [], 'shows': ''}, {'speech': None, 'on_screen_text': 'x', 'shows': 5},
])
def test_an_empty_or_odd_answer_is_no_reading(gemini, model_answer):
    gemini.return_value = model_answer
    gemini.analyzer.last_failure = None
    assert read_video(MP4, 7, 'upload') == (None, 'nothing_found')


def test_why_a_video_was_not_read_is_told(gemini):
    gemini.return_value, gemini.analyzer.last_failure = None, 'quota'
    assert read_video(MP4, 7, 'upload')[1] == 'quota'
    gemini.analyzer.client = None
    assert read_video(MP4, 7, 'upload')[1] == 'no_key'
    gemini.side_effect, gemini.analyzer.client = RuntimeError('upload failed'), object()
    assert read_video(MP4, 7, 'upload')[1] == 'error'
    with patch('services.multi_user_api_manager.check_user_rate_limit', return_value={'can_make_request': False}):
        assert read_video(MP4, 7, 'upload')[1] == 'rate_limited'
    assert read_video(b'<html>', 7, 'upload')[1] == 'not_a_video'


@pytest.mark.parametrize('start,mime', [
    (MP4, 'video/mp4'), (b'\0\0\0\x14ftypqt  ', 'video/quicktime'), (b'\x1a\x45\xdf\xa3', 'video/webm'), (b'GIF89a', None), (b'', None),
])
def test_the_type_comes_from_the_file_itself(start, mime):
    assert video_mime(start) == mime


@pytest.mark.parametrize('url,seconds,outcome', [
    (None, 5, 'no_video_address'), (CDN, 601, 'too_long'), ('https://example.com/v.mp4', 5, 'unexpected_host'),
    ('http://x.cdninstagram.com/v.mp4', 5, 'unexpected_host'), ('https://evilfbcdn.net/v.mp4', 5, 'unexpected_host'),
])
def test_only_short_videos_on_instagrams_own_servers_are_downloaded(url, seconds, outcome):
    with patch.object(video_reader, 'safe_get') as get:
        assert read_instagram_video(url, seconds, 7) == (None, outcome)
    get.assert_not_called()


@pytest.mark.parametrize('status,truncated,outcome', [(200, False, 'ok'), (403, False, 'download_failed'), (200, True, 'too_large')])
def test_a_download_that_failed_or_was_cut_off_is_not_read(gemini, status, truncated, outcome):
    with patch.object(video_reader, 'safe_get', return_value=MagicMock(status_code=status, truncated=truncated, content=MP4)):
        assert read_instagram_video(CDN, None, 7)[1] == outcome
    assert gemini.called is (outcome == 'ok')


def test_a_big_video_is_uploaded_and_deleted_again():
    from google.genai import types
    from utils import gemini_utils
    with patch('utils.gemini_utils.genai.Client') as client, patch.object(gemini_utils, 'MAX_INLINE_VIDEO_BYTES', 10), \
            patch('utils.gemini_utils.gemini_circuit_breaker'), patch('utils.gemini_utils.time.sleep'):
        files = client.return_value.files
        files.upload.return_value = MagicMock(state=types.FileState.PROCESSING)
        files.get.return_value = ready = MagicMock(state=types.FileState.ACTIVE, uri='https://files/1')
        generate = client.return_value.models.generate_content
        generate.return_value = MagicMock(text=json.dumps(ANSWER))
        analyzer = gemini_utils.GeminiAnalyzer(api_key='k', provider='gemini')
        assert analyzer.generate_json_from_video('p', MP4, 'video/mp4') == ANSWER
        assert generate.call_args.kwargs['contents'][0].file_data.file_uri == 'https://files/1'
        files.delete.assert_called_once_with(name=ready.name)

        files.get.return_value = MagicMock(state=types.FileState.FAILED)
        generate.reset_mock()
        assert analyzer.generate_json_from_video('p', MP4, 'video/mp4') is None
        generate.assert_not_called()
        assert files.delete.call_count == 2


# ---------------------------------------------------------------- the text it becomes

def test_the_video_follows_the_caption_and_replaces_an_earlier_reading():
    text = with_video('Instagram Reel by @a\n\nCaption', SPOKEN)
    assert text == ('Instagram Reel by @a\n\nCaption\n\nSaid in the video: Use git switch to change branches.\n\n'
                    'Text on screen: 3 git commands / git reflog\n\nSeen in the video: A terminal is shown.')
    assert with_video(text, VideoContent('Other words')) == 'Instagram Reel by @a\n\nCaption\n\nSaid in the video: Other words'
    assert with_video(None, VideoContent('Hello')) == 'Instagram Reel\n\nSaid in the video: Hello'


def test_what_is_said_makes_a_thin_post_describable_but_the_scenery_does_not():
    thin = post_text(InstagramPost('Reel', 'a', 'wait for it 😂 #fyp'))
    assert enough_to_describe(with_video(thin, SPOKEN), '')
    assert not enough_to_describe(with_video(thin, VideoContent(shows='A woman dances in a bright kitchen')), '')
    assert not enough_to_describe(with_video(thin, VideoContent(on_screen=['wait for it'])), '')


# ---------------------------------------------------------------- the job

def process(app, bookmark_id, user_id):
    from models import BookmarkMetadata, SavedContent, db
    from services.bookmark_processing_service import process_bookmark_content_task
    with app.app_context(), patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
            patch('services.bookmark_processing_service.PipelineOrchestrator') as orchestrator:
        process_bookmark_content_task(bookmark_id, URL, user_id)
        db.session.expire_all()
        row = db.session.get(SavedContent, bookmark_id)
        payload = BookmarkMetadata.query.filter_by(bookmark_id=bookmark_id).one().jsonb_payload
        assert orchestrator.return_value.handle_event.call_count == 1
        return row.extracted_text, row.scrape_status, row.content_hash, payload


@pytest.mark.parametrize('model_answer,outcome', [(ANSWER, 'ok'), (None, 'quota')])
def test_a_saved_reel_has_its_video_in_the_text_or_at_least_its_caption(app, test_user, fetch, gemini, model_answer, outcome):  # noqa: F811
    fetch.return_value = answer(text=embed_page(media(video_url=CDN)))
    gemini.return_value, gemini.analyzer.last_failure = model_answer, 'quota'
    bookmark_id = add_bookmark(app, test_user['id'], scrape_status='PENDING', analysis_status='PENDING', embedding_status='PENDING')
    with patch.object(video_reader, 'safe_get', return_value=MagicMock(status_code=200, truncated=False, content=MP4)):
        text, status, content_hash, payload = process(app, bookmark_id, test_user['id'])
    assert status == 'SUCCESS' and 'Bridge, host and overlay explained.' in text
    assert ('Said in the video: Use git switch' in text) is (outcome == 'ok')
    from scrapers.models import compute_content_hash
    assert content_hash == compute_content_hash(text)
    assert (payload['has_video_url'], payload['video_read']) == (True, outcome)
    assert 'fbcdn' not in json.dumps(payload)  # a signed address that expires within hours


# ---------------------------------------------------------------- adding the video by hand

def put_video(client, headers, bookmark_id, body=MP4):
    return client.put(f'/api/bookmarks/{bookmark_id}/video', data=body, headers={**headers, 'Content-Type': 'video/mp4'})


def test_an_added_video_makes_an_unreadable_reel_readable(app, client, auth_headers, test_user, gemini):
    from models import SavedContent, db
    from services.bookmark_processing_service import read_uploaded_video_task
    bookmark_id = add_bookmark(app, test_user['id'], title='Instagram', scrape_status='BLOCKED', extracted_text='')
    with patch('services.task_queue.enqueue_uploaded_video') as enqueue:
        assert put_video(client, auth_headers, bookmark_id).status_code == 202
    args = enqueue.call_args.args
    with open(args[2], 'rb') as file:
        assert file.read() == MP4
    with app.app_context(), patch('services.bookmark_processing_service.PipelineOrchestrator') as orchestrator:
        read_uploaded_video_task(*args)
        orchestrator.return_value.request_embedding.assert_called_once_with(bookmark_id, test_user['id'])
        row = db.session.get(SavedContent, bookmark_id)
        assert (row.scrape_status, row.embedding_status, row.analysis_status) == ('SUCCESS', 'PENDING', 'PENDING')
        assert row.title == 'Instagram Reel: 3 git commands' and row.extracted_text.startswith('Instagram Reel\n\nSaid in')
    assert not os.path.exists(args[2])


def test_a_video_that_could_not_be_read_changes_nothing_and_is_deleted(app, test_user, gemini, tmp_path):
    from models import SavedContent, db
    from services.bookmark_processing_service import read_uploaded_video_task
    gemini.return_value = None
    bookmark_id = add_bookmark(app, test_user['id'], scrape_status='BLOCKED')
    path = tmp_path / 'v'
    path.write_bytes(MP4)
    with app.app_context():
        read_uploaded_video_task(bookmark_id, test_user['id'], str(path))
        assert db.session.get(SavedContent, bookmark_id).scrape_status == 'BLOCKED'
        read_uploaded_video_task(bookmark_id, test_user['id'], str(path))  # gone: logged, not raised
    assert not path.exists()


def test_what_may_be_added_is_checked(app, client, auth_headers, test_user, tmp_path):
    reel = add_bookmark(app, test_user['id'])
    page = add_bookmark(app, test_user['id'], url='https://example.com/a')
    with patch('tempfile.gettempdir', return_value=str(tmp_path)), patch('blueprints.bookmarks.tempfile.tempdir', str(tmp_path)):
        assert put_video(client, auth_headers, reel, b'<html>').status_code == 415
        assert put_video(client, auth_headers, page).status_code == 400
        assert put_video(client, auth_headers, 999999).status_code == 404
        assert put_video(client, {}, reel).status_code == 401
        with patch('services.task_queue.enqueue_uploaded_video', return_value=None):
            assert put_video(client, auth_headers, reel).status_code == 503
        with patch.dict('web.request_hooks.UPLOAD_LIMITS', {'bookmarks.add_bookmark_video': 50}):
            assert put_video(client, auth_headers, reel).status_code == 413
    assert list(tmp_path.iterdir()) == []


def test_a_video_may_be_bigger_than_other_requests(app, client, auth_headers, test_user):
    reel = add_bookmark(app, test_user['id'])
    with patch.dict(app.config, {'MAX_CONTENT_LENGTH': 50}), \
            patch('services.task_queue.enqueue_uploaded_video') as enqueue:
        assert put_video(client, auth_headers, reel).status_code == 202
        assert client.put(f'/api/bookmarks/{reel}/notes', json={'notes': 'x' * 100}, headers=auth_headers).status_code == 413
    os.remove(enqueue.call_args.args[2])


# ---------------------------------------------------------------- trying again later

def waiting_reel(app, user_id, outcome, tries=0, hours_ago=2.0, **fields):
    from datetime import datetime, timedelta
    from models import BookmarkMetadata, db
    bookmark_id = add_bookmark(app, user_id, **{
        'extracted_text': 'Instagram Reel by @a\n\nGit tips', 'strategy_used': 'API:instagram',
        'analysis_status': 'PENDING', **fields})
    with app.app_context():
        db.session.add(BookmarkMetadata(bookmark_id=bookmark_id, jsonb_payload={
            'code': 'x', 'duration': 42, 'video_read': outcome, 'video_tries': tries,
            'video_tried_at': (datetime.utcnow() - timedelta(hours=hours_ago)).isoformat()}))
        db.session.commit()
    return bookmark_id


def reconcile(app, allowed=True):
    """One pass; returns (the ids whose video was queued, the ids whose analysis was queued, the counts)."""
    from services import pipeline_reconciler as pr
    queued = []
    with app.app_context(), patch.object(pr, '_redis') as redis, patch.object(pr, 'move_due_retries', return_value=0), \
            patch('services.task_queue.get_queue') as queue, patch('services.task_queue.is_job_active', return_value=False), \
            patch('services.task_queue.enqueue_unique', side_effect=lambda q, task, *a, **k: queued.append((task, k['kwargs']['bookmark_id'])) or True), \
            patch('services.multi_user_api_manager.has_gemini_allowance', return_value=allowed):
        redis.return_value.mget.side_effect = lambda keys: [None] * len(keys)
        queue.return_value.__len__.return_value = 0
        counts = pr.reconcile()
    return [i for t, i in queued if t == pr.VIDEO_TASK], [i for t, i in queued if t == pr.ANALYSIS_TASK], counts


def test_a_video_is_read_again_once_quota_is_back_and_described_only_then(app, test_user):
    reel = waiting_reel(app, test_user['id'], 'quota')
    videos, analyses, counts = reconcile(app, allowed=False)
    assert videos == [] and counts['video_requeued'] == 0
    videos, analyses, counts = reconcile(app)
    assert (videos, analyses, counts['video_requeued']) == ([reel], [], 1)


@pytest.mark.parametrize('outcome,tries,hours_ago,again', [
    ('quota', 0, 0.5, False), ('quota', 0, 1.1, True), ('no_key', 0, 24 * 20, True), ('rate_limited', 9, 2, True),
    ('unavailable', 1, 2, True), ('unavailable', 2, 2, False), ('download_failed', 3, 25, True), ('error', 4, 999, False),
    ('ok', 0, 999, False), ('nothing_found', 0, 999, False), ('no_video_address', 0, 999, False), ('gone', 0, 999, False),
])
def test_which_videos_are_tried_again_and_when(app, test_user, outcome, tries, hours_ago, again):
    waiting_reel(app, test_user['id'], outcome, tries, hours_ago)
    assert bool(reconcile(app)[0]) is again


def test_a_reel_saved_long_ago_is_left_alone(app, test_user):
    from datetime import datetime, timedelta
    waiting_reel(app, test_user['id'], 'quota', saved_at=datetime.utcnow() - timedelta(days=31))
    assert reconcile(app)[0] == []


def retry(app, bookmark_id, user_id):
    from models import BookmarkMetadata, SavedContent, db
    from services.bookmark_processing_service import retry_reel_video_task
    with app.app_context(), patch('services.bookmark_processing_service.PipelineOrchestrator') as orchestrator:
        retry_reel_video_task(bookmark_id, user_id)
        db.session.expire_all()
        row = db.session.get(SavedContent, bookmark_id)
        return (row.extracted_text, row.embedding_status, db.session.get(BookmarkMetadata, bookmark_id).jsonb_payload,
                orchestrator.return_value.request_embedding.called)


def test_a_retry_asks_for_a_fresh_address_and_stores_what_the_video_says(app, test_user, fetch, gemini):  # noqa: F811
    import scrapers.source_adapters as sa
    old, new = (embed_page(media(video_url=f'{CDN}&v={v}')) for v in ('old', 'new'))
    fetch.side_effect = [answer(text=old), answer(text=new)]
    sa.fetch_from_source(URL)
    reel = waiting_reel(app, test_user['id'], 'quota')
    with patch.object(video_reader, 'safe_get', return_value=MagicMock(status_code=200, truncated=False, content=MP4)) as download:
        text, embedding, payload, indexed = retry(app, reel, test_user['id'])
    assert download.call_args.args[0].endswith('v=new')
    assert text.startswith('Instagram Reel by @a\n\nGit tips\n\nSaid in the video: Use git switch')
    assert (embedding, payload['video_read'], payload['code'], indexed) == ('PENDING', 'ok', 'x', True)


@pytest.mark.parametrize('failure,outcome,tries', [('quota', 'quota', 1), ('unavailable', 'unavailable', 2)])
def test_waiting_for_quota_is_not_counted_as_a_failed_try(app, test_user, gemini, failure, outcome, tries):
    gemini.return_value, gemini.analyzer.last_failure = None, failure
    reel = waiting_reel(app, test_user['id'], 'quota', tries=1)
    with patch('scrapers.source_adapters.fresh_instagram_video', return_value=CDN), \
            patch.object(video_reader, 'safe_get', return_value=MagicMock(status_code=200, truncated=False, content=MP4)):
        text, embedding, payload, indexed = retry(app, reel, test_user['id'])
    assert (payload['video_read'], payload['video_tries']) == (outcome, tries)
    assert (text, embedding, indexed) == ('Instagram Reel by @a\n\nGit tips', 'SUCCESS', False)


@pytest.mark.parametrize('gone,outcome', [(True, 'gone'), (False, 'download_failed')])
def test_a_post_that_is_gone_by_then_keeps_its_caption(app, test_user, gone, outcome):
    from scrapers.source_adapters import SourceUnavailable
    reel = waiting_reel(app, test_user['id'], 'quota')
    with patch('scrapers.source_adapters.fresh_instagram_video', side_effect=SourceUnavailable('x', gone=gone)):
        text, _, payload, _ = retry(app, reel, test_user['id'])
    assert payload['video_read'] == outcome and text.endswith('Git tips')


def test_a_video_added_by_hand_ends_the_retries(app, test_user, gemini, tmp_path):
    from services.bookmark_processing_service import read_uploaded_video_task
    reel = waiting_reel(app, test_user['id'], 'quota')
    path = tmp_path / 'v'
    path.write_bytes(MP4)
    with app.app_context(), patch('services.bookmark_processing_service.PipelineOrchestrator'):
        read_uploaded_video_task(reel, test_user['id'], str(path))
    assert reconcile(app)[0] == []
    with patch('scrapers.source_adapters.fresh_instagram_video') as fresh:
        retry(app, reel, test_user['id'])
    fresh.assert_not_called()
