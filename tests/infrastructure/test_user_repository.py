from app.domain.identity.user import Role, User
from app.infrastructure.persistence.user_repository import SqlAlchemyUserRepository


async def test_save_and_find_by_email_round_trips(session_factory):
    repo = SqlAlchemyUserRepository(session_factory)
    user = User.create(email="admin@example.com", password_hash="hashed", role=Role.ADMIN)
    await repo.save(user)

    loaded = await repo.find_by_email("admin@example.com")
    assert loaded is not None
    assert loaded.id == user.id
    assert loaded.role is Role.ADMIN


async def test_find_by_email_missing_returns_none(session_factory):
    repo = SqlAlchemyUserRepository(session_factory)
    assert await repo.find_by_email("nobody@example.com") is None


async def test_any_exists(session_factory):
    repo = SqlAlchemyUserRepository(session_factory)
    assert await repo.any_exists() is False

    await repo.save(User.create(email="a@example.com", password_hash="h", role=Role.VIEWER))
    assert await repo.any_exists() is True
