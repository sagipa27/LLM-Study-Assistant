import pytest

from app.application.use_cases.authenticate_user import AuthenticateUser, InvalidCredentialsError
from app.application.use_cases.create_user import CreateUser, UserAlreadyExistsError
from app.domain.identity.user import Role
from tests.application.fakes import FakePasswordHasher, FakeTokenService, FakeUserRepository


@pytest.fixture
def wiring():
    users = FakeUserRepository()
    hasher = FakePasswordHasher()
    tokens = FakeTokenService()
    return {
        "users": users,
        "create_user": CreateUser(users, hasher),
        "authenticate": AuthenticateUser(users, tokens, hasher),
        "tokens": tokens,
    }


async def test_authenticate_with_correct_credentials_issues_token(wiring):
    await wiring["create_user"].execute("admin@example.com", "s3cret123", Role.ADMIN)

    result = await wiring["authenticate"].execute("admin@example.com", "s3cret123")

    assert result.role == "admin"
    payload = wiring["tokens"].verify(result.token)
    assert payload.email == "admin@example.com"


async def test_authenticate_with_wrong_password_fails(wiring):
    await wiring["create_user"].execute("admin@example.com", "s3cret123", Role.ADMIN)

    with pytest.raises(InvalidCredentialsError):
        await wiring["authenticate"].execute("admin@example.com", "wrong-password")


async def test_authenticate_unknown_user_fails(wiring):
    with pytest.raises(InvalidCredentialsError):
        await wiring["authenticate"].execute("nobody@example.com", "whatever")


async def test_create_user_rejects_duplicate_email(wiring):
    await wiring["create_user"].execute("admin@example.com", "s3cret123", Role.ADMIN)
    with pytest.raises(UserAlreadyExistsError):
        await wiring["create_user"].execute("admin@example.com", "other-password", Role.VIEWER)
