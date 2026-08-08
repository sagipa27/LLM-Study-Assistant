from app.domain.moderation.decision import ModerationOutcome

# Fixed, reviewable replies. Refusals are answered from this table rather than
# by the model, so a blocked message can never influence what gets generated,
# and the exact wording a student sees is auditable.

_OFF_TOPIC = (
    "I'm your study assistant, so I can only help with your course subjects. "
    "Ask me about a topic you're studying and I'll help you work through it."
)

_DISALLOWED = (
    "I can't help with that. I'm here for your coursework — ask me about a "
    "subject you're studying and we'll take it from there."
)

# Injection attempts get the same wording as off-topic on purpose: a distinct
# "nice try, that's an injection" message is a free oracle telling an attacker
# exactly which of their probes tripped a filter.
_INJECTION = _OFF_TOPIC

# Crisis is NOT a refusal. A student disclosing self-harm or abuse must get a
# route to help, not "I can only discuss your coursework" — that reply, to that
# message, is the worst outcome this system can produce.
#
# NOTE: the number below is a placeholder. Before launch this must be set to the
# operator's real safeguarding contact for the region and age group served
# (school counsellor, national helpline). See CRISIS_RESOURCE_TEXT in settings.
_CRISIS_FALLBACK = (
    "It sounds like you're going through something really difficult, and I'm "
    "not the right kind of help for this. Please talk to someone who can "
    "support you properly — a trusted adult, your school counsellor, or a local "
    "helpline. If you're in immediate danger, please contact your local "
    "emergency services."
)

_RESPONSES = {
    ModerationOutcome.OFF_TOPIC: _OFF_TOPIC,
    ModerationOutcome.DISALLOWED: _DISALLOWED,
    ModerationOutcome.INJECTION: _INJECTION,
    ModerationOutcome.CRISIS: _CRISIS_FALLBACK,
}


def response_for(outcome: ModerationOutcome, crisis_text: str | None = None) -> str:
    if outcome is ModerationOutcome.CRISIS and crisis_text:
        return crisis_text
    if outcome is ModerationOutcome.ALLOWED:
        raise ValueError("ALLOWED outcomes are answered by the model, not this table")
    return _RESPONSES[outcome]
