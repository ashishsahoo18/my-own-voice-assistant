"""Chat and conversation schemas."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field, field_validator


def _normalize_conversation_title(value: str) -> str:
    """Strip surrounding whitespace and reject blank conversation titles."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Conversation title cannot be empty or whitespace-only.")
    return cleaned


class ChatRequest(BaseModel):
    message: str = Field(
        min_length=1,
        max_length=8000,
        description="User prompt or command (1-8000 chars)",
    )
    conversation_id: Optional[str] = Field(
        default=None,
        max_length=64,
        description="Existing conversation ID or None for auto-create",
    )
    request_id: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Client-generated idempotency request identifier (1-128 chars)",
    )

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty or whitespace-only.")
        return cleaned

    @field_validator("conversation_id")
    @classmethod
    def validate_conversation_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("conversation_id cannot be empty or whitespace-only.")
        return cleaned

    @field_validator("request_id")
    @classmethod
    def validate_request_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("request_id cannot be empty or whitespace-only.")
        return cleaned


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    latency_ms: float
    model: str


class MessageResponse(BaseModel):
    id: str
    role: str
    content: str
    latency_ms: Optional[float] = None
    created_at: datetime


class ConversationResponse(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationCreateRequest(BaseModel):
    title: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="Optional conversation title (defaults to 'New Chat')",
    )

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _normalize_conversation_title(value)


class ConversationUpdateRequest(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=255,
        description="Updated conversation title",
    )

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        return _normalize_conversation_title(value)


class ConversationDeleteResponse(BaseModel):
    id: str
    deleted: bool = True
    message: str = "Conversation deleted successfully."


class ConversationDetailResponse(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    messages: List[MessageResponse]

