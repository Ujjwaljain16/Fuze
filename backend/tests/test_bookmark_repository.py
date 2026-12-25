import pytest
from models import SavedContent, db
from repositories.bookmark_repository import BookmarkRepository


@pytest.mark.unit
@pytest.mark.requires_db
def test_bookmark_repository_crud(test_user, app):
    with app.app_context():
        repo = BookmarkRepository(db.session)

        # 1. Create / Add
        bookmark = SavedContent(
            user_id=test_user['id'],
            url='https://github.com/openai/gpt-4',
            title='GPT-4 Repository',
            category='ai'
        )
        repo.add(bookmark)
        db.session.commit()

        # 2. Get by ID (using session.get)
        fetched = repo.get_by_id(bookmark.id)
        assert fetched is not None
        assert fetched.title == 'GPT-4 Repository'

        # 3. The same page saved differently, with exact boundary checks
        similar = repo.get_variants_of_page(test_user['id'], 'https://github.com/openai/gpt-4')
        assert len(similar) == 1

        # False positive check: https://github.com/openai/gpt-45 should NOT match https://github.com/openai/gpt-4
        bookmark2 = SavedContent(
            user_id=test_user['id'],
            url='https://github.com/openai/gpt-45',
            title='GPT-45'
        )
        repo.add(bookmark2)
        db.session.commit()

        similar_strict = repo.get_variants_of_page(test_user['id'], 'https://github.com/openai/gpt-4')
        assert len(similar_strict) == 1
        assert similar_strict[0].url == 'https://github.com/openai/gpt-4'


def test_only_the_page_itself_is_compared_for_duplicates(app, test_user):
    """Saving a site's home page used to load every bookmark the user had on that site."""
    from models import SavedContent, db
    from repositories.bookmark_repository import BookmarkRepository
    same = ['https://e.com/a_b', 'https://e.com/a_b/', 'https://e.com/a_b?utm_source=x', 'https://e.com/a_b/?q=1',
            'https://e.com/a_b#top', 'https://e.com', 'https://e.com/', 'https://e.com/?ref=x']
    other = ['https://e.com/a_b/c', 'https://e.com/aXb', 'https://e.com/a_bc', 'https://e.community/']
    with app.app_context():
        db.session.add_all([SavedContent(user_id=test_user['id'], url=u, title='t') for u in same + other])
        db.session.commit()
        repo = BookmarkRepository(db.session)
        assert {b.url for b in repo.get_variants_of_page(test_user['id'], 'https://e.com/a_b')} == set(same[:5])
        assert {b.url for b in repo.get_variants_of_page(test_user['id'], 'https://e.com')} == set(same[5:])
