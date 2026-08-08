import logging

# B406 blacklists xml.sax because *parsers* in it are vulnerable to entity
# attacks. saxutils.escape parses nothing — it is a pure string function
# (& -> &amp;, < -> &lt;, > -> &gt;) used to build output, so the finding does
# not apply. Preferred over hand-rolled escaping, which is easy to get subtly
# wrong (ampersand ordering in particular).
from xml.sax.saxutils import escape  # nosec B406

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.application.use_cases.handle_delivery_status import HandleDeliveryStatus
from app.application.use_cases.handle_inbound_sms import HandleInboundSms
from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from app.infrastructure.observability import correlation_id, increment
from app.infrastructure.rate_limiter import InMemoryRateLimiter
from app.infrastructure.sms.twilio_signature import validate_signature
from app.interface.http.deps import (
    TwimlHandlerFactory,
    get_handle_delivery_status,
    get_handle_inbound_sms,
    get_rate_limiter,
    get_settings_dep,
    get_twiml_handler_factory,
)
from app.interface.http.public_url import public_url_for
from app.settings import Settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


async def _verified_form_params(request: Request, settings: Settings) -> dict[str, str]:
    form = await request.form()
    params = {key: str(value) for key, value in form.items()}
    signature = request.headers.get("X-Twilio-Signature")
    url = public_url_for(request, trust_proxy_headers=settings.trust_proxy_headers)

    if not validate_signature(settings.twilio_auth_token, url, params, signature):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Invalid Twilio signature"
        )
    return params


def _twiml(message: str | None = None) -> str:
    """Builds the Twilio Messaging Response document.

    The body is XML-escaped: it is model output derived from student input, so a
    stray `<` or `&` would otherwise produce a malformed document that Twilio
    rejects — and an unescaped `</Message>` would let a student inject arbitrary
    TwiML verbs into the response.
    """
    header = '<?xml version="1.0" encoding="UTF-8"?>'
    if message is None:
        return f"{header}<Response></Response>"
    return f"{header}<Response><Message>{escape(message)}</Message></Response>"


@router.post("/sms")
async def receive_sms(
    request: Request,
    handle_inbound_sms: HandleInboundSms = Depends(get_handle_inbound_sms),
    settings: Settings = Depends(get_settings_dep),
    rate_limiter: InMemoryRateLimiter = Depends(get_rate_limiter),
    build_twiml_handler: TwimlHandlerFactory = Depends(get_twiml_handler_factory),
) -> Response:
    params = await _verified_form_params(request, settings)

    try:
        phone_number = PhoneNumber(params["From"])
        body = MessageBody(params["Body"])
        message_sid = params["MessageSid"]
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    with correlation_id(str(phone_number)):
        if not rate_limiter.allow(str(phone_number)):
            logger.warning("Rate limit exceeded for %s", phone_number)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many messages"
            )

        increment("messages_in_total")

        if settings.reply_mode == "twiml":
            # Generate now and hand the text back to Twilio to deliver. A fresh
            # handler per request, because its collecting provider holds the
            # captured reply — sharing one would leak a reply between students.
            handler, collector = build_twiml_handler()
            await handler.execute(phone_number, body, message_sid)
            return Response(content=_twiml(collector.reply), media_type="application/xml")

        await handle_inbound_sms.execute(phone_number, body, message_sid)

    return Response(content=_twiml(), media_type="application/xml")


@router.post("/sms/status")
async def receive_status_callback(
    request: Request,
    handle_delivery_status: HandleDeliveryStatus = Depends(get_handle_delivery_status),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    params = await _verified_form_params(request, settings)

    message_sid = params.get("MessageSid") or params.get("SmsSid")
    message_status = params.get("MessageStatus", "")
    if message_sid:
        await handle_delivery_status.execute(message_sid, message_status)

    return Response(status_code=status.HTTP_204_NO_CONTENT)
