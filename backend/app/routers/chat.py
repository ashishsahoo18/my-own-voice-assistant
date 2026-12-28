"""Chat and conversation history routes."""

from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Body, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.dependencies import get_current_user
from backend.app.core.limiter import limiter
from backend.app.models.user import User
from backend.app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationCreateRequest,
    ConversationDeleteResponse,
    ConversationDetailResponse,
    ConversationResponse,
    ConversationUpdateRequest,
)
from backend.app.services.chat_service import ChatService

router = APIRouter(prefix="/api", tags=["Chat"])


@router.post("/chat", response_model=ChatResponse)
@limiter.limit(settings.RATE_LIMIT_CHAT)
async def chat(
    request: Request,
    body: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Send a chat message and receive an AI response."""
    return await ChatService.process_chat(db=db, user=current_user, req=body)


@router.post("/chat/stream")
@limiter.limit(settings.RATE_LIMIT_CHAT)
async def chat_stream(
    request: Request,
    body: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stream incremental NDJSON chat tokens while keeping POST /api/chat intact."""
    return StreamingResponse(
        ChatService.stream_chat(db=db, user=current_user, req=body),
        media_type="application/x-ndjson",
    )


@router.post(
    "/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    body: Optional[ConversationCreateRequest] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new conversation owned by the authenticated user."""
    req = body or ConversationCreateRequest()
    return ChatService.create_conversation(db=db, user=current_user, req=req)


@router.get("/conversations", response_model=List[ConversationResponse])
def get_conversations(
    limit: int = Query(
        default=50,
        ge=1,
        le=100,
        description="Maximum number of conversations to return (1-100)",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of conversations to skip (>= 0)",
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List conversations belonging to the authenticated user with pagination."""
    return ChatService.get_user_conversations(
        db=db,
        user=current_user,
        limit=limit,
        offset=offset,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve metadata for a single conversation owned by the authenticated user."""
    return ChatService.get_conversation(
        db=db,
        user=current_user,
        conversation_id=conversation_id,
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationResponse)
def update_conversation(
    conversation_id: str,
    body: ConversationUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update editable metadata for a conversation owned by the authenticated user."""
    return ChatService.update_conversation(
        db=db,
        user=current_user,
        conversation_id=conversation_id,
        req=body,
    )


@router.delete("/conversations/{conversation_id}", response_model=ConversationDeleteResponse)
def delete_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a conversation owned by the authenticated user."""
    return ChatService.delete_conversation(
        db=db,
        user=current_user,
        conversation_id=conversation_id,
    )


@router.get("/conversations/{conversation_id}/messages", response_model=ConversationDetailResponse)
def get_conversation_messages(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieve all messages for a specific conversation owned by the authenticated user."""
    return ChatService.get_conversation_messages(
        db=db, user=current_user, conversation_id=conversation_id
    )

