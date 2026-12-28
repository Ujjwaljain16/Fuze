"""A body of the wrong shape is the client's mistake: 400 (or 404), never a 500."""
import pytest

AUTHED = [
    ('/api/bookmarks', ['not', 'an', 'object']),
    ('/api/bookmarks/check-duplicate', ['x']),
    ('/api/bookmarks/check-duplicate', {'url': 7}),
    ('/api/bookmarks/extract-url', ['x']),
    ('/api/bookmarks/extract-url', {'url': {}}),
    ('/api/bookmarks/quick-save', ['x']),
    ('/api/recommendations/unified-orchestrator', ['x']),
    ('/api/recommendations/unified-orchestrator', {'title': 12345}),
    ('/api/recommendations/unified-orchestrator', {'title': 't', 'technologies': {'a': 1}}),
    ('/api/recommendations/generate-context', {'recommendation': 'x', 'context': 'y'}),
    ('/api/recommendations/feedback', ['x']),
    ('/api/recommendations/feedback', {'recommendation_id': 'abc', 'feedback_type': 'positive'}),
    ('/api/recommendations/feedback', {'recommendation_id': 1, 'feedback_type': ['positive']}),
    ('/api/tasks', ['x']),
    ('/api/projects', ['x']),
    ('/api/search/supabase-semantic', ['x']),
    ('/api/auth/set-password', ['x']),
    ('/api/auth/set-password', {'new_password': 12345678, 'current_password': 1}),
    ('/api/ask', ['x']),
]


@pytest.mark.parametrize('path, body', AUTHED)
def test_signed_in_routes_refuse_a_wrong_shape(client, auth_headers, path, body):
    response = client.post(path, json=body, headers=auth_headers)
    assert response.status_code == 400, response.json


@pytest.mark.parametrize('path, body', [
    ('/api/auth/login', ['x']),
    ('/api/auth/login', {'username': 5, 'password': 'x'}),
    ('/api/auth/login', {'username': 'someone', 'password': ['x']}),
    ('/api/auth/register', ['x']),
    ('/api/auth/register', {'username': 'abc', 'email': 'a@example.com', 'password': 12345678}),
    ('/api/auth/check-username', ['x']),
    ('/api/auth/check-username', {'username': ['x']}),
    ('/api/auth/supabase-oauth', ['x']),
    ('/api/auth/supabase-oauth', {'access_token': {'a': 1}}),
])
def test_sign_in_routes_refuse_a_wrong_shape(client, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 400, response.json


def test_a_task_for_a_nonsense_project_is_not_found(client, auth_headers):
    response = client.post('/api/tasks', json={'project_id': {'a': 1}, 'title': 't'}, headers=auth_headers)
    assert response.status_code == 404


@pytest.mark.parametrize('title', [None, 5, ['x'], '  '])
def test_a_task_needs_a_title_that_is_text(client, auth_headers, app, test_user, title):
    from models import Project, Subtask, Task, db
    with app.app_context():
        project = Project(user_id=test_user['id'], title='p')
        db.session.add(project)
        db.session.flush()
        task = Task(project_id=project.id, title='kept')
        db.session.add(task)
        db.session.flush()
        subtask = Subtask(task_id=task.id, title='kept too')
        db.session.add(subtask)
        db.session.commit()
        project_id, task_id, subtask_id = project.id, task.id, subtask.id
    for method, path in (('POST', '/api/tasks'), ('PUT', f'/api/tasks/{task_id}'),
                         ('POST', f'/api/tasks/{task_id}/subtasks'), ('PUT', f'/api/tasks/subtasks/{subtask_id}')):
        response = client.open(path, method=method, json={'project_id': project_id, 'title': title}, headers=auth_headers)
        assert response.status_code == 400, (method, path, response.json)
    with app.app_context():
        assert [t.title for t in Task.query.filter_by(project_id=project_id)] == ['kept']
        assert [s.title for s in Subtask.query.filter_by(task_id=task_id)] == ['kept too']


def test_tags_that_are_not_text_do_not_break_the_save(client, auth_headers, app):
    from models import SavedContent
    response = client.post('/api/bookmarks', json={'url': 'https://example.com/tags', 'title': 't',
                                                   'tags': [1, 'go', None]}, headers=auth_headers)
    assert response.status_code == 201
    with app.app_context():
        assert SavedContent.query.filter_by(url='https://example.com/tags').one().tags == '1,go'


def test_one_bad_row_does_not_lose_the_import(client, auth_headers):
    rows = [{'url': 5}, {'url': 'https://example.com/a', 'title': ['x']}, 'x', {'url': 'https://example.com/ok', 'title': 'ok'}]
    response = client.post('/api/bookmarks/import', json=rows, headers=auth_headers)
    assert response.status_code == 200
    assert response.json['added'] == 1 and response.json['skipped'] == 3


def test_an_import_cleans_its_rows_as_a_single_save_does(client, auth_headers, app, test_user):
    from models import SavedContent
    rows = [{'url': 'https://example.com/folder', 'title': '(3) It&#39;s\x00 here', 'category': 'f' * 150},
            {'url': 'https://example.com/half-an-emoji', 'title': 'broken \ud83d'},
            {'url': 'https://example.com/\ud83d', 'title': 'broken address'}, {'url': 'http://[broken', 'title': 'x'},
            {'url': 'https://example.com/good', 'title': 'good'}]
    response = client.post('/api/bookmarks/import', json=rows, headers=auth_headers)
    assert response.status_code == 200
    assert (response.json['added'], response.json['skip_reasons']) == (2, {'invalid_format': 2, 'insert_failed': 1})
    with app.app_context():
        saved = SavedContent.query.filter_by(user_id=test_user['id'], url='https://example.com/folder').one()
        assert (saved.title, saved.category) == ("It's here", 'f' * 100)


def test_feedback_errors_say_what_is_wrong(client, auth_headers, app, test_user):
    from models import SavedContent, db
    with app.app_context():
        mine = SavedContent(user_id=test_user['id'], url='https://example.com/f', title='f')
        db.session.add(mine)
        db.session.commit()
        mine_id = mine.id

    def send(content_id, kind):
        return client.post('/api/recommendations/feedback', headers=auth_headers,
                           json={'recommendation_id': content_id, 'feedback_type': kind})
    assert send(mine_id, 'positive').status_code == 200
    assert send(mine_id, 'nonsense').status_code == 400
    assert send(99999999, 'positive').status_code == 404


def test_nul_characters_are_dropped(app):
    """SQLite stores them; Postgres refuses the whole row."""
    from core.request_body import json_object
    with app.test_request_context(json={'title': 'a\x00b', 'tags': ['\x00c'], 'nested': {'d': '\x00'}, 'n': 1}):
        assert json_object() == {'title': 'ab', 'tags': ['c'], 'nested': {'d': ''}, 'n': 1}
