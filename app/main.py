import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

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
from app.infrastructure.llm.factory import build_llm_client, build_moderation_llm_client
from app.infrastructure.moderation.factory import build_content_moderator
from app.infrastructure.observability import configure_logging, increment
from app.infrastructure.persistence.conversation_repository import (
    SqlAlchemyConversationRepository,
)
from app.infrastructure.persistence.database import dispose_engine, get_session_factory
from app.infrastructure.persistence.user_repository import SqlAlchemyUserRepository
from app.infrastructure.queue.asyncio_queue import AsyncioMessageQueue
from app.infrastructure.queue.inline_queue import InlineMessageQueue
from app.infrastructure.rate_limiter import InMemoryRateLimiter
from app.infrastructure.sms.collecting_provider import CollectingSmsProvider
from app.infrastructure.sms.factory import build_sms_provider
from app.interface.http import (
    admin_router,
    auth_router,
    conversation_router,
    metrics_router,
    webhook_router,
)
from app.interface.http.security_headers import SecurityHeadersMiddleware
from app.interface.workers.reply_worker import ReplyWorker
from app.settings import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    session_factory = get_session_factory()

    conversation_repository = SqlAlchemyConversationRepository(session_factory)
    user_repository = SqlAlchemyUserRepository(session_factory)
    message_queue = AsyncioMessageQueue()
    sms_provider = build_sms_provider(settings)
    llm_client = build_llm_client(settings)
    token_service = JwtTokenService(
        secret=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        expire_minutes=settings.jwt_expire_minutes,
    )
    password_hasher = BcryptPasswordHasher()
    prompt_builder = PromptBuilder(
        settings.system_prompt,
        settings.conversation_history_window,
        # Subjects only when scoping is enabled — otherwise the prompt would
        # still refuse off-topic questions even with the classifier disabled.
        settings.allowed_subjects if settings.topic_scoping_enabled else None,
    )
    moderation_llm_client = build_moderation_llm_client(settings)
    content_moderator = build_content_moderator(settings, moderation_llm_client)

    send_reply = SendReply(conversation_repository, sms_provider)
    generate_reply = GenerateReply(
        conversation_repository,
        llm_client,
        prompt_builder,
        send_reply,
        content_moderator,
        settings.crisis_resource_text,
    )
    handle_opt_out = HandleOptOut(conversation_repository, send_reply)
    handle_help = HandleHelp(conversation_repository, send_reply)
    handle_opt_in = HandleOptIn(conversation_repository, send_reply)
    handle_feedback = HandleFeedback(conversation_repository, send_reply)
    handle_inbound_sms = HandleInboundSms(
        conversation_repository,
        message_queue,
        generate_reply,
        handle_opt_out,
        handle_help,
        handle_opt_in,
        handle_feedback,
    )

    def build_twiml_handler() -> tuple[HandleInboundSms, CollectingSmsProvider]:
        """The same pipeline, with the last two hops swapped.

        Only delivery and scheduling differ between the modes, and both are
        ports — so an inline queue plus a capturing provider is the entire
        difference. Dedupe, opt-out, HELP/START, moderation and the LLM call are
        the identical objects used by the async path.
        """
        collector = CollectingSmsProvider()
        sync_send = SendReply(conversation_repository, collector)
        return (
            HandleInboundSms(
                conversation_repository,
                InlineMessageQueue(),
                GenerateReply(
                    conversation_repository,
                    llm_client,
                    prompt_builder,
                    sync_send,
                    content_moderator,
                    settings.crisis_resource_text,
                ),
                HandleOptOut(conversation_repository, sync_send),
                HandleHelp(conversation_repository, sync_send),
                HandleOptIn(conversation_repository, sync_send),
                HandleFeedback(conversation_repository, sync_send),
            ),
            collector,
        )

    if settings.reply_mode == "twiml":
        logger.info(
            "REPLY_MODE=twiml — replies are returned in the webhook response and "
            "delivered by Twilio; no outbound API call is made"
        )

    app.state.settings = settings
    app.state.conversation_repository = conversation_repository
    app.state.handle_inbound_sms = handle_inbound_sms
    app.state.build_twiml_handler = build_twiml_handler
    app.state.handle_delivery_status = HandleDeliveryStatus(conversation_repository)
    app.state.authenticate_user = AuthenticateUser(user_repository, token_service, password_hasher)
    app.state.create_user = CreateUser(user_repository, password_hasher)
    app.state.token_service = token_service
    app.state.rate_limiter = InMemoryRateLimiter(settings.rate_limit_per_minute)
    app.state.login_rate_limiter = InMemoryRateLimiter(settings.login_rate_limit_per_minute)

    reply_worker = ReplyWorker(message_queue)

    yield

    # Ordered shutdown: finish in-flight replies first (they still need the SMS
    # client and the DB), then close the clients they were using, then the pool.
    await reply_worker.shutdown()
    for adapter in (sms_provider, llm_client, moderation_llm_client):
        closer = getattr(adapter, "aclose", None)
        if closer is not None:
            await closer()
    await dispose_engine()


logger = logging.getLogger(__name__)

_settings = get_settings()

app = FastAPI(title="SMS <-> LLM Chat Backend", lifespan=lifespan, debug=False)

# A05:2021 Security Misconfiguration — restrictive-by-default middleware stack.
app.add_middleware(SecurityHeadersMiddleware, hsts=_settings.environment == "production")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=_settings.allowed_hosts)
if _settings.allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """A05:2021 Security Misconfiguration — never leak stack traces or internal
    error details to the client; log the full exception server-side instead."""
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    increment("unhandled_exceptions_total")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(webhook_router.router)
app.include_router(conversation_router.router)
app.include_router(auth_router.router)
app.include_router(metrics_router.router)
app.include_router(admin_router.router)


if __name__ == "__main__":
    import uvicorn

    # Dev-convenience entrypoint only — the container runs scripts/entrypoint.sh
    # instead. Binding all interfaces is required for a containerized service
    # regardless; network exposure is controlled at the orchestrator level.
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",  # nosec B104
        port=8000,
        reload=True,
        server_header=False,
    )
