"""A CRLF .env file makes docker compose hand the container `admin1234\\r`.
The app then seeds a password nobody can type and login fails with a 401 that
looks unrelated to line endings. Settings must not be that fragile."""

from app.settings import Settings


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def test_carriage_returns_are_stripped_from_credentials():
    settings = _settings(admin_password="admin1234\r", admin_email="admin@email.com\r")
    assert settings.admin_password == "admin1234"
    assert settings.admin_email == "admin@email.com"


def test_carriage_returns_are_stripped_from_twilio_credentials():
    settings = _settings(
        twilio_account_sid="AC123\r",
        twilio_api_key_sid="SK456\r",
        twilio_api_key_secret="secret\r",
        twilio_from_number="+15551234567\r",
    )
    assert settings.twilio_send_credentials() == ("SK456", "secret")
    assert settings.twilio_from_number == "+15551234567"


def test_stray_whitespace_is_stripped_from_the_database_url():
    settings = _settings(database_url="  sqlite+aiosqlite:///./data/app.db\r\n  ")
    assert settings.database_url == "sqlite+aiosqlite:///./data/app.db"


def test_normal_values_are_unchanged():
    settings = _settings(admin_password="admin1234")
    assert settings.admin_password == "admin1234"
