import pytest
from models import db
from repositories.user_repository import UserRepository


@pytest.mark.unit
@pytest.mark.requires_db
def test_user_repository_operations(test_user, app):
    with app.app_context():
        repo = UserRepository(db.session)

        # 1. Fetch by ID (session.get)
        user = repo.get_by_id(test_user['id'])
        assert user is not None
        assert user.username == test_user['username']

        # 2. Batch candidate username deduplication
        existing = repo.get_existing_usernames([
            test_user['username'],
            test_user['username'].upper(),
            '  ' + test_user['username'] + '  ',
            'non_existent_123'
        ])
        assert len(existing) == 1
        assert test_user['username'].lower() in existing

        # 3. Identifier lookup
        found_by_email = repo.get_by_identifier(test_user['email'].upper())
        assert found_by_email is not None
        assert found_by_email.id == test_user['id']
