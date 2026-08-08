from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.identity.user import Role, User
from app.infrastructure.persistence.models import UserModel


class SqlAlchemyUserRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def find_by_email(self, email: str) -> User | None:
        async with self._session_factory() as session:
            stmt = select(UserModel).where(UserModel.email == email)
            model = (await session.execute(stmt)).scalar_one_or_none()
            return self._to_domain(model) if model else None

    async def save(self, user: User) -> None:
        async with self._session_factory() as session:
            async with session.begin():
                existing = await session.get(UserModel, user.id)
                if existing is None:
                    session.add(
                        UserModel(
                            id=user.id,
                            email=user.email,
                            password_hash=user.password_hash,
                            role=user.role.value,
                        )
                    )
                else:
                    existing.email = user.email
                    existing.password_hash = user.password_hash
                    existing.role = user.role.value

    async def any_exists(self) -> bool:
        async with self._session_factory() as session:
            count = await session.scalar(select(func.count()).select_from(UserModel))
            return bool(count)

    def _to_domain(self, model: UserModel) -> User:
        return User(
            id=model.id,
            email=model.email,
            password_hash=model.password_hash,
            role=Role(model.role),
        )
