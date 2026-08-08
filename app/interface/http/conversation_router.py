from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.application.ports.conversation_repository import ConversationRepository
from app.application.ports.token_service import TokenPayload
from app.domain.identity.user import Role
from app.interface.http.deps import get_conversation_repository, require_roles
from app.interface.http.schemas import ConversationDetailResponse, ConversationSummaryResponse

router = APIRouter(prefix="/conversations", tags=["conversations"])

_read_access = require_roles(Role.ADMIN, Role.VIEWER)

# Bounded so a caller can't ask for an unbounded result set — an unbounded limit
# is a cheap way to turn a read endpoint into a memory-exhaustion vector.
_MAX_PAGE_SIZE = 100


@router.get("", response_model=list[ConversationSummaryResponse])
async def list_conversations(
    limit: int = Query(default=50, ge=1, le=_MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    conversation_repository: ConversationRepository = Depends(get_conversation_repository),
    _user: TokenPayload = Depends(_read_access),
) -> list[ConversationSummaryResponse]:
    summaries = await conversation_repository.list_summaries(limit, offset)
    return [ConversationSummaryResponse.from_summary(s) for s in summaries]


@router.get("/{conversation_id}/messages", response_model=ConversationDetailResponse)
async def get_conversation_messages(
    conversation_id: str,
    limit: int = Query(default=50, ge=1, le=_MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    conversation_repository: ConversationRepository = Depends(get_conversation_repository),
    _user: TokenPayload = Depends(_read_access),
) -> ConversationDetailResponse:
    conversation = await conversation_repository.find_by_id(conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found"
        )

    messages = await conversation_repository.list_messages(conversation_id, limit, offset)
    total = await conversation_repository.count_messages(conversation_id)
    return ConversationDetailResponse.from_domain(conversation, messages, total)
