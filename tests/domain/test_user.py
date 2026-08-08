import pytest

from app.domain.identity.user import Role, User


def test_create_generates_id_and_role():
    user = User.create(email="admin@example.com", password_hash="hashed", role=Role.ADMIN)
    assert user.id
    assert user.is_admin
    assert user.role is Role.ADMIN


def test_viewer_is_not_admin():
    user = User.create(email="viewer@example.com", password_hash="hashed", role=Role.VIEWER)
    assert not user.is_admin


def test_rejects_invalid_email():
    with pytest.raises(ValueError):
        User.create(email="not-an-email", password_hash="hashed", role=Role.VIEWER)
