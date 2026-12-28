"""Duplicate detection must treat query params that identify a resource as part of its identity."""
from unittest.mock import patch

import pytest


def _save(app, user_id, url):
    from models import db, SavedContent
    with app.app_context():
        db.session.add(SavedContent(user_id=user_id, url=url, title=url))
        db.session.commit()


def _check(client, auth_headers, url):
    response = client.post('/api/bookmarks/check-duplicate', json={'url': url}, headers=auth_headers)
    assert response.status_code == 200
    return response.json


@pytest.mark.parametrize('saved,candidate', [
    ('https://www.youtube.com/watch?v=AAA', 'https://www.youtube.com/watch?v=BBB'),
    ('https://news.ycombinator.com/item?id=1', 'https://news.ycombinator.com/item?id=2'),
    ('https://example.com/search?q=rust', 'https://example.com/search'),
])
def test_different_resources_are_not_duplicates(client, auth_headers, test_user, app, saved, candidate):
    _save(app, test_user['id'], saved)
    assert _check(client, auth_headers, candidate)['isDuplicate'] is False


@pytest.mark.parametrize('saved,candidate', [
    ('https://www.youtube.com/watch?v=AAA', 'https://www.youtube.com/watch?v=AAA&utm_source=twitter'),
    ('https://www.youtube.com/watch?v=AAA&utm_source=twitter', 'https://www.youtube.com/watch?v=AAA'),
    ('https://example.com/post', 'https://Example.com/post/#comments'),
    ('https://example.com/list?a=1&b=2', 'https://example.com/list?b=2&a=1'),
])
def test_variants_of_the_same_resource_are_duplicates(client, auth_headers, test_user, app, saved, candidate):
    _save(app, test_user['id'], saved)
    data = _check(client, auth_headers, candidate)
    assert data['isDuplicate'] is True
    assert data['existingBookmark']['url'] == saved


def test_saving_a_different_video_creates_a_new_bookmark(client, auth_headers, test_user, app):
    _save(app, test_user['id'], 'https://www.youtube.com/watch?v=AAA')
    with patch('services.task_queue.process_bookmark_content_async'):
        response = client.post('/api/bookmarks', json={'url': 'https://www.youtube.com/watch?v=BBB', 'title': 'B'},
                               headers=auth_headers)
    assert response.status_code == 201
    assert response.json['bookmark']['url'] == 'https://www.youtube.com/watch?v=BBB'


SAVE_ROUTES = ['/api/bookmarks', '/api/bookmarks/quick-save']


@pytest.mark.parametrize('route', SAVE_ROUTES)
def test_saving_a_page_again_updates_it_and_keeps_titles_storable(client, auth_headers, test_user, app, route):
    """Postgres refuses a title over 200 characters; only new bookmarks used to be shortened."""
    from models import SavedContent
    url = 'https://example.com/again'
    with patch('services.task_queue.process_bookmark_content_async') as fetch:
        first = client.post(route, json={'url': url, 'title': 'First', 'description': 'note'}, headers=auth_headers)
        fetch.reset_mock()
        again = client.post(route, json={'url': url + '/?utm_source=x', 'title': 'word ' * 60}, headers=auth_headers)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json['wasDuplicate'] is True and again.json['duplicateType'] == 'normalized'
    assert again.json['bookmark'] == first.json['bookmark']
    assert fetch.called == route.endswith('quick-save')
    with app.app_context():
        row = SavedContent.query.filter_by(user_id=test_user['id'], url=url).one()
        assert len(row.title) <= 200 and row.title.startswith('word word')
        assert row.notes == 'note'  # nothing sent, nothing lost


@pytest.mark.parametrize('route', SAVE_ROUTES)
def test_a_failed_insert_is_not_reported_as_saved(client, auth_headers, route):
    """quick-save answered 200 with a null id."""
    from sqlalchemy.exc import IntegrityError
    from services.bookmark_service import BookmarkService
    with patch.object(BookmarkService, 'create_bookmark', side_effect=IntegrityError('insert', {}, Exception())):
        response = client.post(route, json={'url': 'https://example.com/fails', 'title': 'x'}, headers=auth_headers)
    assert response.status_code == 500 and response.json['error'] == 'insert_conflict_unresolved'


@pytest.mark.parametrize('route', SAVE_ROUTES)
def test_losing_the_race_returns_the_winners_bookmark(client, auth_headers, test_user, app, route):
    from sqlalchemy.exc import IntegrityError
    from services.bookmark_service import BookmarkService
    url = 'https://example.com/raced'
    _save(app, test_user['id'], url)
    with patch.object(BookmarkService, 'find_saved_page', return_value=(None, None)), \
         patch.object(BookmarkService, 'create_bookmark', side_effect=IntegrityError('insert', {}, Exception())):
        response = client.post(route, json={'url': url, 'title': 'x'}, headers=auth_headers)
    assert response.status_code == 200 and response.json['wasDuplicate'] is True
    assert response.json['bookmark']['url'] == url
    assert response.json['bookmark']['id']


def test_tags_change_only_when_new_ones_are_sent(client, auth_headers, test_user, app):
    from models import SavedContent
    url = 'https://example.com/tagged'

    def tags_after(**fields):
        client.post('/api/bookmarks', json={'url': url, 'title': 'T', **fields}, headers=auth_headers)
        with app.app_context():
            return SavedContent.query.filter_by(user_id=test_user['id'], url=url).one().tags

    with patch('services.task_queue.process_bookmark_content_async'):
        assert tags_after(tags=['a', ' b ']) == 'a,b'
        assert tags_after() == 'a,b'
        assert tags_after(tags=[]) == tags_after(tags='') == 'a,b'  # what the extension and the form send when left blank
        assert tags_after(tags=['c']) == 'c'


@pytest.mark.parametrize('route', SAVE_ROUTES)
def test_a_url_sent_as_title_does_not_replace_a_real_one(client, auth_headers, test_user, app, route):
    """The extension's "Save link to Fuze" knows only the address."""
    from models import SavedContent
    url = 'https://example.com/linked'
    with patch('services.task_queue.process_bookmark_content_async'):
        for title in ('A good title', url):
            client.post(route, json={'url': url, 'title': title}, headers=auth_headers)
    with app.app_context():
        assert SavedContent.query.filter_by(user_id=test_user['id'], url=url).one().title == 'A good title'
