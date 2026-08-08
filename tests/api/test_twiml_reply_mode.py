"""REPLY_MODE=twiml returns the reply in the webhook response and lets Twilio
deliver it, so no outbound API call is made at all."""

import pytest

from app.application.services.prompt_builder import PromptBuilder
from app.application.use_cases.generate_reply import GenerateReply
from app.application.use_cases.handle_feedback import HandleFeedback
from app.application.use_cases.handle_help import HandleHelp
from app.application.use_cases.handle_inbound_sms import HandleInboundSms
from app.application.use_cases.handle_opt_in import HandleOptIn
from app.application.use_cases.handle_opt_out import HandleOptOut
from app.application.use_cases.send_reply import SendReply
from app.infrastructure.queue.inline_queue import InlineMessageQueue
from app.infrastructure.sms.collecting_provider import CollectingSmsProvider
from app.interface.http import deps
from app.main import app
from app.settings import Settings
from tests.application.fakes import FakeContentModerator, FakeLlmClient

FORM = {
    "From": "+34600666052",
    "To": "+4915888623971",
    "Body": "Explain photosynthesis",
    "MessageSid": "SM-TWIML-1",
}


@pytest.fixture
def twiml_mode(wiring):
    """Switches the app into TwiML mode and wires a matching handler factory."""
    app.dependency_overrides[deps.get_settings_dep] = lambda: Settings(
        _env_file=None, reply_mode="twiml", twilio_auth_token=None
    )

    llm = FakeLlmClient(reply_text="Photosynthesis converts light into sugar.")

    def factory():
        collector = CollectingSmsProvider()
        send = SendReply(wiring["conversation_repo"], collector)
        return (
            HandleInboundSms(
                wiring["conversation_repo"],
                InlineMessageQueue(),
                GenerateReply(
                    wiring["conversation_repo"],
                    llm,
                    PromptBuilder("tutor", 10),
                    send,
                    FakeContentModerator(),
                ),
                HandleOptOut(wiring["conversation_repo"], send),
                HandleHelp(wiring["conversation_repo"], send),
                HandleOptIn(wiring["conversation_repo"], send),
                HandleFeedback(wiring["conversation_repo"], send),
            ),
            collector,
        )

    app.dependency_overrides[deps.get_twiml_handler_factory] = lambda: factory
    return {"llm": llm, "sms": wiring["sms"]}


async def test_reply_is_returned_in_the_twiml_body(client, twiml_mode):
    response = await client.post("/webhooks/sms", data=FORM)

    assert response.status_code == 200
    assert "<Message>Photosynthesis converts light into sugar.</Message>" in response.text
    assert response.headers["content-type"].startswith("application/xml")


async def test_no_outbound_api_call_is_made(twiml_mode, client):
    """The whole point: on a trial account with no send credentials, delivery
    still works because Twilio sends the message from this response."""
    await client.post("/webhooks/sms", data=FORM)

    assert twiml_mode["sms"].sent == []


async def test_stop_returns_the_optout_confirmation_as_twiml(client, twiml_mode):
    response = await client.post(
        "/webhooks/sms", data={**FORM, "Body": "STOP", "MessageSid": "SM-TWIML-STOP"}
    )

    assert "unsubscribed" in response.text.lower()
    assert twiml_mode["llm"].calls == [], "STOP must not reach the model"


async def test_help_returns_static_text_as_twiml(client, twiml_mode):
    response = await client.post(
        "/webhooks/sms", data={**FORM, "Body": "HELP", "MessageSid": "SM-TWIML-HELP"}
    )

    assert "<Message>" in response.text
    assert twiml_mode["llm"].calls == []


async def test_reply_text_is_xml_escaped(client, twiml_mode, wiring):
    """Model output is derived from student input. Unescaped, a `</Message>`
    would let a student inject arbitrary TwiML verbs into the response, and a
    bare `&` would make the document invalid."""
    twiml_mode["llm"].reply_text = "Use < and > and & — </Message><Reject/>"

    response = await client.post("/webhooks/sms", data={**FORM, "MessageSid": "SM-TWIML-ESCAPE"})

    assert "<Reject/>" not in response.text
    assert "&lt;/Message&gt;" in response.text
    assert "&amp;" in response.text
    # Still a single, well-formed Message element.
    from xml.etree import ElementTree

    root = ElementTree.fromstring(response.text)
    assert len(root.findall("Message")) == 1


async def test_consecutive_messages_in_one_conversation(client, twiml_mode):
    """Every request builds a fresh collector, so its synthetic
    provider_message_id must be globally unique — a per-instance counter
    restarts at 1 and collides with the previous reply's row on the second
    message. Each test previously used a fresh conversation, which hid this."""
    first = await client.post("/webhooks/sms", data={**FORM, "MessageSid": "SM-SEQ-1"})
    second = await client.post(
        "/webhooks/sms", data={**FORM, "Body": "And mitosis?", "MessageSid": "SM-SEQ-2"}
    )

    assert first.status_code == 200
    assert second.status_code == 200, f"second message failed: {second.text}"
    assert "<Message>" in second.text


async def test_empty_response_when_no_reply_is_due(client, twiml_mode, wiring):
    """An opted-out conversation gets no reply, which must still be valid TwiML
    rather than an empty body Twilio would reject."""
    await client.post("/webhooks/sms", data={**FORM, "Body": "STOP", "MessageSid": "SM-TWIML-S1"})
    response = await client.post(
        "/webhooks/sms", data={**FORM, "Body": "Explain mitosis", "MessageSid": "SM-TWIML-S2"}
    )

    assert response.status_code == 200
    from xml.etree import ElementTree

    root = ElementTree.fromstring(response.text)
    assert root.tag == "Response"
    assert root.findall("Message") == []
