"""Instagram Reels and posts: one bookmark per post, what is read from it, and what is made of it."""
import json
import os
import uuid
from unittest.mock import MagicMock, patch

import pytest

import scrapers.source_adapters as sa
from scrapers.instagram import (InstagramPost, enough_to_describe, parse_embed_page, parse_oembed, post_text,
                                post_title, prose_of, topics_of)
from utils.urls import media_key, normalize_url

CODE = 'DT2e6CADS-D'
URL = f'https://www.instagram.com/reel/{CODE}/?igsh=MTc4MmM1YmI2Ng=='
CAPTION = 'Docker networking in 60 seconds 🐳\n\nBridge, host and overlay explained.\n\n#docker #DevOps #reels #viral'


def media(**changes):
    return {'is_video': True, 'product_type': 'clips', 'video_duration': 42.3, 'video_url': 'https://cdn.example/v.mp4',
            'owner': {'username': 'devopsdaily', 'is_verified': True},
            'edge_media_to_caption': {'edges': [{'node': {'text': CAPTION}}]},
            'clips_music_attribution_info': {'song_name': '', 'artist_name': ''}, **changes}


def embed_page(post):
    context = json.dumps({'gql_data': {'shortcode_media': post}})
    return f'<html><script>x({{"contextJSON":{json.dumps(context)}}})</script></html>'


def answer(status=200, text=''):
    response = MagicMock()
    response.status_code, response.text = status, text
    return response


SHELL = '<html><title>Instagram</title></html>'
BROKEN = '<html><div class="EmbedBrokenMedia"></div></html>'
OEMBED = json.dumps({'author_name': 'devopsdaily', 'title': CAPTION})
NO_MATCH = answer(404, '{"message":"No Media Match","status":"fail"}')


# ---------------------------------------------------------------- one bookmark per post

@pytest.mark.parametrize('url', [
    URL, f'https://instagram.com/reel/{CODE}', f'https://m.instagram.com/reels/{CODE}/',
    f'https://www.instagram.com/p/{CODE}/?img_index=1', f'http://www.instagram.com/tv/{CODE}/',
    f'https://www.instagram.com/dev.ops_daily/reel/{CODE}/',
])
def test_every_address_of_a_reel_is_the_same_reel(url):
    assert media_key(url) == ('instagram', CODE)
    assert normalize_url(url) == normalize_url(URL)


@pytest.mark.parametrize('url', [
    'https://www.instagram.com/devopsdaily/', 'https://www.instagram.com/reels/audio/123456789012/',
    'https://www.instagram.com/stories/devopsdaily/3141592653589793238/', f'https://notinstagram.com/reel/{CODE}/',
    f'https://www.instagram.com/share/reel/{CODE}/', 'https://[broken/reel/x', '',
])
def test_other_pages_are_not_posts(url):
    assert media_key(url) is None


@pytest.mark.parametrize('first,again', [
    (URL, f'https://www.instagram.com/p/{CODE}/?igsh=another'),
    ('https://youtu.be/dQw4w9WgXcQ?si=abc', 'https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10'),
    ('https://www.youtube.com/shorts/dQw4w9WgXcQ', 'https://youtu.be/dQw4w9WgXcQ?si=def'),
])
def test_sharing_a_video_again_updates_its_bookmark(client, auth_headers, test_user, app, first, again):
    from models import SavedContent
    with patch('services.task_queue.process_bookmark_content_async'):
        saved = client.post('/api/bookmarks/quick-save', json={'url': first}, headers=auth_headers)
        shared = client.post('/api/bookmarks/quick-save', json={'url': again}, headers=auth_headers)
    assert (saved.status_code, shared.status_code) == (201, 200)
    assert shared.json['bookmark'] == saved.json['bookmark']
    with app.app_context():
        assert SavedContent.query.filter_by(user_id=test_user['id']).count() == 1


def test_two_reels_whose_codes_differ_only_in_case_are_two_bookmarks(client, auth_headers):
    with patch('services.task_queue.process_bookmark_content_async'):
        for code in (CODE, CODE.lower()):
            response = client.post('/api/bookmarks/quick-save', headers=auth_headers,
                                   json={'url': f'https://www.instagram.com/reel/{code}/'})
            assert response.status_code == 201


# ---------------------------------------------------------------- what a post says

def test_the_embed_page_gives_the_whole_post():
    post = parse_embed_page(embed_page(media()))
    assert post == InstagramPost(kind='Reel', author='devopsdaily', caption=CAPTION, verified=True, duration=42,
                                 video_url='https://cdn.example/v.mp4')
    assert post_title(post) == '@devopsdaily: Docker networking in 60 seconds 🐳'
    assert post_text(post) == ('Instagram Reel by @devopsdaily (0:42)\n\nDocker networking in 60 seconds 🐳\n\n'
                               'Bridge, host and overlay explained.\n\nTopics: docker, devops')


def test_a_page_without_the_post_or_in_a_new_shape_gives_nothing():
    for page in (SHELL, BROKEN, embed_page(None), '"contextJSON":"{}"', '"contextJSON":"not json"',
                 embed_page(media(edge_media_to_caption={'edges': [{}]}))):
        assert parse_embed_page(page) is None
    assert parse_oembed('{"status":"ok"}') is None


def test_a_post_without_a_caption_still_has_a_title():
    post = parse_embed_page(embed_page(media(edge_media_to_caption={'edges': []})))
    assert post_title(post) == 'Reel by @devopsdaily'
    assert post_text(post) == 'Instagram Reel by @devopsdaily (0:42)'


@pytest.mark.parametrize('caption,topics', [
    ('#LearnDocker #100DaysOfCode', ['learn docker', '100 days of code']),
    ('#JavaScript #LearnJavaScript #GitHubTips #HTMLTips', ['javascript', 'learn javascript', 'github tips', 'html tips']),
    ('#AItools #system_design #docker #Docker', ['ai tools', 'system design', 'docker']),
    ('#fyp #Reels #viral #2026 C# and #1', []),
    ('#हिंदी', ['हिंदी']),
])
def test_hashtags_become_words_and_reach_bait_is_dropped(caption, topics):
    assert topics_of(caption) == topics


def test_a_line_of_many_tags_is_read_at_once():
    """Commas between the tags once doubled the time with every tag: thirty of them took minutes."""
    import time
    started = time.monotonic()
    assert prose_of(' '.join(f'#tag{i},' for i in range(200)) + ' follow for more').endswith('follow for more')
    assert time.monotonic() - started < 2
    assert prose_of('Learn Docker today #docker, #devops') == 'Learn Docker today'


def test_a_tag_inside_a_sentence_stays_in_it():
    assert 'Learn docker in five minutes' in post_text(InstagramPost('Reel', 'a', 'Learn #docker in five minutes #fyp'))


def test_styled_letters_become_ordinary_ones():
    page = embed_page(media(edge_media_to_caption={'edges': [{'node': {'text': '𝗣𝘆𝘁𝗵𝗼𝗻 tips'}}]}))
    assert parse_embed_page(page).caption == 'Python tips'


def test_a_long_first_line_is_cut_at_a_word():
    title = post_title(InstagramPost('Reel', 'a', 'word ' * 60))
    assert len(title) <= 91 and title.endswith('word…')


@pytest.mark.parametrize('caption,enough', [
    ('3 git commands you need to know 🔥 #git #programming #viral', True),
    ('How to negotiate your first salary', True),
    ('Best cafes in Jaipur ☕ #jaipur #travel', True),
    ('ये 5 AI tools आपका समय बचाएंगे', True),
    ('初心者のためのプログラミング入門', True),
    ('五個學習程式設計的實用技巧', True),
    ('フォローしてね', False),
    ('wait for it 😂 #fyp', False),
    ('🔥🔥🔥 #reels #viral #explorepage', False),
    ('Follow for more ❤️ link in bio', False),
    ('Tag a friend who does this 😂😂', False),
    ('', False),
])
def test_only_a_caption_that_says_something_is_enough_to_describe_a_post(caption, enough):
    text = post_text(InstagramPost('Reel', 'some_long_author_name', caption))
    assert enough_to_describe(text, '') is enough
    assert enough_to_describe(text, 'https://example.com/a/b/c save for later') is enough
    assert enough_to_describe(text, 'docker networking') is True


# ---------------------------------------------------------------- the request

@pytest.fixture
def fetch(monkeypatch):
    """The patched safe_get, with no waiting, an empty cache and a closed breaker."""
    monkeypatch.delenv('INSTAGRAM_PUBLIC_FETCH_ENABLED', raising=False)
    monkeypatch.setattr(sa, '_instagram_wait_turn', lambda *a, **k: None)
    from utils.redis_utils import redis_cache
    stored, client, breaker = {}, MagicMock(), MagicMock()
    client.get.side_effect = stored.get
    client.setex.side_effect = lambda key, ttl, value: stored.__setitem__(key, value) or True
    client.delete.side_effect = lambda key: stored.pop(key, None)
    breaker.allow_request.return_value = True
    with patch.object(sa, 'safe_get') as get, patch.object(redis_cache, 'redis_client', client), \
            patch('core.circuit_breaker.RedisCircuitBreaker', return_value=breaker):
        get.breaker = breaker
        yield get


SHARE = 'https://www.instagram.com/share/I8z3lD3S4'


def landed(url, status=200, via=()):
    response = answer(status, SHELL)
    response.url, response.redirect_chain = url, list(via)
    return response


@pytest.mark.parametrize('share', [SHARE, f'{SHARE}/?igsh=x', 'https://www.instagram.com/share/reel/BAJ1abcdEFg/'])
@pytest.mark.parametrize('page', [
    landed(f'https://www.instagram.com/reel/{CODE}/?fqnt=x', via=[SHARE]),
    landed('https://www.instagram.com/accounts/login/', via=[SHARE, f'https://www.instagram.com/reel/{CODE}/']),
])
def test_a_share_link_is_followed_once_to_its_post(fetch, share, page):
    fetch.side_effect = [page, answer(text=embed_page(media()))]
    content = sa.fetch_from_source(share)
    assert content.raw['code'] == CODE and 'Bridge, host and overlay explained.' in content.text
    assert fetch.call_args.args[0] == f'https://www.instagram.com/p/{CODE}/embed/captioned/'
    assert sa.fetch_from_source(share).text == content.text and fetch.call_count == 2


@pytest.mark.parametrize('page,gone', [
    (landed(SHARE), True), (landed(SHARE, 404), True), (landed(SHARE, 429), False),
    (landed('https://www.instagram.com/accounts/login/', via=[SHARE]), False),
])
def test_a_share_link_that_leads_nowhere_is_not_saved_as_a_page(fetch, page, gone):
    fetch.return_value = page
    with pytest.raises(sa.SourceUnavailable) as error:
        sa.fetch_from_source(SHARE)
    assert error.value.gone is gone
    assert fetch.breaker.record_failure.called is not gone


def test_a_shared_profile_is_left_to_the_ordinary_reader(fetch):
    fetch.return_value = landed('https://www.instagram.com/devopsdaily/', via=[SHARE])
    assert sa.fetch_from_source(SHARE) is None


def test_a_new_video_address_is_found_from_a_share_link(fetch):
    fetch.side_effect = [landed(f'https://www.instagram.com/reel/{CODE}/', via=[SHARE])] + [
        answer(text=embed_page(media(video_url=f'https://cdn.example/{n}.mp4'))) for n in (1, 2)]
    assert sa.fetch_from_source(SHARE).raw['video_url'].endswith('/1.mp4')
    assert sa.fresh_instagram_video(SHARE).endswith('/2.mp4')


def test_a_reel_is_read_with_one_honest_request_and_then_from_the_cache(fetch):
    fetch.return_value = answer(text=embed_page(media()))
    content = sa.fetch_from_source(URL)
    assert (content.source, content.author) == ('instagram', 'devopsdaily')
    assert 'Bridge, host and overlay explained.' in content.text
    assert sa.fetch_from_source(f'https://instagram.com/p/{CODE}/').text == content.text
    assert fetch.call_count == 1
    assert fetch.call_args.args[0] == f'https://www.instagram.com/p/{CODE}/embed/captioned/'
    headers = fetch.call_args.kwargs['headers']
    assert set(headers) == {'User-Agent', 'Accept-Language'} and headers['User-Agent'].startswith('FuzeBot/')


def test_the_oembed_answer_is_used_when_the_page_has_no_data(fetch):
    fetch.side_effect = [answer(text=SHELL), answer(text=OEMBED)]
    assert 'Topics: docker, devops' in sa.fetch_from_source(URL).text


@pytest.mark.parametrize('answers,gone', [
    ([answer(text=BROKEN), NO_MATCH], True),
    ([answer(text=BROKEN), answer(500)], True),
    ([answer(text=SHELL), answer(text=SHELL)], False),
    ([answer(403), answer(403)], False),
    ([answer(429)], False),  # and no second request
    ([sa.requests.ConnectionError('reset')], False),
])
def test_a_missing_post_is_told_apart_from_a_refusal(fetch, answers, gone):
    fetch.side_effect = answers
    with pytest.raises(sa.SourceUnavailable) as error:
        sa.fetch_from_source(URL)
    assert error.value.gone is gone
    assert fetch.call_count == len(answers)
    assert fetch.breaker.record_failure.called is not gone
    assert fetch.breaker.record_success.called is gone


def test_nothing_is_asked_while_pausing_after_refusals(fetch):
    fetch.breaker.allow_request.return_value = False
    with pytest.raises(sa.SourceUnavailable):
        sa.fetch_from_source(URL)
    fetch.assert_not_called()


def test_a_profile_is_never_requested_and_the_switch_turns_reading_off(fetch, monkeypatch):
    assert sa.fetch_from_source('https://www.instagram.com/devopsdaily/') is None
    monkeypatch.setenv('INSTAGRAM_PUBLIC_FETCH_ENABLED', 'false')
    assert sa.fetch_from_source(URL) is None
    fetch.assert_not_called()


@pytest.mark.parametrize('gone,outcome', [(True, 'blocked'), (False, 'failed')])
def test_an_unreadable_post_is_not_retried_by_the_job_or_sent_to_other_tiers(gone, outcome):
    from scrapers.acquisition_engine import ContentAcquisitionEngine
    engine = ContentAcquisitionEngine()
    with patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
            patch('scrapers.source_adapters.fetch_from_source', side_effect=sa.SourceUnavailable('x', gone=gone)), \
            patch.object(engine, '_run_tier') as tier:
        doc = engine.acquire_and_normalize(URL)
    assert (doc.outcome, doc.retryable) == (outcome, False)
    tier.assert_not_called()


# ---------------------------------------------------------------- what is made of it

def analyse(app, user_id, model_answer=None, **fields):
    """Run the analysis of one bookmark; returns (its analysis_status, the prompts sent to the model)."""
    from models import SavedContent, db
    from services.background_analysis_service import BackgroundAnalysisService
    with app.app_context():
        row = SavedContent(user_id=user_id, url=URL, title='t', scrape_status='SUCCESS', embedding_status='SUCCESS', **fields)
        db.session.add(row)
        db.session.commit()
        with patch('services.background_analysis_service.GeminiAnalyzer') as analyzer, \
                patch('services.multi_user_api_manager.check_user_rate_limit', return_value={'can_make_request': True}), \
                patch('services.multi_user_api_manager.get_user_api_key', return_value='key'):
            ask = analyzer.return_value.generate_json
            ask.return_value = model_answer or {'summary': 's', 'use_when': 'u', 'key_concepts': ['docker']}
            analyzer.return_value.active_model_name = 'm'
            BackgroundAnalysisService()._analyze_single_content(row)
        return row.analysis_status, [call.args[0] for call in ask.call_args_list]


THIN = post_text(InstagramPost('Reel', 'a', 'wait for it 😂 #fyp'))


def test_a_post_that_says_nothing_is_not_described(app, test_user):
    assert analyse(app, test_user['id'], extracted_text=THIN, strategy_used='API:instagram') == ('SKIPPED', [])


def test_a_note_makes_a_thin_post_describable(app, test_user):
    status, prompts = analyse(app, test_user['id'], extracted_text=THIN, strategy_used='API:instagram',
                              notes='docker networking demo')
    assert status == 'SUCCESS' and 'Never guess what is demonstrated' in prompts[0]


def test_a_note_describes_a_page_that_could_not_be_read(app, test_user):
    status, prompts = analyse(app, test_user['id'], notes='docker networking demo')
    assert status == 'SUCCESS' and 'docker networking demo' in prompts[0]


def test_ordinary_pages_are_described_however_short(app, test_user):
    status, prompts = analyse(app, test_user['id'], extracted_text='wait for it', strategy_used='HTTP')
    assert status == 'SUCCESS' and 'social media post' not in prompts[0]


def test_a_skipped_post_is_finished_but_an_unread_page_is_not(app, test_user):
    from datetime import datetime
    from blueprints.dashboard import pipeline_stage
    from models import SavedContent, db
    from repositories.bookmark_repository import BookmarkRepository
    with app.app_context():
        for n, (text, scrape) in enumerate([(THIN, 'SUCCESS'), (None, 'BLOCKED'), ('', 'SUCCESS')]):
            db.session.add(SavedContent(user_id=test_user['id'], url=f'https://e.com/{n}', title='t', extracted_text=text,
                                        scrape_status=scrape, embedding_status='SUCCESS', analysis_status='SKIPPED'))
        db.session.commit()
        stages = [s for (s,) in db.session.query(pipeline_stage()).filter(SavedContent.user_id == test_user['id'])]
        assert sorted(stages) == ['analyzed', 'unreadable', 'unreadable']
        assert BookmarkRepository(db.session).get_totals(test_user['id'], datetime(2020, 1, 1))[2] == 1


# ---------------------------------------------------------------- the owner's note

def add_bookmark(app, user_id, **fields):
    from models import SavedContent, db
    with app.app_context():
        row = SavedContent(**{'user_id': user_id, 'url': URL, 'title': 't', 'scrape_status': 'SUCCESS',
                              'embedding_status': 'SUCCESS', 'analysis_status': 'SKIPPED', **fields})
        db.session.add(row)
        db.session.commit()
        return row.id


def statuses(app, bookmark_id):
    from models import SavedContent, db
    with app.app_context():
        row = db.session.get(SavedContent, bookmark_id)
        return row.notes, row.embedding_status, row.analysis_status


def test_a_new_note_is_indexed_and_the_same_note_is_not(app, client, auth_headers, test_user):
    bookmark_id = add_bookmark(app, test_user['id'])
    listed = client.get('/api/bookmarks', headers=auth_headers).json['bookmarks'][0]
    assert listed['needs_note'] is True
    with patch('services.bookmark_saving.request_indexing') as index:
        for _ in range(2):
            response = client.put(f'/api/bookmarks/{bookmark_id}/notes', json={'notes': ' docker demo '}, headers=auth_headers)
            assert response.status_code == 200 and response.json['bookmark']['description'] == 'docker demo'
    index.assert_called_once_with(bookmark_id, test_user['id'])
    assert statuses(app, bookmark_id) == ('docker demo', 'PENDING', 'PENDING')


@pytest.mark.parametrize('text,status,described', [(None, 'SKIPPED', False), ('its own text', 'PENDING', True)])
def test_clearing_the_only_note_removes_the_description_made_from_it(app, client, auth_headers, test_user, text, status, described):
    from models import ContentAnalysis, db
    bookmark_id = add_bookmark(app, test_user['id'], notes='docker demo', extracted_text=text, scrape_status='BLOCKED',
                               analysis_status='SUCCESS')
    with app.app_context():
        db.session.add(ContentAnalysis(content_id=bookmark_id, analysis_data={'summary': 'About Docker.'}))
        db.session.commit()
    with patch('services.bookmark_saving.request_indexing') as index:
        client.put(f'/api/bookmarks/{bookmark_id}/notes', json={'notes': ''}, headers=auth_headers)
    index.assert_called_once()
    assert statuses(app, bookmark_id) == ('', 'PENDING', status)
    with app.app_context():
        assert bool(ContentAnalysis.query.filter_by(content_id=bookmark_id).count()) is described  # text: until the new one
        ContentAnalysis.query.filter_by(content_id=bookmark_id).delete()
        db.session.commit()


def test_a_note_on_a_page_still_being_fetched_waits_for_the_page(app, client, auth_headers, test_user):
    bookmark_id = add_bookmark(app, test_user['id'], scrape_status='PENDING')
    with patch('services.bookmark_saving.request_indexing') as index:
        client.put(f'/api/bookmarks/{bookmark_id}/notes', json={'notes': 'docker'}, headers=auth_headers)
    index.assert_not_called()


def test_saving_a_page_again_with_another_note_indexes_it(app, client, auth_headers, test_user):
    bookmark_id = add_bookmark(app, test_user['id'])
    with patch('services.bookmark_saving.request_indexing') as index, \
            patch('services.task_queue.process_bookmark_content_async'):
        client.post('/api/bookmarks', json={'url': URL, 'description': 'docker'}, headers=auth_headers)
    index.assert_called_once_with(bookmark_id, test_user['id'])


@pytest.mark.parametrize('fields,fetched', [
    ({'extracted_text': 'Instagram Reel by @a'}, False),
    ({'extracted_text': None, 'scrape_status': 'FAILED_FETCH'}, True),
    ({'extracted_text': 'A page', 'url': 'https://example.com/a'}, True),
])
def test_sharing_a_post_that_was_read_does_not_ask_for_it_again(app, client, auth_headers, test_user, fields, fetched):
    """The post may be gone by now, and the failed fetch would mark a good bookmark as unreadable."""
    add_bookmark(app, test_user['id'], **fields)
    with patch('services.task_queue.process_bookmark_content_async') as fetch_page:
        response = client.post('/api/bookmarks/quick-save', json={'url': fields.get('url', URL)}, headers=auth_headers)
    assert response.status_code == 200
    assert fetch_page.called is fetched


def test_notes_are_checked_and_belong_to_their_owner(app, client, auth_headers, test_user):
    from models import User, db
    with app.app_context():
        name = f'note_owner_{uuid.uuid4().hex[:8]}'
        other = User(username=name, email=f'{name}@example.com', password_hash='x')
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    theirs = add_bookmark(app, other_id, notes='private')
    assert client.put(f'/api/bookmarks/{theirs}/notes', json={'notes': 'x'}, headers=auth_headers).status_code == 404
    assert statuses(app, theirs)[0] == 'private'
    assert client.put(f'/api/bookmarks/{theirs}/notes', json={'notes': ['x']}, headers=auth_headers).status_code == 400
    assert client.put(f'/api/bookmarks/{theirs}/notes', json={'notes': 'x'}).status_code == 401


# ---------------------------------------------------------------- changes that arrive while a job runs

def test_a_note_added_during_the_embedding_is_embedded_next(app, test_user):
    from services import bookmark_processing_service as service
    from services.bookmark_saving import update_notes
    bookmark_id = add_bookmark(app, test_user['id'], extracted_text='Instagram Reel', embedding_status='PENDING')

    def embed(**_):
        with patch('services.bookmark_saving.request_indexing'):
            update_notes(test_user['id'], bookmark_id, 'docker networking')
        return [0.1] * 768
    with app.app_context(), patch.object(service, 'generate_comprehensive_embedding', side_effect=embed), \
            patch.object(service, 'validate_embedding', return_value=True), patch.object(service, 'add_description') as analysis:
        service.generate_embedding_task(bookmark_id, test_user['id'])
    assert statuses(app, bookmark_id) == ('docker networking', 'PENDING', 'PENDING')
    analysis.assert_not_called()


def test_a_note_added_during_the_analysis_is_described_next(app, test_user):
    from models import ContentAnalysis
    from services.background_analysis_service import analyze_content
    from services.bookmark_saving import update_notes
    bookmark_id = add_bookmark(app, test_user['id'], extracted_text='Docker networking explained in detail', analysis_status='PENDING')

    def describe(*_, **__):
        with patch('services.bookmark_saving.request_indexing'):
            update_notes(test_user['id'], bookmark_id, 'for the k8s project')
        return {'summary': 'old'}
    with patch('services.content_profile.generate_profile', side_effect=describe), \
            patch('services.content_profile.store_profile') as store, app.app_context():
        analyze_content(bookmark_id, test_user['id'])
        assert ContentAnalysis.query.filter_by(content_id=bookmark_id).count() == 0
    store.assert_not_called()
    assert statuses(app, bookmark_id)[2] == 'PENDING'


def test_the_profile_goes_with_the_note_it_was_made_from(app, test_user):
    from models import ContentAnalysis, db
    from services.background_analysis_service import analyze_content
    bookmark_id = add_bookmark(app, test_user['id'], extracted_text='Instagram Reel by @a\n\nwait for it',
                               strategy_used='API:instagram', analysis_status='PENDING')
    with app.app_context():
        db.session.add(ContentAnalysis(content_id=bookmark_id, analysis_data={'summary': 'docker'}))
        db.session.commit()
        analyze_content(bookmark_id, test_user['id'])
        assert ContentAnalysis.query.filter_by(content_id=bookmark_id).count() == 0
    assert statuses(app, bookmark_id)[2] == 'SKIPPED'


# ---------------------------------------------------------------- saved from the extension

CAPTURED = {'text': 'Log in Sign up ' + 'nice one bro ' * 100}


def test_a_reel_saved_from_the_extension_is_read_like_any_other(app, client, auth_headers, fetch):
    from models import SavedContent, db
    from services.bookmark_processing_service import process_bookmark_content_task
    with patch('services.task_queue.process_bookmark_content_async') as fetch_page, \
            patch('services.bookmark_saving.request_indexing') as index:
        body = client.post('/api/bookmarks/quick-save', json={'url': URL, 'captured': CAPTURED}, headers=auth_headers).get_json()
    bookmark_id, url, user_id = fetch_page.call_args.args
    assert bookmark_id == body['bookmark']['id']
    index.assert_not_called()  # after the reading, once
    for page, expected in ((answer(403), 'nice one bro'), (answer(text=embed_page(media())), 'Bridge, host and overlay')):
        fetch.side_effect, fetch.return_value = None, page
        with app.app_context(), patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
                patch('services.bookmark_processing_service.PipelineOrchestrator') as orchestrator:
            process_bookmark_content_task(bookmark_id, url, user_id)
            db.session.expire_all()
            row = db.session.get(SavedContent, bookmark_id)
            assert expected in row.extracted_text and row.scrape_status == 'SUCCESS'
            assert orchestrator.return_value.request_embedding.called or orchestrator.return_value.handle_event.called


def test_the_extension_does_not_replace_a_reel_that_was_read(app, client, auth_headers, test_user):
    from models import SavedContent, db
    bookmark_id = add_bookmark(app, test_user['id'], extracted_text='Instagram Reel by @a\n\nSaid in the video: use git switch',
                               strategy_used='API:instagram')
    with patch('services.task_queue.process_bookmark_content_async') as fetch_page:
        client.post('/api/bookmarks/quick-save', json={'url': URL, 'captured': CAPTURED}, headers=auth_headers)
    fetch_page.assert_not_called()
    with app.app_context():
        assert 'use git switch' in db.session.get(SavedContent, bookmark_id).extracted_text


@pytest.mark.parametrize('sent,kept', [
    ('Instagram', 'Instagram Reel: 3 git commands'), ('Untitled', 'Instagram Reel: 3 git commands'),
    ('My own title', 'My own title')])
def test_saving_a_page_again_keeps_its_title_when_the_new_one_says_nothing(app, client, auth_headers, test_user, sent, kept):
    from models import SavedContent, db
    bookmark_id = add_bookmark(app, test_user['id'], title='Instagram Reel: 3 git commands')
    with patch('services.task_queue.process_bookmark_content_async'):
        client.post('/api/bookmarks', json={'url': URL, 'title': sent}, headers=auth_headers)
    with app.app_context():
        assert db.session.get(SavedContent, bookmark_id).title == kept


# ---------------------------------------------------------------- the same post, shared by different short links

REEL = f'https://www.instagram.com/reel/{CODE}/'


def bookmarks_of(app, user_id):
    from models import SavedContent, db
    with app.app_context():
        db.session.expire_all()
        return [(row.id, row.url, row.notes or '', row.extracted_text or '')
                for row in db.session.query(SavedContent).filter_by(user_id=user_id).order_by(SavedContent.id)]


@pytest.fixture
def read_share(app, fetch):
    """Run the worker's job for a bookmark saved by a share link; returns what was asked of the queues."""
    from services.bookmark_processing_service import process_bookmark_content_task

    def run(bookmark_id, user_id):
        fetch.side_effect = [landed(REEL, via=[SHARE]), answer(text=embed_page(media(video_url=None)))]
        with app.app_context(), patch('scrapers.acquisition_engine.is_safe_url', return_value=True), \
                patch('services.task_queue.process_bookmark_content_async') as fetch_page, \
                patch('services.bookmark_processing_service.PipelineOrchestrator') as orchestrator:
            process_bookmark_content_task(bookmark_id, SHARE, user_id)
        return fetch_page, orchestrator.return_value.request_embedding
    return run


def test_a_bookmark_saved_by_a_share_link_gets_its_posts_address(app, test_user, read_share):
    first = add_bookmark(app, test_user['id'], url=SHARE, scrape_status='PENDING')
    read_share(first, test_user['id'])
    (saved,) = bookmarks_of(app, test_user['id'])
    assert saved[:2] == (first, REEL) and 'Bridge, host and overlay' in saved[3]


@pytest.mark.parametrize('note,expected', [('watch tonight', 'watch tonight'), (None, 'old note')])
def test_the_same_reel_shared_by_another_short_link_stays_one_bookmark(app, test_user, read_share, note, expected):
    first = add_bookmark(app, test_user['id'], extracted_text='read before', notes='old note')
    again = add_bookmark(app, test_user['id'], url=SHARE, scrape_status='PENDING', notes=note)
    fetch_page, index = read_share(again, test_user['id'])
    assert bookmarks_of(app, test_user['id']) == [(first, URL, expected, 'read before')]
    assert index.called is bool(note)
    fetch_page.assert_not_called()


def test_a_saved_reel_that_was_never_read_is_read_after_the_merge(app, test_user, read_share):
    first = add_bookmark(app, test_user['id'], scrape_status='FAILED_FETCH')
    again = add_bookmark(app, test_user['id'], url=SHARE, scrape_status='PENDING')
    fetch_page, _ = read_share(again, test_user['id'])
    fetch_page.assert_called_once_with(first, URL, test_user['id'])
    assert [row[0] for row in bookmarks_of(app, test_user['id'])] == [first]


def test_another_users_bookmark_of_the_reel_is_not_touched(app, test_user, read_share):
    from models import User, db
    with app.app_context():
        other = User(username='someone', email='someone@example.com', password_hash='x')
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    theirs = add_bookmark(app, other_id, extracted_text='theirs')
    mine = add_bookmark(app, test_user['id'], url=SHARE, scrape_status='PENDING', notes='mine')
    read_share(mine, test_user['id'])
    assert bookmarks_of(app, other_id) == [(theirs, URL, '', 'theirs')]
    assert [row[:3] for row in bookmarks_of(app, test_user['id'])] == [(mine, REEL, 'mine')]


def test_a_video_added_to_the_repeat_is_kept(app, client, auth_headers, test_user, read_share):
    from services.video_reader import VideoContent, video_part, with_video
    video = with_video('', VideoContent(speech='use git switch', on_screen=[], shows=''))
    first = add_bookmark(app, test_user['id'], extracted_text='read before')
    again = add_bookmark(app, test_user['id'], url=SHARE, extracted_text=video)
    _, index = read_share(again, test_user['id'])
    ((_, _, _, text),) = bookmarks_of(app, test_user['id'])
    assert text.startswith('read before') and 'use git switch' in video_part(text)
    index.assert_called_once_with(first, test_user['id'])


def test_a_video_that_arrives_after_the_merge_goes_to_the_kept_bookmark(app, client, auth_headers, test_user, read_share):
    first = add_bookmark(app, test_user['id'], extracted_text='read before')
    again = add_bookmark(app, test_user['id'], url=SHARE, scrape_status='PENDING')
    read_share(again, test_user['id'])
    with patch('blueprints.bookmarks.has_gemini_allowance', return_value=True), \
            patch('services.task_queue.enqueue_uploaded_video') as enqueue:
        response = client.put(f'/api/bookmarks/{again}/video', data=b'\x00\x00\x00\x18ftypmp42' + b'0' * 64,
                              headers={**auth_headers, 'Content-Type': 'video/mp4'})
    os.remove(enqueue.call_args.args[2])
    assert response.status_code == 202 and enqueue.call_args.args[0] == first


def test_a_short_link_that_was_followed_before_is_recognised_when_saving(app, client, auth_headers, test_user, fetch):
    first = add_bookmark(app, test_user['id'], extracted_text='read before', strategy_used='API:instagram')
    fetch.side_effect = [landed(REEL, via=[SHARE])]
    assert sa._instagram_post_code(SHARE) == CODE
    with patch('services.task_queue.process_bookmark_content_async') as fetch_page:
        saved = client.post('/api/bookmarks/quick-save', json={'url': SHARE}, headers=auth_headers)
    assert saved.json['bookmark']['id'] == first and fetch.call_count == 1
    fetch_page.assert_not_called()
