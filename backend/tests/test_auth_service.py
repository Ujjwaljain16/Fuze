import pytest
from unittest.mock import MagicMock
from services.auth_service import AuthService
from uow.unit_of_work import UnitOfWork

@pytest.fixture
def mock_uow():
    uow = MagicMock(spec=UnitOfWork)
    uow.users = MagicMock()
    return uow


def test_registration_normalization(mock_uow):
    """Verify that registration normalizes inputs before adding to repo"""
    service = AuthService(mock_uow)

    service.register("  MixedCaseUser  ", "  TEST@EXAMPLE.COM  ", "Password123!")

    # Get the user object passed to uow.users.add
    added_user = mock_uow.users.add.call_args[0][0]

    assert added_user.username == "mixedcaseuser"
    assert added_user.email == "test@example.com"
    assert added_user.password_hash.startswith("$2b$") # Should be bcrypt
