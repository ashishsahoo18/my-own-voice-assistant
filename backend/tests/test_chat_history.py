"""Focused tests for multi-turn chat history, message persistence, failure safety, and Ollama payload format."""

from __future__ import annotations

import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

import backend.app.services.chat_service as chat_service_mod
from backend.app.core.config import settings
from backend.app.models.conversation import Conversation, Message
from backend.app.services.ai_provider import (
    SYSTEM_PROMPT,
    UNAVAILABLE_MESSAGE,
    OllamaProvider,
)
from backend.app.services.chat_service import ChatService


def _register_and_headers(client, email: str, full_name: str = "Chat User") -> dict[str, str]:
    resp = client.post(
        "/api/auth/register",
        json={"email": email, "password": "SecurePassword123!", "full_name": full_name},
    )
    assert resp.status_code == 201
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_multiturn_history_progression_and_empty_conversation(client):
    """Turn 1 receives empty history; turns 2 and 3 receive prior turns in chronological order."""
    headers = _register_and_headers(client, "multiturn@example.com")
    ChatService.clear_idempotency_cache()
    provider = chat_service_mod.ai_provider
    provider.call_history.clear()

    # Empty conversation created explicitly first
    conv_id = client.post("/api/conversations", headers=headers, json={"title": "Empty Start"}).json()["id"]
    empty_detail = client.get(f"/api/conversations/{conv_id}/messages", headers=headers)
    assert empty_detail.status_code == 200 and empty_detail.json()["messages"] == []

    # Turn 1
    r1 = client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Turn one"})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["conversation_id"] == conv_id
    assert d1["model"] == "ollama/llama3.2"
    assert provider.call_history[-1]["history"] == []

    # Turn 2
    r2 = client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Turn two"})
    assert r2.status_code == 200
    h2 = provider.call_history[-1]["history"]
    assert len(h2) == 2
    assert [(m["role"], m["content"]) for m in h2] == [
        ("user", "Turn one"),
        ("assistant", "Mock AI answer to: Turn one"),
    ]

    # Turn 3
    r3 = client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Turn three"})
    assert r3.status_code == 200
    h3 = provider.call_history[-1]["history"]
    assert len(h3) == 4
    assert [(m["role"], m["content"]) for m in h3] == [
        ("user", "Turn one"),
        ("assistant", "Mock AI answer to: Turn one"),
        ("user", "Turn two"),
        ("assistant", "Mock AI answer to: Turn two"),
    ]

    # Full persisted transcript has 6 messages in chronological order
    detail = client.get(f"/api/conversations/{conv_id}/messages", headers=headers).json()
    assert [(m["role"], m["content"]) for m in detail["messages"]] == [
        ("user", "Turn one"),
        ("assistant", "Mock AI answer to: Turn one"),
        ("user", "Turn two"),
        ("assistant", "Mock AI answer to: Turn two"),
        ("user", "Turn three"),
        ("assistant", "Mock AI answer to: Turn three"),
    ]


def test_history_isolated_to_conversation_and_user(client):
    """History never leaks across sibling conversations or other users."""
    headers_a = _register_and_headers(client, "hist_a@example.com", "User A")
    headers_b = _register_and_headers(client, "hist_b@example.com", "User B")
    provider = chat_service_mod.ai_provider
    provider.call_history.clear()

    # User A creates Conversation 1 & Conversation 2
    conv1 = client.post("/api/chat", headers=headers_a, json={"message": "Secret alpha"}).json()["conversation_id"]
    conv2 = client.post("/api/chat", headers=headers_a, json={"message": "Secret beta"}).json()["conversation_id"]

    # Continue Conversation 1 -> must NOT contain Conversation 2's messages
    client.post("/api/chat", headers=headers_a, json={"conversation_id": conv1, "message": "Follow up alpha"})
    h_conv1 = provider.call_history[-1]["history"]
    assert all("beta" not in m["content"].lower() for m in h_conv1)
    assert [(m["role"], m["content"]) for m in h_conv1] == [
        ("user", "Secret alpha"),
        ("assistant", "Mock AI answer to: Secret alpha"),
    ]

    # User B sends a message -> clean empty history and cannot access User A's conversation (404)
    r_b = client.post("/api/chat", headers=headers_b, json={"message": "User B topic"})
    assert r_b.status_code == 200
    assert provider.call_history[-1]["history"] == []

    call_before = len(provider.call_history)
    r_cross = client.post(
        "/api/chat",
        headers=headers_b,
        json={"conversation_id": conv1, "message": "Hijack context"},
    )
    assert r_cross.status_code == 404
    assert len(provider.call_history) == call_before


def test_history_limit_enforces_recent_window(client):
    """Bounded CHAT_HISTORY_LIMIT returns only the latest N messages in chronological order."""
    headers = _register_and_headers(client, "hist_limit@example.com")
    provider = chat_service_mod.ai_provider
    provider.call_history.clear()

    with patch.object(settings, "CHAT_HISTORY_LIMIT", 4):
        conv_id = client.post("/api/chat", headers=headers, json={"message": "Msg 1"}).json()["conversation_id"]
        client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Msg 2"})
        client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Msg 3"})
        # Before Turn 4 there are 6 messages; limit=4 should select Turns 2 and 3 only
        client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Msg 4"})

        limited_hist = provider.call_history[-1]["history"]
        assert len(limited_hist) == 4
        assert [(m["role"], m["content"]) for m in limited_hist] == [
            ("user", "Msg 2"),
            ("assistant", "Mock AI answer to: Msg 2"),
            ("user", "Msg 3"),
            ("assistant", "Mock AI answer to: Msg 3"),
        ]


def test_conversation_updated_at_advances_after_turn(client):
    """Successful chat turn strictly advances conversation updated_at timestamp."""
    headers = _register_and_headers(client, "updated_ts@example.com")
    created = client.post("/api/conversations", headers=headers, json={"title": "Timestamp Check"}).json()
    conv_id = created["id"]
    initial_updated = created["updated_at"]

    r1 = client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Advance timestamp"})
    assert r1.status_code == 200
    after_turn1 = client.get(f"/api/conversations/{conv_id}", headers=headers).json()["updated_at"]
    assert after_turn1 > initial_updated

    r2 = client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Second advance"})
    assert r2.status_code == 200
    after_turn2 = client.get(f"/api/conversations/{conv_id}", headers=headers).json()["updated_at"]
    assert after_turn2 > after_turn1


def test_provider_exception_and_offline_policy_no_corrupt_history(client, db_session):
    """Provider exceptions and offline banners never persist false assistant messages or partial turns."""
    headers = _register_and_headers(client, "fail_policy@example.com")
    ChatService.clear_idempotency_cache()
    conv_id = client.post("/api/conversations", headers=headers, json={"title": "Failure Safe"}).json()["id"]

    # 1. Unexpected provider exception -> 503 and zero persisted rows
    with patch.object(
        chat_service_mod.ai_provider,
        "generate_response",
        new=AsyncMock(side_effect=RuntimeError("Ollama crashed")),
    ):
        err_resp = client.post(
            "/api/chat",
            headers=headers,
            json={"conversation_id": conv_id, "message": "Should fail safely", "request_id": "req-exc-1"},
        )
        assert err_resp.status_code == 503
        assert "Ollama crashed" not in err_resp.json()["detail"]

    msgs = db_session.execute(select(Message).where(Message.conversation_id == conv_id)).scalars().all()
    assert msgs == []

    # 2. Offline / unavailable banner -> preserves 200 user-facing banner, persists nothing
    with patch.object(
        chat_service_mod.ai_provider,
        "generate_response",
        new=AsyncMock(return_value=(UNAVAILABLE_MESSAGE, 5.0)),
    ):
        off_resp = client.post(
            "/api/chat",
            headers=headers,
            json={"conversation_id": conv_id, "message": "Are you there?", "request_id": "req-retry-1"},
        )
        assert off_resp.status_code == 200
        assert off_resp.json()["conversation_id"] == conv_id
        assert off_resp.json()["reply"] == UNAVAILABLE_MESSAGE

    # Existing conversation still empty (no misleading assistant answer, no orphan user turn)
    msgs_after_offline = db_session.execute(
        select(Message).where(Message.conversation_id == conv_id)
    ).scalars().all()
    assert msgs_after_offline == []

    # Offline auto-create attempt does not leave an empty phantom conversation
    with patch.object(
        chat_service_mod.ai_provider,
        "generate_response",
        new=AsyncMock(return_value=(UNAVAILABLE_MESSAGE, 4.0)),
    ):
        off_new = client.post("/api/chat", headers=headers, json={"message": "New offline prompt"})
        assert off_new.status_code == 200
        assert off_new.json()["reply"] == UNAVAILABLE_MESSAGE
        assert off_new.json()["conversation_id"] == ""
    assert len(db_session.execute(select(Conversation)).scalars().all()) == 1

    # 3. Retry with same request_id once AI is back online succeeds cleanly with no duplicates
    retry_ok = client.post(
        "/api/chat",
        headers=headers,
        json={"conversation_id": conv_id, "message": "Are you there?", "request_id": "req-retry-1"},
    )
    assert retry_ok.status_code == 200
    assert retry_ok.json()["reply"] == "Mock AI answer to: Are you there?"

    # Subsequent duplicate retry with same request_id returns cached answer without inserting duplicate rows
    dup_ok = client.post(
        "/api/chat",
        headers=headers,
        json={"conversation_id": conv_id, "message": "Are you there?", "request_id": "req-retry-1"},
    )
    assert dup_ok.status_code == 200
    assert dup_ok.json() == retry_ok.json()

    final_msgs = db_session.execute(
        select(Message).where(Message.conversation_id == conv_id).order_by(Message.created_at.asc())
    ).scalars().all()
    assert [(m.role, m.content) for m in final_msgs] == [
        ("user", "Are you there?"),
        ("assistant", "Mock AI answer to: Are you there?"),
    ]


def test_failed_db_commit_rolls_back_turn_cleanly(client, db_session):
    """Database commit failure during chat turn rolls back conversation and messages atomically."""
    headers = _register_and_headers(client, "chat_db_err@example.com")

    with patch.object(db_session, "commit", side_effect=SQLAlchemyError("disk full")):
        resp = client.post("/api/chat", headers=headers, json={"message": "Rollback me"})
        assert resp.status_code == 500
        assert "disk full" not in resp.json()["detail"]

    assert db_session.execute(select(Conversation)).scalars().all() == []
    assert db_session.execute(select(Message)).scalars().all() == []


def test_chat_auth_whitespace_and_spoofed_user_id_validation(client, db_session):
    """Unauthenticated requests, whitespace prompts, and spoofed user_ids are safely handled."""
    assert client.post("/api/chat", json={"message": "Hello"}).status_code == 401

    headers_a = _register_and_headers(client, "valid_a@example.com", "Valid A")
    headers_b = _register_and_headers(client, "valid_b@example.com", "Valid B")
    user_b_id = client.get("/api/user/profile", headers=headers_b).json()["id"]

    # Whitespace-only prompt rejected
    assert client.post("/api/chat", headers=headers_a, json={"message": "   \t\n "}).status_code == 422

    # Client-supplied user_id cannot attribute conversation or messages to User B
    resp = client.post(
        "/api/chat",
        headers=headers_a,
        json={"message": "Spoof attempt", "user_id": user_b_id},
    )
    assert resp.status_code == 200
    conv_id = resp.json()["conversation_id"]

    assert client.get("/api/conversations", headers=headers_b).json() == []
    assert client.get(f"/api/conversations/{conv_id}/messages", headers=headers_b).status_code == 404
    stored_msgs = db_session.execute(select(Message).where(Message.conversation_id == conv_id)).scalars().all()
    assert len(stored_msgs) == 2
    assert all(m.user_id != user_b_id for m in stored_msgs)


def test_ollama_provider_multiturn_payload_and_offline_handling():
    """OllamaProvider sends ordered system/user/assistant messages and handles HTTP errors safely."""
    provider = OllamaProvider()
    captured_payloads = []

    async def fake_post(url: str, json: dict):
        captured_payloads.append(json)
        req = httpx.Request("POST", url)
        return httpx.Response(200, request=req, json={"message": {"content": "Contextual answer"}})

    mock_client = MagicMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = AsyncMock(side_effect=fake_post)

    history = [
        {"role": "user", "content": "My name is Ashish"},
        {"role": "assistant", "content": "Nice to meet you, Ashish."},
    ]

    with patch("backend.app.services.ai_provider.httpx.AsyncClient", return_value=mock_client):
        reply, latency = asyncio.run(
            provider.generate_response("What is my name?", history=history)
        )

    assert reply == "Contextual answer"
    assert latency >= 0.0
    assert len(captured_payloads) == 1
    payload = captured_payloads[0]
    assert payload["model"] == settings.OLLAMA_MODEL
    assert payload["messages"] == [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "My name is Ashish"},
        {"role": "assistant", "content": "Nice to meet you, Ashish."},
        {"role": "user", "content": "What is my name?"},
    ]

    # Simulate HTTP 500 from Ollama without live network calls
    async def fake_post_500(url: str, json: dict):
        return httpx.Response(500, request=httpx.Request("POST", url))

    mock_client.post = AsyncMock(side_effect=fake_post_500)
    with patch("backend.app.services.ai_provider.httpx.AsyncClient", return_value=mock_client):
        err_reply, _ = asyncio.run(provider.generate_response("Hello?", history=history))
    assert err_reply.startswith(UNAVAILABLE_MESSAGE)
