from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.application.ports.conversation_repository import ConversationRepository
from app.application.ports.token_service import TokenPayload
from app.domain.identity.user import Role
from app.domain.shared.phone_number import PhoneNumber
from app.interface.http.deps import get_conversation_repository, require_roles
from app.interface.http.schemas import ConversationDetailResponse

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/conversations", response_model=list[ConversationDetailResponse])
async def conversations_for_phone_number(
    phoneNumber: str = Query(  # noqa: N803 - the spec names this parameter in camelCase
        ..., description="E.164 phone number, e.g. +36123456789"
    ),
    conversation_repository: ConversationRepository = Depends(get_conversation_repository),
    _admin: TokenPayload = Depends(require_roles(Role.ADMIN)),
) -> list[ConversationDetailResponse]:
    """All conversations for one phone number, with messages, replies,
    timestamps and feedback.

    Admin-only — unlike `/conversations`, which a `viewer` may also read. This
    one takes an arbitrary phone number, so it is a lookup of a specific
    person's history rather than a browse of the corpus.

    Returns a list because the spec asks for "all conversations for that phone
    number". The schema keeps one conversation per number (unique index), so it
    holds at most one element today; a list keeps the contract stable if
    conversations are ever split by session or service number.
    """
    try:
        number = PhoneNumber(phoneNumber)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"phoneNumber must be E.164, e.g. +36123456789 ({exc})",
        ) from exc

    conversation = await conversation_repository.find_by_phone(number)
    if conversation is None:
        return []

    messages = await conversation_repository.list_messages(conversation.id, limit=1000, offset=0)
    total = await conversation_repository.count_messages(conversation.id)
    return [ConversationDetailResponse.from_domain(conversation, messages, total)]
