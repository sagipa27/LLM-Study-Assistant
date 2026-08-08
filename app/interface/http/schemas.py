from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.application.ports.conversation_repository import ConversationSummary
from app.domain.conversation.conversation import Conversation
from app.domain.conversation.feedback import NO_FEEDBACK
from app.domain.conversation.message import Message
from app.domain.identity.user import User

# OWASP A03:2021 (Injection) / A04:2021 (Insecure Design) — validate email format
# at the boundary (rejects malformed/oversized input before it reaches use cases)
# and bound password length so an oversized payload can't be used as a cheap DoS
# against the bcrypt hashing step.
_MAX_PASSWORD_LENGTH = 128


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=_MAX_PASSWORD_LENGTH)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str


class CreateUserRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=_MAX_PASSWORD_LENGTH)
    role: Literal["admin", "viewer"]


class UserResponse(BaseModel):
    id: str
    email: str
    role: str

    @classmethod
    def from_domain(cls, user: User) -> "UserResponse":
        return cls(id=user.id, email=user.email, role=user.role.value)


class MessageResponse(BaseModel):
    id: str
    direction: str
    body: str
    status: str
    provider_message_id: str | None
    llm_model: str | None
    feedback: str  # positive | negative | none
    created_at: datetime

    @classmethod
    def from_domain(cls, message: Message) -> "MessageResponse":
        return cls(
            id=message.id,
            direction=message.direction.value,
            body=message.body.text,
            status=message.status.value,
            provider_message_id=message.provider_message_id,
            llm_model=message.llm_model,
            feedback=message.feedback.value if message.feedback else NO_FEEDBACK,
            created_at=message.created_at,
        )


class ConversationSummaryResponse(BaseModel):
    id: str
    phone_number: str
    status: str
    message_count: int

    @classmethod
    def from_summary(cls, summary: ConversationSummary) -> "ConversationSummaryResponse":
        return cls(
            id=summary.id,
            phone_number=summary.phone_number,
            status=summary.status,
            message_count=summary.message_count,
        )


class ConversationDetailResponse(BaseModel):
    id: str
    phone_number: str
    status: str
    messages: list[MessageResponse]
    total_messages: int

    @classmethod
    def from_domain(
        cls, conversation: Conversation, messages: list[Message], total_messages: int
    ) -> "ConversationDetailResponse":
        return cls(
            id=conversation.id,
            phone_number=str(conversation.phone_number),
            status=conversation.status.value,
            messages=[MessageResponse.from_domain(m) for m in messages],
            total_messages=total_messages,
        )
