import pytest
from httpx import ASGITransport, AsyncClient

from app.application.services.prompt_builder import PromptBuilder
from app.application.use_cases.authenticate_user import AuthenticateUser
from app.application.use_cases.create_user import CreateUser
from app.application.use_cases.generate_reply import GenerateReply
from app.application.use_cases.handle_delivery_status import HandleDeliveryStatus
from app.application.use_cases.handle_feedback import HandleFeedback
from app.application.use_cases.handle_help import HandleHelp
from app.application.use_cases.handle_inbound_sms import HandleInboundSms
from app.application.use_cases.handle_opt_in import HandleOptIn
from app.application.use_cases.handle_opt_out import HandleOptOut
from app.application.use_cases.send_reply import SendReply
from app.infrastructure.auth.jwt_service import JwtTokenService
from app.infrastructure.auth.password_hasher import BcryptPasswordHasher
from app.infrastructure.llm.mock_client import MockLlmClient
from app.infrastructure.queue.inline_queue import InlineMessageQueue
from app.infrastructure.rate_limiter import InMemoryRateLimiter
from app.infrastructure.sms.collecting_provider import CollectingSmsProvider
from app.interface.http import deps
from app.main import app
from app.settings import Settings
from tests.application.fakes import (
    FakeContentModerator,
    FakeConversationRepository,
    FakeMessageQueue,
    FakeSmsProvider,
    FakeUserRepository,
)


@pytest.fixture
def test_settings() -> Settings:
    # _env_file=None: never read the developer's .env. Without it the suite
    # inherits local configuration and quietly tests something else — setting
    # REPLY_MODE=twiml locally, for instance, routed the webhook down the TwiML
    # path and broke an unrelated assertion about the SMS provider.
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        twilio_auth_token=None,
        jwt_secret="test-secret-for-e2e-tests-only-not-for-prod-use",
    )


@pytest.fixture
def wiring(test_settings: Settings):
    conversation_repo = FakeConversationRepository()
    user_repo = FakeUserRepository()
    sms = FakeSmsProvider()
    llm = MockLlmClient()
    queue = FakeMessageQueue()
    token_service = JwtTokenService(
        test_settings.jwt_secret, test_settings.jwt_algorithm, test_settings.jwt_expire_minutes
    )
    hasher = BcryptPasswordHasher()
    prompt_builder = PromptBuilder(
        test_settings.system_prompt, test_settings.conversation_history_window
    )

    send_reply = SendReply(conversation_repo, sms)
    moderator = FakeContentModerator()
    generate_reply = GenerateReply(conversation_repo, llm, prompt_builder, send_reply, moderator)
    handle_opt_out = HandleOptOut(conversation_repo, send_reply)
    handle_help = HandleHelp(conversation_repo, send_reply)
    handle_opt_in = HandleOptIn(conversation_repo, send_reply)
    handle_feedback = HandleFeedback(conversation_repo, send_reply)
    handle_inbound_sms = HandleInboundSms(
        conversation_repo,
        queue,
        generate_reply,
        handle_opt_out,
        handle_help,
        handle_opt_in,
        handle_feedback,
    )
    handle_delivery_status = HandleDeliveryStatus(conversation_repo)
    authenticate_user = AuthenticateUser(user_repo, token_service, hasher)
    create_user = CreateUser(user_repo, hasher)
    rate_limiter = InMemoryRateLimiter(max_per_minute=1000)  # generous — not under test here
    login_rate_limiter = InMemoryRateLimiter(max_per_minute=1000)

    app.dependency_overrides[deps.get_settings_dep] = lambda: test_settings
    app.dependency_overrides[deps.get_conversation_repository] = lambda: conversation_repo
    app.dependency_overrides[deps.get_handle_inbound_sms] = lambda: handle_inbound_sms
    app.dependency_overrides[deps.get_handle_delivery_status] = lambda: handle_delivery_status
    app.dependency_overrides[deps.get_authenticate_user] = lambda: authenticate_user
    app.dependency_overrides[deps.get_create_user] = lambda: create_user
    app.dependency_overrides[deps.get_token_service] = lambda: token_service
    app.dependency_overrides[deps.get_rate_limiter] = lambda: rate_limiter
    app.dependency_overrides[deps.get_login_rate_limiter] = lambda: login_rate_limiter

    # Default TwiML factory. Unused while reply_mode is "async" (the default),
    # but the route resolves the dependency either way, and app.state isn't
    # populated because lifespan doesn't run under the ASGI test transport.
    def twiml_factory():
        collector = CollectingSmsProvider()
        sync_send = SendReply(conversation_repo, collector)
        return (
            HandleInboundSms(
                conversation_repo,
                InlineMessageQueue(),
                GenerateReply(conversation_repo, llm, prompt_builder, sync_send, moderator),
                HandleOptOut(conversation_repo, sync_send),
                HandleHelp(conversation_repo, sync_send),
                HandleOptIn(conversation_repo, sync_send),
                HandleFeedback(conversation_repo, sync_send),
            ),
            collector,
        )

    app.dependency_overrides[deps.get_twiml_handler_factory] = lambda: twiml_factory

    yield {
        "conversation_repo": conversation_repo,
        "user_repo": user_repo,
        "sms": sms,
        "llm": llm,
        "create_user": create_user,
        "token_service": token_service,
        "moderator": moderator,
    }

    app.dependency_overrides.clear()


@pytest.fixture
async def client(wiring):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
