"""Pydantic schemas export."""

from backend.app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    RefreshTokenRequest,
    RegisterRequest,
    TokenResponse,
)
from backend.app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationCreateRequest,
    ConversationDeleteResponse,
    ConversationDetailResponse,
    ConversationResponse,
    ConversationUpdateRequest,
    MessageResponse,
)
from backend.app.schemas.common import ErrorResponse, HealthResponse, WelcomeResponse
from backend.app.schemas.device import DeviceRegisterRequest, DeviceResponse
from backend.app.schemas.user import UpdatePreferencesRequest, UserProfileResponse

__all__ = [
    "RegisterRequest",
    "LoginRequest",
    "TokenResponse",
    "RefreshTokenRequest",
    "LogoutRequest",
    "UserProfileResponse",
    "UpdatePreferencesRequest",
    "ChatRequest",
    "ChatResponse",
    "ConversationCreateRequest",
    "ConversationUpdateRequest",
    "ConversationDeleteResponse",
    "ConversationResponse",
    "MessageResponse",
    "ConversationDetailResponse",
    "DeviceRegisterRequest",
    "DeviceResponse",
    "HealthResponse",
    "WelcomeResponse",
    "ErrorResponse",
]

