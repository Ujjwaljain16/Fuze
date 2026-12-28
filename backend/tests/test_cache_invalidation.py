"""Every cache that a write can make stale is the key that invalidation actually clears."""
from unittest.mock import patch

from core import cache_keys


def test_user_invalidation_clears_the_keys_readers_use(patch_redis_for_tests):
    from services.cache_invalidation_service import CacheInvalidationService
    fake = patch_redis_for_tests
    pages = lambda user: {cache_keys.bookmarks_page(user, 1, 20, '', ''), cache_keys.projects_page(user, 1, 10, True)}  # noqa: E731
    mine, other = pages(5), pages(6)
    for key in (cache_keys.profile(5), cache_keys.dashboard_summary(5), cache_keys.dashboard_stats(5), cache_keys.profile(6)):
        fake.store[key] = {'cached': True}
    assert CacheInvalidationService(fake).invalidate_user_cache(5)
    assert fake.store == {cache_keys.profile(6): {'cached': True}}  # only user 5's caches went
    assert not pages(5) & mine              # nobody asks for user 5's old pages again
    assert pages(6) == other


def test_delete_all_clears_the_import_dedupe_cache_immediately(client, auth_headers, test_user):
    with patch('services.cache_invalidation_service.cache_invalidator.invalidate_user_cache') as invalidate:
        response = client.delete('/api/bookmarks/all', headers=auth_headers)
    assert response.status_code == 200
    invalidate.assert_called_once_with(test_user['id'])


def test_a_deleted_bookmark_is_gone_from_the_list_before_the_background_work_runs(app, client, auth_headers, test_user):
    from models import SavedContent, db
    with app.app_context():
        bookmark = SavedContent(user_id=test_user['id'], url='https://example.com/gone', title='Gone')
        db.session.add(bookmark)
        db.session.commit()
        bookmark_id = bookmark.id
    before = cache_keys.bookmarks_page(test_user['id'], 1, 20, '', '')
    with patch('services.cache_invalidation_service._dispatch_async'):
        assert client.delete(f'/api/bookmarks/{bookmark_id}', headers=auth_headers).status_code == 200
    assert cache_keys.bookmarks_page(test_user['id'], 1, 20, '', '') != before


def test_invalidation_from_rq_jobs_runs_inline():
    """RQ work horses exit with os._exit(): background-thread invalidations never ran."""
    from services import cache_invalidation_service as cis
    ran = []
    with patch.object(cis, '_in_rq_job', return_value=True), \
         patch.object(cis._invalidation_executor, 'submit') as submit:
        cis._dispatch_async('t', lambda: ran.append(True))
    submit.assert_not_called()
    assert ran == [True]
