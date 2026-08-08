import pytest

from app.application.use_cases.create_user import CreateUser, WeakPasswordError
from app.domain.identity.user import Role
from tests.application.fakes import FakePasswordHasher, FakeUserRepository


@pytest.fixture
def create_user() -> CreateUser:
    return CreateUser(FakeUserRepository(), FakePasswordHasher())


async def test_rejects_short_password(create_user: CreateUser):
    with pytest.raises(WeakPasswordError):
        await create_user.execute("user@example.com", "short1", Role.VIEWER)


async def test_rejects_common_password(create_user: CreateUser):
    with pytest.raises(WeakPasswordError):
        await create_user.execute("user@example.com", "password1", Role.VIEWER)


async def test_accepts_reasonable_password(create_user: CreateUser):
    user = await create_user.execute("user@example.com", "correct-horse-battery", Role.VIEWER)
    assert user.email == "user@example.com"
