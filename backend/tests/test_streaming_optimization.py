"""Tests for OLIVER 3.0 incremental NDJSON chat streaming, idempotency, and pooled OllamaProvider."""

from __future__ import annotations

import json
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app.models.conversation import Conversation, Message
from backend.app.services.ai_provider import (
    AIProvider,
    OllamaProvider,
    ProviderStatus,
)
from backend.app.services.chat_service import ChatService
import backend.app.services.chat_service as cs_mod


def _auth_header(client: TestClient, email: str = "streamuser@example.com") -> tuple[dict[str, str], str]:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Stream User"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, email


def test_chat_stream_incremental_tokens_persistence_and_idempotency(client: TestClient, db_session):
    """POST /api/chat/stream streams NDJSON tokens, persists full turn atomically, and honors idempotency."""

    class StreamingMockProvider(AIProvider):
        def __init__(self) -> None:
            self.stream_calls = 0

        async def generate_response(self, prompt: str, system_prompt: str = "", history=None):
            return f"Full: {prompt}", 15.0

        async def stream_chat_result(self, prompt: str, system_prompt: str = "", history=None):
            self.stream_calls += 1
            for tok in ("Hello ", "streamed ", "world!"):
                yield {"type": "token", "delta": tok}
            from backend.app.services.ai_provider import AIResult
            yield {
                "type": "result",
                "result": AIResult(
                    reply="Hello streamed world!",
                    latency_ms=42.5,
                    model="ollama/llama3.2",
                    status=ProviderStatus.SUCCESS,
                ),
                "ttft_ms": 12.3,
            }

        async def check_health(self):
            return True, "llama3.2:latest", ""

    ChatService.clear_idempotency_cache()
    headers, _ = _auth_header(client, "stream_ok@example.com")
    mock_prov = StreamingMockProvider()

    with patch.object(cs_mod, "ai_provider", mock_prov):
        r1 = client.post(
            "/api/chat/stream",
            headers=headers,
            json={"message": "Explain gravity briefly", "request_id": "stream-req-1"},
        )
        assert r1.status_code == 200
        lines1 = [json.loads(ln) for ln in r1.text.strip().splitlines() if ln.strip()]
        tokens1 = [ev["delta"] for ev in lines1 if ev.get("type") == "token"]
        done1 = [ev for ev in lines1 if ev.get("type") == "done"]

        assert tokens1 == ["Hello ", "streamed ", "world!"]
        assert len(done1) == 1
        assert done1[0]["reply"] == "Hello streamed world!"
        assert done1[0]["ttft_ms"] == 12.3
        conv_id = done1[0]["conversation_id"]
        assert conv_id

        # Second call with same request_id hits idempotency cache without re-invoking Ollama
        r2 = client.post(
            "/api/chat/stream",
            headers=headers,
            json={"message": "Explain gravity briefly", "request_id": "stream-req-1"},
        )
        assert r2.status_code == 200
        done2 = [json.loads(ln) for ln in r2.text.strip().splitlines() if ln.strip()][-1]
        assert done2["reply"] == "Hello streamed world!"
        assert done2["cached"] is True
        assert mock_prov.stream_calls == 1

    # Verify DB persisted exactly 1 conversation & 2 messages (user + assistant)
    db_session.expire_all()
    convs = db_session.query(Conversation).filter_by(id=conv_id).all()
    msgs = db_session.query(Message).filter_by(conversation_id=conv_id).order_by(Message.created_at.asc()).all()
    assert len(convs) == 1
    assert [m.role for m in msgs] == ["user", "assistant"]
    assert msgs[1].content == "Hello streamed world!"

    # Legacy POST /api/chat contract stays unchanged
    with patch.object(cs_mod, "ai_provider", mock_prov):
        legacy = client.post(
            "/api/chat",
            headers=headers,
            json={"message": "Follow-up", "conversation_id": conv_id},
        )
        assert legacy.status_code == 200
        assert legacy.json()["conversation_id"] == conv_id
        assert legacy.json()["reply"] == "Full: Follow-up"


def test_chat_stream_failure_leaves_zero_partial_writes(client: TestClient, db_session):
    """Unavailable or incomplete stream must not persist phantom conversations or partial assistant replies."""

    class FailingStreamProvider(AIProvider):
        async def generate_response(self, prompt: str, system_prompt: str = "", history=None):
            return "Local AI is offline. Please start Ollama.", 10.0

        async def stream_chat_result(self, prompt: str, system_prompt: str = "", history=None):
            yield {"type": "token", "delta": "Partial "}
            from backend.app.services.ai_provider import AIResult, UNAVAILABLE_MESSAGE
            yield {
                "type": "result",
                "result": AIResult(
                    reply=UNAVAILABLE_MESSAGE,
                    latency_ms=25.0,
                    model="ollama/llama3.2",
                    status=ProviderStatus.CONNECTION_ERROR,
                ),
                "ttft_ms": 5.0,
            }

        async def check_health(self):
            return False, "llama3.2", "offline"

    ChatService.clear_idempotency_cache()
    headers, _ = _auth_header(client, "stream_fail@example.com")

    with patch.object(cs_mod, "ai_provider", FailingStreamProvider()):
        resp = client.post(
            "/api/chat/stream",
            headers=headers,
            json={"message": "Will fail", "request_id": "fail-stream-1"},
        )
        assert resp.status_code == 200
        events = [json.loads(ln) for ln in resp.text.strip().splitlines() if ln.strip()]
        assert events[-1]["type"] == "done"
        assert events[-1]["unavailable"] is True
        assert events[-1]["conversation_id"] == ""

    db_session.expire_all()
    assert db_session.query(Conversation).count() == 0
    assert db_session.query(Message).count() == 0


def test_ollama_provider_streams_ndjson_and_reuses_pooled_client():
    """Verify OllamaProvider parses NDJSON chunks, skips invalid lines, and reuses AsyncClient on loop."""
    import asyncio

    async def _run():
        provider = OllamaProvider()
        c1, owns1 = await provider._get_shared_client(read_timeout=30.0)
        c2, owns2 = await provider._get_shared_client(read_timeout=30.0)
        assert owns1 is False and owns2 is False
        assert c1 is c2

        ndjson_body = (
            '{"message":{"content":"Fast "},"done":false}\n'
            'INVALID_JSON_LINE\n'
            '{"message":{"content":"answer."},"done":true}\n'
        )

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=ndjson_body.encode("utf-8"))

        provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        provider._client_loop = asyncio.get_running_loop()
        provider._client_timeout_sig = (5.0, float(provider._effective_read_timeout()))

        tokens: list[str] = []
        final_ev = None
        async for ev in provider.stream_chat_result("Test prompt"):
            if ev["type"] == "token":
                tokens.append(ev["delta"])
            elif ev["type"] == "result":
                final_ev = ev

        assert tokens == ["Fast ", "answer."]
        assert final_ev is not None
        assert final_ev["result"].is_success
        assert final_ev["result"].reply == "Fast answer."
        await provider.aclose()

    asyncio.run(_run())
