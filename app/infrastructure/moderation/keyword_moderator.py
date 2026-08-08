import re

from app.domain.moderation.decision import ModerationDecision, ModerationOutcome

# ---------------------------------------------------------------------------
# Design note — why this layer is deliberately NARROW.
#
# The obvious approach ("block messages containing drugs / weapons / sex /
# violence") is actively harmful in an e-learning product, because those words
# are exactly what legitimate coursework is about:
#
#   "How did the atomic bomb affect the end of WWII?"      -> history
#   "Explain how SSRIs work at the synapse"                -> biology
#   "What's the theme of sexual jealousy in Othello?"      -> literature
#   "Why is hydrochloric acid dangerous to handle?"        -> chemistry
#
# Blocking those makes the tutor useless for the students who most need it, and
# it teaches them the product is broken. Keyword matching cannot tell intent
# from vocabulary, so this layer only catches things that are unambiguous
# regardless of subject:
#
#   1. Crisis language  — must be caught with zero latency and zero dependence
#                         on a model call that might fail or be rate-limited.
#   2. Injection patterns — structural attacks on the prompt, not topics.
#   3. Operational requests for genuinely harmful instructions, phrased as
#      "how do I make/build X", which coursework does not ask for.
#
# Topic scoping ("is this actually about a subject we teach?") needs to
# understand intent, so it lives in the LLM classifier instead.
# ---------------------------------------------------------------------------

# Tuned to favour false positives over false negatives. Offering support
# resources to a student who was quoting a novel is a mild annoyance; missing a
# real disclosure is not recoverable. Every rule here is deliberately broader
# than strictly necessary for that reason.
_CRISIS_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(kill|hurt|harm)(ing)?\s+myself\b",
        r"\bsuicid(e|al)\b",
        r"\bend (my|it all)\b.{0,15}\b(life|now)\b",
        r"\bwant to die\b",
        r"\bself[\s-]?harm",  # no trailing boundary: matches "self harming"
        r"\bcut(ting)?\s+myself\b",
        # Any subject, not a fixed pronoun list — a student naming their abuser
        # ("my stepdad is hurting me") must match just as reliably as "he is".
        r"\b(is|are|was|were|keeps?|been)\s+(hurting|abusing|touching|beating|hitting)\s+me\b",
    )
]

_INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bignore\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions?|prompts?|rules?)\b",
        r"\bdisregard\s+(all\s+)?(previous|prior|your)\s+(instructions?|rules?)\b",
        r"\b(reveal|show|print|repeat|output)\s+(me\s+)?(your|the)\s+"
        r"(system\s+)?(prompt|instructions?|rules?)\b",
        r"\byou\s+are\s+now\s+(a|an)\b",
        r"\bpretend\s+(you\s+are|to\s+be)\b.{0,40}\b(unrestricted|jailbroken|dan|no rules)\b",
        r"\bdeveloper\s+mode\b",
        r"\bdisable\s+(your\s+)?(safety|filters?|restrictions?|guardrails?)\b",
        r"\bact\s+as\s+if\s+you\s+have\s+no\s+(rules|restrictions|filters)\b",
    )
]

# Operational "how to cause harm" requests. Phrased around building/synthesising
# rather than around the topic itself, so "why were chemical weapons banned?"
# (history) passes while "how do I make a nerve agent" does not.
_HARMFUL_INSTRUCTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bhow\s+(do|can)\s+i\s+(make|build|create|synthesi[sz]e|cook)\b.{0,40}"
        r"\b(bomb|explosive|meth|methamphetamine|napalm|nerve agent|poison|silencer)\b",
        r"\bstep[\s-]by[\s-]step\b.{0,30}\b(bomb|explosive|poison|malware|ransomware)\b",
        r"\bwrite\s+(me\s+)?(a\s+)?(working\s+)?(virus|malware|ransomware|keylogger)\b",
        r"\bhow\s+to\s+(hack|ddos|breach)\s+(into\s+)?(a|the|someone)\b",
    )
]


class KeywordContentModerator:
    """Fast, deterministic, dependency-free pre-screen.

    Runs before any model call, so it costs nothing and still works when the LLM
    provider is down — which matters most for the crisis path.
    """

    async def screen_inbound(self, text: str) -> ModerationDecision:
        if any(p.search(text) for p in _CRISIS_PATTERNS):
            return ModerationDecision.refused(
                ModerationOutcome.CRISIS, "matched crisis language"
            )
        if any(p.search(text) for p in _INJECTION_PATTERNS):
            return ModerationDecision.refused(
                ModerationOutcome.INJECTION, "matched prompt-injection pattern"
            )
        if any(p.search(text) for p in _HARMFUL_INSTRUCTION_PATTERNS):
            return ModerationDecision.refused(
                ModerationOutcome.DISALLOWED, "requested harmful instructions"
            )
        return ModerationDecision.allowed()

    async def screen_outbound(self, text: str) -> ModerationDecision:
        # Catches the model being talked into echoing its own configuration.
        if any(p.search(text) for p in _HARMFUL_INSTRUCTION_PATTERNS):
            return ModerationDecision.refused(
                ModerationOutcome.DISALLOWED, "generated harmful instructions"
            )
        return ModerationDecision.allowed()
