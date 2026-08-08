from app.domain.shared.message_body import MessageBody
from app.domain.shared.phone_number import PhoneNumber
from app.infrastructure.observability import snapshot
from app.infrastructure.sms.console_provider import ConsoleSmsProvider


async def test_console_provider_increments_messages_out_counter():
    provider = ConsoleSmsProvider()
    before = snapshot().get("messages_out_total", 0)

    await provider.send(PhoneNumber("+15551234567"), MessageBody("Hi!"))

    assert snapshot()["messages_out_total"] == before + 1
