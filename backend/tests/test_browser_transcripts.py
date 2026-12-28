"""Videos saved from a phone, whose transcript the user's own Chrome fetches."""
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest

from tests.test_video_reader import gemini, reconcile  # noqa: F401  (gemini is a fixture)
from tests.test_youtube_video import (ID, NOTED, another_user, ask, forget_videos, new_bookmark, process,  # noqa: F401
                                      youtube)

LIST = '/api/bookmarks/videos-for-browser'
SPOKEN = '0:00 welcome back' + ' today we look at git reflog' * 1000  # about an hour


@pytest.fixture(autouse=True)
def seen():
    """The keys Redis would hold: whose browser asked lately."""
    keys = {}
    redis = MagicMock()
    redis.set.side_effect = lambda key, value, ex: keys.update({key: ex})
    redis.exists.side_effect = lambda key: int(key in keys)
    with patch('services.browser_transcripts._redis', return_value=redis):
        yield keys


def listed(client, headers):
    answer = client.get(LIST, headers=headers)
    assert answer.status_code == 200
    return answer.get_json()['videos']


def record(app, bookmark_id, **changes):
    from models import BookmarkMetadata, db
    with app.app_context():
        meta = db.session.get(BookmarkMetadata, bookmark_id)
        if changes:
            meta.jsonb_payload = {**meta.jsonb_payload, **changes}
            db.session.commit()
        return dict(meta.jsonb_payload)


def send(client, headers, bookmark_id, transcript):
    with patch('services.bookmark_processing_service.PipelineOrchestrator') as orchestrator:
        answer = client.put(f'/api/bookmarks/{bookmark_id}/transcript', json={'transcript': transcript}, headers=headers)
    return answer.status_code, orchestrator.return_value.request_embedding.call_count


@pytest.fixture
def waiting(app, client, auth_headers, test_user, youtube, ask):  # noqa: F811
    """A video saved from the phone while the user's browser is around."""
    assert listed(client, auth_headers) == []
    bookmark_id = new_bookmark(app, test_user['id'])
    text, status, payload = process(app, bookmark_id, test_user['id'])
    assert (text, status, payload['video_read']) == ('Git for beginners.', 'SUCCESS', 'waiting_for_browser')
    ask.assert_not_called()
    return bookmark_id


def test_the_transcript_from_the_browser_is_stored_and_gemini_never_asked(app, client, auth_headers, waiting, ask):  # noqa: F811
    from models import SavedContent, db
    assert listed(client, auth_headers) == [{'id': waiting, 'video_id': ID}]
    assert send(client, auth_headers, waiting, SPOKEN) == (200, 1)
    with app.app_context():
        assert db.session.get(SavedContent, waiting).extracted_text == f'Git for beginners.\n\nSaid in the video: {SPOKEN}'
    assert record(app, waiting)['video_read'] == 'from_browser' and listed(client, auth_headers) == []
    assert send(client, auth_headers, waiting, SPOKEN) == (200, 0)
    ask.assert_not_called()


def test_the_list_says_which_videos_wait_for_the_browser(app, client, auth_headers, waiting, test_user, ask):  # noqa: F811
    def shown():
        from utils.redis_utils import redis_cache
        with patch.object(redis_cache, 'get_cache', return_value=None):
            return {b['id']: b['waiting_for_browser'] for b in client.get('/api/bookmarks', headers=auth_headers).json['bookmarks']}
    other = new_bookmark(app, test_user['id'], url='https://example.com/page')
    assert shown() == {waiting: True, other: False}
    send(client, auth_headers, waiting, '')  # no transcript: Gemini's turn
    assert shown() == {waiting: False, other: False}


def test_without_the_extension_gemini_reads_the_video_at_once(app, test_user, youtube, ask):  # noqa: F811
    assert NOTED in process(app, new_bookmark(app, test_user['id']), test_user['id'])[0]


def test_the_browser_is_waited_for_when_it_asked_in_the_last_day(client, auth_headers, seen):
    listed(client, auth_headers)
    assert list(seen.values()) == [24 * 3600]


def test_redis_being_down_costs_no_video(app, client, auth_headers, test_user, youtube, ask):  # noqa: F811
    with patch('services.browser_transcripts._redis', return_value=None):
        assert listed(client, auth_headers) == []
        assert NOTED in process(app, new_bookmark(app, test_user['id']), test_user['id'])[0]


def test_a_waiting_video_is_described_once_with_its_transcript(app, waiting, test_user):
    from models import SavedContent, db
    from services import bookmark_processing_service as service
    with app.app_context(), patch.object(service, 'get_embedding', return_value=[0.1] * 384), \
            patch.object(service, 'validate_embedding', return_value=True), \
            patch('utils.event_bus.publish_pipeline_event'), patch.object(service, 'add_description') as describe:
        service.generate_embedding_task(waiting, test_user['id'])
        describe.assert_not_called()
        db.session.query(SavedContent).filter_by(id=waiting).update({'embedding_status': 'SUCCESS', 'embedded_at': None})
        db.session.commit()
        assert reconcile(app)[:2] == ([], [])
        record(app, waiting, video_read='too_long')
        service.generate_embedding_task(waiting, test_user['id'])
        describe.assert_called_once_with(waiting)


@pytest.mark.parametrize('hours,read', [(11, False), (13, True)])
def test_gemini_reads_it_when_the_browser_stays_away(app, waiting, hours, read):
    record(app, waiting, video_tried_at=(datetime.utcnow() - timedelta(hours=hours)).isoformat())
    assert reconcile(app)[0] == ([waiting] if read else [])


def test_gemini_reads_a_video_without_a_transcript(app, client, auth_headers, waiting, test_user, ask):  # noqa: F811
    from services.bookmark_processing_service import retry_reel_video_task
    assert send(client, auth_headers, waiting, '') == (200, 0)
    assert listed(client, auth_headers) == [] and reconcile(app)[0] == [waiting]
    with app.app_context(), patch('services.bookmark_processing_service.PipelineOrchestrator'):
        retry_reel_video_task(waiting, test_user['id'])
    assert ask.call_count == 1 and record(app, waiting)['video_read'] == 'ok'


def test_a_transcript_that_comes_after_gemini_costs_no_second_description(app, client, auth_headers, waiting):
    record(app, waiting, video_read='ok')
    assert send(client, auth_headers, waiting, SPOKEN) == (200, 0) and record(app, waiting)['video_read'] == 'ok'


@pytest.mark.parametrize('outcome,offered', [('too_long', True), ('quota', True), ('ok', False), ('length_unknown', False)])
def test_the_browser_is_offered_what_gemini_could_not_read(app, client, auth_headers, waiting, outcome, offered):
    record(app, waiting, video_read=outcome)
    assert bool(listed(client, auth_headers)) is offered


def test_nobody_reaches_the_video_of_someone_else(app, client, auth_headers, waiting):
    from models import SavedContent, db
    with app.app_context():
        db.session.get(SavedContent, waiting).user_id = other = another_user(app)
        db.session.commit()
    assert listed(client, auth_headers) == []
    assert send(client, auth_headers, waiting, 'planted') == (404, 0) and other
    assert client.get(LIST).status_code == 401


@pytest.mark.parametrize('transcript,status', [(['x'], 400), ('x' * 500_001, 413)], ids=['list', 'too long'])
def test_a_transcript_that_makes_no_sense_is_refused(client, auth_headers, waiting, transcript, status):
    assert send(client, auth_headers, waiting, transcript) == (status, 0)
