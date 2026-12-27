import pytest
from unittest.mock import MagicMock, patch
from core import cache_keys
from services.cache_invalidation_service import CacheInvalidationService


@pytest.mark.unit
def test_cache_invalidation_targeted_keys():
    mock_redis = MagicMock()
    service = CacheInvalidationService(redis_cache=mock_redis)

    with patch('utils.content_version.bump_content_version') as content, \
         patch('utils.content_version.bump_lists_version') as lists:
        assert service.invalidate_user_cache(user_id=42) is True
    content.assert_called_once_with(42)
    lists.assert_called_once_with(42)
    # One command for all the single keys, and no search through everybody's keys.
    mock_redis.delete_cache.assert_called_once_with(*cache_keys.user_summary_keys(42))
    mock_redis.invalidate_query_cache.assert_not_called()


@pytest.mark.unit
def test_invalidate_all_cache_confirmation_guard():
    mock_redis = MagicMock()
    service = CacheInvalidationService(redis_cache=mock_redis)

    # Calling without confirm=True is blocked
    res_blocked = service.invalidate_all_cache()
    assert res_blocked is False
    assert mock_redis.invalidate_all_recommendations.call_count == 0

    # Calling with confirm=True executes
    res_confirmed = service.invalidate_all_cache(confirm=True)
    assert res_confirmed is True
    assert mock_redis.invalidate_all_recommendations.call_count == 1


@pytest.mark.unit
def test_cache_invalidation_hooks():
    mock_redis = MagicMock()
    service = CacheInvalidationService(redis_cache=mock_redis)

    assert service.after_content_save(content_id=1, user_id=2) is True
    assert service.after_project_save(project_id=10, user_id=2) is True
    assert service.after_task_save(task_id=100, user_id=2) is True


@pytest.mark.unit
def test_a_task_change_clears_only_what_lists_tasks():
    """Ticking a subtask used to scan all of Redis three times and throw the user's recommendations away."""
    mock_redis = MagicMock()
    with patch('utils.content_version.bump_content_version') as bump, \
         patch('utils.content_version.bump_lists_version') as lists:
        CacheInvalidationService(redis_cache=mock_redis)._invalidate_task_lists(2)
    lists.assert_called_once_with(2)
    mock_redis.delete_cache.assert_called_once()
    mock_redis.invalidate_recommendation_cache.assert_not_called()
    bump.assert_not_called()
