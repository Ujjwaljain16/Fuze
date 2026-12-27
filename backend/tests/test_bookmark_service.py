import pytest
from unittest.mock import MagicMock
from models import SavedContent
from services.bookmark_service import BookmarkService


@pytest.mark.unit
def test_bookmark_service_invariants_and_events():
    mock_uow = MagicMock()
    mock_uow.bookmarks.count_for_user.return_value = 0
    service = BookmarkService(mock_uow)

    # 1. Validation error on missing URL
    with pytest.raises(ValueError) as exc_info:
        service.create_bookmark(user_id=1, url="")
    assert "URL is required" in str(exc_info.value)

    # 2. Duplicate URL protection
    existing_bookmark = SavedContent(id=10, user_id=1, url="https://example.com/duplicate")
    mock_uow.bookmarks.get_by_url.return_value = existing_bookmark

    res = service.create_bookmark(user_id=1, url="https://example.com/duplicate")
    assert res.id == 10
    # Ensure add and emit were NOT called for duplicate!
    assert mock_uow.bookmarks.add.call_count == 0
    assert mock_uow.emit.call_count == 0

    # 3. Create Bookmark emits BookmarkCreated
    mock_uow.bookmarks.get_by_url.return_value = None
    created = service.create_bookmark(user_id=1, url="https://example.com/new", title="New Title")
    assert mock_uow.bookmarks.add.call_count == 1
    assert mock_uow.emit.call_count == 1
    event = mock_uow.emit.call_args[0][0]
    assert event.__class__.__name__ == 'BookmarkCreated'

    # 4. Delete Bookmark emits BookmarkDeleted
    mock_uow.emit.reset_mock()
    service.delete_bookmark(created)
    assert mock_uow.bookmarks.delete.call_count == 1
    assert mock_uow.emit.call_count == 1
    del_event = mock_uow.emit.call_args[0][0]
    assert del_event.__class__.__name__ == 'BookmarkDeleted'


def test_stats_beside_the_save_form(client, auth_headers, app, test_user):
    from datetime import datetime, timedelta
    from sqlalchemy import event
    from models import SavedContent, db
    now = datetime.utcnow()
    with app.app_context():
        db.session.add_all([
            SavedContent(user_id=test_user['id'], url=f'https://e.com/{i}', title='t', saved_at=now - timedelta(days=days),
                         scrape_status='SUCCESS', embedding_status='SUCCESS', analysis_status=analysis)
            for i, (days, analysis) in enumerate([(1, 'SUCCESS'), (2, 'PENDING'), (20, 'SUCCESS'), (40, 'SUCCESS')])])
        db.session.commit()
        queries = []
        listener = lambda conn, cursor, statement, *args: queries.append(statement)  # noqa: E731
        event.listen(db.engine, 'before_cursor_execute', listener)
        try:
            stats = client.get('/api/bookmarks/dashboard/stats', headers=auth_headers).json
        finally:
            event.remove(db.engine, 'before_cursor_execute', listener)
    assert stats == {'total_bookmarks': {'value': 4}, 'weekly_saves': {'value': 2}, 'success_rate': {'value': 75}}
    assert len([q for q in queries if 'saved_content' in q]) == 1

    # The dashboard shows the same number under the same name.
    summary = client.get('/api/dashboard/summary', headers=auth_headers).json
    assert summary['stats']['success_rate']['value'] == 75
