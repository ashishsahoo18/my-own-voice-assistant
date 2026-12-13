"""Application settings and environment configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Union

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    PROJECT_NAME: str = "OLIVER 3.0 Backend"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    HOST: str = "127.0.0.1"
    PORT: int = 8000

    JWT_SECRET_KEY: str = Field(
        default="oliver_default_insecure_secret_for_local_dev_only_change_in_prod",
        description="Secret key for signing access JWTs",
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    DATABASE_URL: str = Field(
        default=f"sqlite:///{BACKEND_DIR / 'oliver_dev.db'}",
        description="Database connection URL",
    )

    CORS_ORIGINS: Union[List[str], str] = ["*"]

    OLLAMA_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.2"
    OLLAMA_CONNECT_TIMEOUT: float = Field(
        default=5.0,
        ge=0.5,
        le=60.0,
        description="HTTP connect timeout in seconds for local Ollama",
    )
    OLLAMA_TIMEOUT: float = Field(
        default=120.0,
        ge=1.0,
        le=600.0,
        description="HTTP read timeout in seconds for Ollama inference",
    )
    CHAT_HISTORY_LIMIT: int = Field(
        default=20,
        ge=0,
        le=200,
        description="Maximum number of recent prior messages passed to AI provider",
    )
    CHAT_HISTORY_MAX_CHARS: int = Field(
        default=12000,
        ge=0,
        le=200000,
        description="Approximate character-budget safeguard for prior history context (not an exact token count)",
    )
    CHAT_IDEMPOTENCY_TTL_SECONDS: int = Field(
        default=600,
        ge=1,
        le=86400,
        description="Process-local in-memory idempotency cache entry TTL in seconds",
    )
    CHAT_IDEMPOTENCY_MAX_ENTRIES: int = Field(
        default=1000,
        ge=1,
        le=100000,
        description="Maximum entries retained in process-local in-memory idempotency LRU cache",
    )

    RATE_LIMIT_AUTH: str = "10/minute"
    RATE_LIMIT_CHAT: str = "30/minute"

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            if v.strip() == "*":
                return ["*"]
            return [i.strip() for i in v.split(",") if i.strip()]
        return v

    model_config = SettingsConfigDict(
        env_file=(str(BACKEND_DIR / ".env"), str(BACKEND_DIR.parent / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

