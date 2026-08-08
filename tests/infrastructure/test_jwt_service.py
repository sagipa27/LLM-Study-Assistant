import time

import pytest

from app.application.ports.token_service import InvalidTokenError
from app.domain.identity.user import Role, User
from app.infrastructure.auth.jwt_service import JwtTokenService


def test_issue_and_verify_round_trip():
    service = JwtTokenService(secret="test-secret", algorithm="HS256", expire_minutes=60)
    user = User.create(email="admin@example.com", password_hash="hashed", role=Role.ADMIN)

    token = service.issue(user)
    payload = service.verify(token)

    assert payload.user_id == user.id
    assert payload.email == "admin@example.com"
    assert payload.role is Role.ADMIN


def test_verify_rejects_garbage_token():
    service = JwtTokenService(secret="test-secret", algorithm="HS256", expire_minutes=60)
    with pytest.raises(InvalidTokenError):
        service.verify("not-a-real-token")


def test_verify_rejects_token_signed_with_different_secret():
    issuer = JwtTokenService(secret="secret-a", algorithm="HS256", expire_minutes=60)
    verifier = JwtTokenService(secret="secret-b", algorithm="HS256", expire_minutes=60)
    user = User.create(email="admin@example.com", password_hash="hashed", role=Role.ADMIN)

    token = issuer.issue(user)
    with pytest.raises(InvalidTokenError):
        verifier.verify(token)


def test_verify_rejects_expired_token():
    service = JwtTokenService(secret="test-secret", algorithm="HS256", expire_minutes=0)
    user = User.create(email="admin@example.com", password_hash="hashed", role=Role.ADMIN)
    token = service.issue(user)

    time.sleep(1)
    with pytest.raises(InvalidTokenError):
        service.verify(token)
