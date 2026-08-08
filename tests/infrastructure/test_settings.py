import pytest
from pydantic import ValidationError

from app.settings import Settings


def _settings(**overrides) -> Settings:
    # _env_file=None: isolate from any ambient .env / OS env vars so these tests
    # are deterministic regardless of what's configured on the machine running them.
    return Settings(_env_file=None, **overrides)  # type: ignore[call-arg, arg-type]


def test_production_rejects_default_jwt_secret():
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        _settings(environment="production", admin_password="a-real-password")


def test_production_rejects_default_admin_password():
    with pytest.raises(ValidationError, match="ADMIN_PASSWORD"):
        _settings(
            environment="production",
            jwt_secret="a-real-32-character-or-longer-secret-value",
        )


def test_production_rejects_wildcard_allowed_hosts():
    with pytest.raises(ValidationError, match="ALLOWED_HOSTS"):
        _settings(
            environment="production",
            jwt_secret="a-real-32-character-or-longer-secret-value",
            admin_password="a-real-password",
        )


def test_production_accepts_real_config():
    settings = _settings(
        environment="production",
        jwt_secret="a-real-32-character-or-longer-secret-value",
        admin_password="a-real-password",
        allowed_hosts=["api.example.com"],
    )
    assert settings.environment == "production"


def test_development_allows_defaults():
    settings = _settings()
    assert settings.environment == "development"
    assert settings.allowed_hosts == ["*"]
