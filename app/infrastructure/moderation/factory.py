from app.application.ports.content_moderator import ContentModerator
from app.application.ports.llm_client import LlmClient
from app.infrastructure.moderation.composite_moderator import CompositeContentModerator
from app.infrastructure.moderation.keyword_moderator import KeywordContentModerator
from app.infrastructure.moderation.llm_moderator import LlmTopicModerator
from app.settings import Settings


def build_content_moderator(settings: Settings, llm_client: LlmClient) -> ContentModerator:
    """The deterministic layer is always on — crisis and injection detection are
    not optional. Only the LLM topic classifier (which costs a model call per
    inbound message) is configurable.

    `llm_client` should be the dedicated classifier client from
    `build_moderation_llm_client`, not the tutor's.
    """
    moderators: list[ContentModerator] = [KeywordContentModerator()]

    if settings.topic_scoping_enabled:
        moderators.append(LlmTopicModerator(llm_client, settings.allowed_subjects))

    return CompositeContentModerator(moderators)
