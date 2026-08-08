import logging
from functools import lru_cache
from typing import Any, Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.shared.phone_number import PhoneNumber

logger = logging.getLogger(__name__)

# Deliberate, non-secret dev-mode placeholders (bandit: not real credentials).
# _check_secrets() below hard-fails startup if either is still in use under
# ENVIRONMENT=production.
_DEFAULT_JWT_SECRET = "dev-secret-change-me-please-use-something-longer-in-prod"  # nosec B105
_DEFAULT_ADMIN_PASSWORD = "change-me-please"  # nosec B105
_MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Environment — gates the "insecure default" checks below (A05: Security Misconfiguration)
    environment: Literal["development", "production"] = "development"

    # Port the app listens on. Honoured by scripts/entrypoint.sh; the brief's
    # .env.example lists it, so it is configurable rather than hard-coded.
    port: int = 8000

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/app.db"
    run_migrations_on_startup: bool = True
    # Connection pooling (ignored for SQLite, which has no server-side pool).
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_recycle_seconds: int = 1800

    # Auth
    jwt_secret: str = _DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    # ADMIN_USERNAME is accepted as an alias, since the brief's example uses it.
    admin_email: str = Field(
        default="admin@example.com", validation_alias=AliasChoices("ADMIN_EMAIL", "ADMIN_USERNAME")
    )
    admin_password: str = _DEFAULT_ADMIN_PASSWORD

    # How the reply reaches the student.
    #   async — ack the webhook immediately, generate and send via the REST API
    #           on a background worker. No LLM latency in the request path, but
    #           it needs send credentials and a deliverable route.
    #   twiml — generate during the request and return
    #           <Response><Message>…</Message></Response>; Twilio delivers it.
    #           No outbound API call at all, so it works on a trial account with
    #           no send credentials — at the cost of doing the LLM call inside
    #           Twilio's request timeout.
    reply_mode: Literal["async", "twiml"] = "async"

    # Selects the SMS adapter explicitly. "auto" (the default) keeps the
    # original behaviour — Twilio when credentials are present, console
    # otherwise — while "twilio"/"mock" force the choice, which makes a
    # misconfiguration fail loudly instead of silently logging replies.
    sms_provider: Literal["auto", "twilio", "mock"] = "auto"

    # Twilio
    twilio_account_sid: str | None = None
    # TWILIO_PHONE_NUMBER is the name used in the brief's example.
    twilio_from_number: str | None = Field(
        default=None, validation_alias=AliasChoices("TWILIO_FROM_NUMBER", "TWILIO_PHONE_NUMBER")
    )
    # Preferred credential for OUTBOUND sending: individually revocable, and
    # leaking it does not compromise the whole account.
    twilio_api_key_sid: str | None = None
    twilio_api_key_secret: str | None = None
    # Still required even when an API key is used, because Twilio signs INBOUND
    # webhooks with the account Auth Token — there is no API-key equivalent for
    # request validation. Without it, signature checking is skipped entirely.
    twilio_auth_token: str | None = None
    # Enable ONLY when running behind a proxy/tunnel (ngrok, ALB, nginx) that
    # overwrites X-Forwarded-*. Required for Twilio signature validation there,
    # because Twilio signs the public URL, not the internal one. Enabling it on
    # a directly-exposed service lets a caller forge the URL their signature is
    # validated against.
    trust_proxy_headers: bool = False

    # LLM
    llm_provider: str = "mock"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 10.0
    llm_max_retries: int = 2
    # Caps the tutor's reply. SMS replies are short by design, and an uncapped
    # completion is billed and waited on in full even though anything past the
    # SMS limit is discarded. ~160 tokens comfortably covers a 300-char answer.
    openai_max_reply_tokens: int = 160
    # The topic classifier returns a single label, so it runs on a cheap model
    # with a tiny budget at temperature 0 — deterministic, and it keeps the
    # second call from doubling latency and cost per message.
    openai_moderation_model: str = "gpt-4o-mini"

    # Prompt / conversation policy
    conversation_history_window: int = 10
    system_prompt: str = (
        "You are a patient study assistant helping a student over SMS. "
        "Explain concepts clearly and concisely, and prefer guiding the student "
        "to the answer over simply giving it. Keep replies under 300 characters."
    )

    # Content moderation / topic scoping
    # The deterministic layer (crisis + prompt-injection detection) is always on.
    # This toggle only controls the LLM topic classifier, which costs one extra
    # model call per inbound message.
    # Off by default: the service answers general questions, matching the brief's
    # own example ("How do I reset my password?"). Enable for an e-learning
    # deployment where refusing off-topic questions is the desired behaviour.
    # Crisis and prompt-injection detection run regardless.
    topic_scoping_enabled: bool = False
    allowed_subjects: list[str] = [
        "Mathematics",
        "Physics, Chemistry and Biology",
        "History and Geography",
        "Literature, reading and writing",
        "Languages",
        "Computer science and programming",
        "Study skills, revision technique and exam preparation",
    ]
    # Safeguarding response sent when a message looks like a self-harm or abuse
    # disclosure. MUST be set to the operator's real regional resource before
    # launch — the built-in default is deliberately generic and names no helpline.
    crisis_resource_text: str | None = None

    # Misc
    log_level: str = "INFO"
    rate_limit_per_minute: int = 10
    login_rate_limit_per_minute: int = 5

    # Web security (A05): restrictive by default, opened up explicitly via env vars.
    allowed_hosts: list[str] = ["*"]
    allowed_origins: list[str] = []

    @model_validator(mode="before")
    @classmethod
    def _strip_whitespace(cls, data: Any) -> Any:
        """Trims surrounding whitespace from every string setting.

        Guards against CRLF env files: docker compose passes `env_file` values
        through verbatim, so a file authored on Windows yields `admin1234\\r`.
        The app then seeds a password nobody can type, and login fails with a
        completely unrelated-looking 401. Same hazard for tokens and URLs.
        """
        if isinstance(data, dict):
            return {
                key: value.strip() if isinstance(value, str) else value
                for key, value in data.items()
            }
        return data

    def twilio_send_credentials(self) -> tuple[str, str] | None:
        """HTTP Basic pair for the REST API, preferring an API key over the
        account Auth Token. Returns None when neither is configured."""
        if self.twilio_api_key_sid and self.twilio_api_key_secret:
            return self.twilio_api_key_sid, self.twilio_api_key_secret
        if self.twilio_account_sid and self.twilio_auth_token:
            return self.twilio_account_sid, self.twilio_auth_token
        return None

    @model_validator(mode="after")
    def _check_from_number_is_e164(self) -> "Settings":
        """Catch a malformed sending number at boot rather than at send time.

        Twilio rejects a non-E.164 `From` with error 21606 ("not a valid,
        SMS-capable Twilio phone number"), which reads like the number is wrong
        or unprovisioned — sending you to the console instead of to the missing
        `+` in your .env. Dropping the plus is an easy mistake to make by hand.
        """
        if self.twilio_from_number:
            try:
                PhoneNumber(self.twilio_from_number)
            except ValueError as exc:
                raise ValueError(
                    f"TWILIO_FROM_NUMBER must be E.164, e.g. +4915888623971 "
                    f"(got {self.twilio_from_number!r}). {exc}"
                ) from exc
        return self

    @model_validator(mode="after")
    def _check_secrets(self) -> "Settings":
        if self.environment == "production":
            if self.jwt_secret == _DEFAULT_JWT_SECRET:
                raise ValueError(
                    "JWT_SECRET is still the insecure default — set a real secret "
                    "before running with ENVIRONMENT=production"
                )
            if self.admin_password == _DEFAULT_ADMIN_PASSWORD:
                raise ValueError(
                    "ADMIN_PASSWORD is still the insecure default — set a real password "
                    "before running with ENVIRONMENT=production"
                )
            if self.allowed_hosts == ["*"]:
                raise ValueError(
                    "ALLOWED_HOSTS is still '*' — set explicit host(s) before running "
                    "with ENVIRONMENT=production"
                )
        elif self.jwt_secret == _DEFAULT_JWT_SECRET or self.admin_password == (
            _DEFAULT_ADMIN_PASSWORD
        ):
            logger.warning(
                "Using default JWT_SECRET/ADMIN_PASSWORD — fine for local dev, "
                "never for production (set ENVIRONMENT=production to enforce this)."
            )

        if len(self.jwt_secret) < _MIN_JWT_SECRET_LENGTH:
            logger.warning(
                "JWT_SECRET is shorter than %d characters — weak against brute force.",
                _MIN_JWT_SECRET_LENGTH,
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
