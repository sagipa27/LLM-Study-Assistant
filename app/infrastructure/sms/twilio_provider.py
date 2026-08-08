import logging

import httpx

from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from app.infrastructure.observability import increment

logger = logging.getLogger(__name__)


def _describe_twilio_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:200]

    parts = [str(payload.get("message", "")).strip()]
    if code := payload.get("code"):
        parts.append(f"(Twilio code {code}: https://www.twilio.com/docs/errors/{code})")
    return " ".join(p for p in parts if p) or response.text[:200]


class TwilioSmsProvider:
    """Sends SMS via Twilio's REST API.

    Authentication is passed in rather than assumed, because Twilio supports two
    schemes over the same HTTP Basic mechanism:

      - API Key:     username=SK… key SID,  password=key secret   (preferred)
      - Auth Token:  username=AC… account SID, password=auth token

    API keys are preferred: they can be revoked individually without breaking
    every other integration, and leaking one does not hand over the account.
    `account_sid` is still required either way — it identifies the account in
    the request path, independently of how the request is authenticated.
    """

    def __init__(
        self,
        account_sid: str,
        auth_username: str,
        auth_password: str,
        from_number: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._account_sid = account_sid
        self._from_number = from_number
        self._client = http_client or httpx.AsyncClient(
            auth=(auth_username, auth_password), timeout=10.0
        )

    async def send(self, to: PhoneNumber, body: MessageBody) -> str:
        url = f"https://api.twilio.com/2010-04-01/Accounts/{self._account_sid}/Messages.json"
        try:
            response = await self._client.post(
                url, data={"To": str(to), "From": self._from_number, "Body": body.text}
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            increment("sms_send_failures_total")
            # Twilio puts the actionable detail in the body, not the status line:
            # a bare "422 Unprocessable Entity" gives you nothing to act on, while
            # the payload names the code (e.g. 21608 unverified number on trial,
            # 21606 invalid From) and links to its docs page.
            logger.error(
                "Twilio rejected the send: HTTP %s — %s",
                exc.response.status_code,
                _describe_twilio_error(exc.response),
            )
            raise
        except httpx.HTTPError:
            increment("sms_send_failures_total")
            raise

        payload: dict[str, str] = response.json()
        increment("messages_out_total")
        return payload["sid"]

    async def aclose(self) -> None:
        await self._client.aclose()
