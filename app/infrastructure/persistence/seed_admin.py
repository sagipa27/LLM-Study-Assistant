"""Seeds the initial admin user from ADMIN_EMAIL/ADMIN_PASSWORD, if none exists yet.

Run as a module: `python -m app.infrastructure.persistence.seed_admin`.
"""

import asyncio
import logging

from app.application.use_cases.create_user import CreateUser
from app.domain.identity.user import Role
from app.infrastructure.auth.password_hasher import BcryptPasswordHasher
from app.infrastructure.persistence.database import get_session_factory
from app.infrastructure.persistence.user_repository import SqlAlchemyUserRepository
from app.settings import get_settings

logger = logging.getLogger(__name__)


async def seed_admin() -> None:
    settings = get_settings()
    user_repository = SqlAlchemyUserRepository(get_session_factory())

    if await user_repository.any_exists():
        logger.info("seed_admin: a user already exists, skipping")
        return

    create_user = CreateUser(user_repository, BcryptPasswordHasher())
    await create_user.execute(settings.admin_email, settings.admin_password, Role.ADMIN)
    logger.info("seed_admin: created initial admin user %s", settings.admin_email)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(seed_admin())
