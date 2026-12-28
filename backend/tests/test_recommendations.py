"""
Unit tests for recommendations blueprint
"""
import pytest
from unittest.mock import patch

@pytest.mark.unit
@pytest.mark.requires_db
class TestRecommendations:
    """Test recommendation endpoints"""
    
    def test_get_recommendations_success(self, client, auth_headers, test_user, app):
        """Test getting recommendations successfully"""
        from models import db, SavedContent
        
        with app.app_context():
            # Create some saved content for recommendations
            for i in range(5):
                bookmark = SavedContent(
                    user_id=test_user['id'],
                    url=f'https://example.com/{i}',
                    title=f'Content {i}',
                    extracted_text=f'Content about topic {i}',
                    quality_score=8
                )
                db.session.add(bookmark)
            db.session.commit()
        
        fake = {"results": [
            {"id": 1, "title": "Rec 1", "url": "https://example.com/1", "score": 90.0, "confidence": 90.0,
             "reason": "Matches what you're working on", "basic_summary": "Summary 1", "content_type": "tutorial",
             "difficulty": "intermediate", "technologies": ["Python"], "key_concepts": ["concept1"],
             "quality_score": 8, "engine_used": "intent_engine", "metadata": {}},
        ], "intent": {"intent_source": "context"}, "cached": False}
        with patch('ml.intent_engine.engine.recommend', return_value=fake) as rec:
            response = client.post('/api/recommendations/unified-orchestrator',
                                 json={
                                     'title': 'Test Project',
                                     'technologies': 'Python, Flask',
                                     'description': 'Test description'
                                 },
                                 headers=auth_headers)

            assert response.status_code == 200
            data = response.json
            assert data['recommendations'][0]['id'] == 1
            assert data['engine_used'] == 'intent_engine'
            # without a project/task, the request text is the query
            assert rec.call_args.kwargs['query'] == 'Test Project. Test description. Python, Flask'

    def test_get_recommendations_no_content(self, client, auth_headers):
        """Test getting recommendations with no saved content"""
        response = client.post('/api/recommendations/unified-orchestrator',
                             json={
                                 'title': 'Test Project',
                                 'technologies': 'Python'
                             },
                             headers=auth_headers)
        
        # Should still return 200, but with empty or limited recommendations
        assert response.status_code in [200, 404]
    
    def test_get_engine_status(self, client, auth_headers):
        """Open to anyone, it loaded the embedding model and said whether the server had a Gemini key."""
        assert client.get('/api/recommendations/status').status_code == 401
        with patch('utils.embedding_utils.get_embedding_model') as load_model:
            response = client.get('/api/recommendations/status', headers=auth_headers)
        assert response.json == {'unified_orchestrator_available': True}
        load_model.assert_not_called()



def test_task_and_subtask_context_reach_the_engine(client, auth_headers):
    fake = {"results": [], "intent": {}, "cached": False}
    with patch('ml.intent_engine.engine.recommend', return_value=fake) as rec:
        resp = client.post('/api/recommendations/unified-orchestrator', json={
            'title': 'Auth', 'description': 'add login', 'project_id': '7', 'task_id': 12, 'subtask_id': 'bad'
        }, headers=auth_headers)
    assert resp.status_code == 200
    kw = rec.call_args.kwargs
    assert (kw['project_id'], kw['task_id'], kw['subtask_id']) == (7, 12, None)
    # with a project/task, the stored context is the intent, not the echoed request text
    assert kw['query'] == ''


def test_a_list_of_interests_is_searched_one_interest_at_a_time(client, auth_headers, test_user):
    fake = {"results": [], "intent": {"interests": ["React", "python"]}, "cached": False}
    with patch('ml.intent_engine.engine.recommend_interests', return_value=fake) as by_interest, \
         patch('ml.intent_engine.engine.recommend') as single:
        resp = client.post('/api/recommendations/unified-orchestrator', json={
            'title': 'General', 'interests': ['React', ' python ', 'react', ''], 'max_recommendations': 7
        }, headers=auth_headers)
    assert resp.status_code == 200
    single.assert_not_called()
    args, kwargs = by_interest.call_args
    assert args[1] == test_user['id'] and args[2] == ['React', 'python']      # cleaned: trimmed, no duplicates
    assert kwargs['limit'] == 7


def test_a_project_ignores_the_interests_list(client, auth_headers):
    fake = {"results": [], "intent": {}, "cached": False}
    with patch('ml.intent_engine.engine.recommend', return_value=fake) as single, \
         patch('ml.intent_engine.engine.recommend_interests') as by_interest:
        resp = client.post('/api/recommendations/unified-orchestrator', json={
            'project_id': 3, 'interests': ['React']}, headers=auth_headers)
    assert resp.status_code == 200
    by_interest.assert_not_called()
    assert single.call_args.kwargs['project_id'] == 3


def test_interests_that_are_not_a_list_fall_back_to_the_text_request(client, auth_headers):
    fake = {"results": [], "intent": {}, "cached": False}
    with patch('ml.intent_engine.engine.recommend', return_value=fake) as single, \
         patch('ml.intent_engine.engine.recommend_interests') as by_interest:
        resp = client.post('/api/recommendations/unified-orchestrator', json={
            'title': 'Go', 'interests': 'React, python'}, headers=auth_headers)
    assert resp.status_code == 200
    by_interest.assert_not_called()
    assert single.call_args.kwargs['query'] == 'Go'      # a string is not a list of interests: ignored



@pytest.mark.parametrize('path', ['suggested-contexts', 'recent-contexts'])
def test_context_lists_need_a_valid_login(client, path):
    """These answered 500 to a missing or expired token, so the app never refreshed the session."""
    assert client.get(f'/api/recommendations/{path}').status_code == 401
    bad = client.get(f'/api/recommendations/{path}', headers={'Authorization': 'Bearer not.a.token'})
    assert bad.status_code in (401, 422)


def test_an_explanation_of_something_that_is_not_there_spends_no_allowance(client, auth_headers, app, test_user):
    from models import SavedContent, db
    with app.app_context():
        mine = SavedContent(user_id=test_user['id'], url='https://example.com/explain', title='Rust ownership')
        db.session.add(mine)
        db.session.commit()
        mine_id = mine.id

    def ask(content_id):
        with patch('services.multi_user_api_manager.get_user_api_key', return_value='key') as key, \
             patch('ml.intent_engine.explain.generate_explanation', return_value='It helps.'):
            response = client.post('/api/recommendations/generate-context', headers=auth_headers,
                                   json={'recommendation_id': content_id, 'context': {'title': 'learn rust'}})
        return response.status_code, key.call_count
    assert ask(mine_id + 1000) == (404, 0)
    assert ask(mine_id) == (200, 1)
