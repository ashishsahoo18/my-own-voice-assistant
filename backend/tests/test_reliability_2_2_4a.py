"""Focused reliability hardening tests for Stage 2.2.4A."""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from starlette.requests import Request
from starlette.testclient import TestClient

import backend.app.services.chat_service as chat_service_mod
from backend.app.core.config import settings
from backend.app.core.logging import SensitiveDataFilter
from backend.app.main import app, global_exception_handler
from backend.app.models.user import User
from backend.app.schemas.chat import ChatRequest, ChatResponse
from backend.app.services.ai_provider import (
    EMPTY_AI_RESPONSE_MESSAGE,
    UNAVAILABLE_MESSAGE,
    OllamaProvider,
    ProviderStatus,
)
from backend.app.services.chat_service import (
    ChatService,
    _idempotency_cache,
    _inflight_entries,
)


def _register_and_headers(client, email: str) -> dict[str, str]:
    resp = client.post(
        "/api/auth/register",
        json={"email": email, "password": "SecurePassword123!", "full_name": "Rel User"},
    )
    assert resp.status_code == 201
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _create_db_user(db_session, email: str) -> User:
    u = User(email=email, hashed_password="non_secret_test_hash", full_name="Async Rel User")
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    db_session.expunge(u)
    return u


# ------------------------------------------------------------------------------
# 1. Cache Expiration, LRU Max Size & In-Flight Coordination
# ------------------------------------------------------------------------------


def test_idempotency_cache_expiration_eviction_and_lru_bounds(client):
    """Expired entries are purged cleanly and LRU max size evicts least-recently-used keys."""
    ChatService.clear_idempotency_cache()

    r1 = ChatResponse(conversation_id="c1", reply="r1", latency_ms=1.0, model="ollama/llama3.2")
    r2 = ChatResponse(conversation_id="c2", reply="r2", latency_ms=1.0, model="ollama/llama3.2")
    r3 = ChatResponse(conversation_id="c3", reply="r3", latency_ms=1.0, model="ollama/llama3.2")

    with (
        patch.object(settings, "CHAT_IDEMPOTENCY_TTL_SECONDS", 10),
        patch.object(settings, "CHAT_IDEMPOTENCY_MAX_ENTRIES", 2),
    ):
        # Store k1 at t=100, k2 at t=101
        ChatService._store_idempotency_response("u1:k1", r1, now=100.0)
        ChatService._store_idempotency_response("u1:k2", r2, now=101.0)
        assert list(_idempotency_cache.keys()) == ["u1:k1", "u1:k2"]

        # Access k1 at t=102 -> moves k1 to MRU, so k2 becomes LRU
        hit_k1 = ChatService._get_cached_idempotency_response("u1:k1", now=102.0)
        assert hit_k1 == r1
        assert list(_idempotency_cache.keys()) == ["u1:k2", "u1:k1"]

        # Store k3 at t=103 -> exceeds max=2, must evict u1:k2 (LRU), keeping u1:k1 and u1:k3
        ChatService._store_idempotency_response("u1:k3", r3, now=103.0)
        assert set(_idempotency_cache.keys()) == {"u1:k1", "u1:k3"}

        # At t=111, u1:k1 expired (100+10=110 <= 111) and must be physically removed on lookup
        assert ChatService._get_cached_idempotency_response("u1:k1", now=111.0) is None
        assert "u1:k1" not in _idempotency_cache
        assert set(_idempotency_cache.keys()) == {"u1:k3"}


def test_idempotency_ttl_expiration_triggers_fresh_inference(client):
    """Expired cached response triggers fresh AI call and removes expired entry."""
    ChatService.clear_idempotency_cache()
    headers = _register_and_headers(client, "ttl_expire@example.com")
    provider = chat_service_mod.ai_provider
    provider.call_history.clear()

    with (
        patch.object(settings, "CHAT_IDEMPOTENCY_TTL_SECONDS", 5),
        patch("backend.app.services.chat_service._monotonic_now", side_effect=[100.0, 100.0, 106.0, 106.0]),
    ):
        resp1 = client.post(
            "/api/chat",
            headers=headers,
            json={"message": "First run", "request_id": "ttl-req-1"},
        )
        assert resp1.status_code == 200
        assert len(provider.call_history) == 1

        # Second call at t=106 (after 5s TTL) misses cache and runs again
        resp2 = client.post(
            "/api/chat",
            headers=headers,
            json={"message": "Second run", "request_id": "ttl-req-1"},
        )
        assert resp2.status_code == 200
        assert len(provider.call_history) == 2


def test_concurrent_duplicate_requests_success_failure_cancellation_and_eviction(db_session):
    """Verify safe in-flight coalescing without overwriting active coordination objects or leaking."""
    user = _create_db_user(db_session, "concurrent_inflight@example.com")

    async def scenario():
        # --- 1. Concurrent success: AI called ONCE, waiter receives cached result, cache eviction safe ---
        ChatService.clear_idempotency_cache()
        gate_start = asyncio.Event()
        gate_finish = asyncio.Event()
        call_count = 0

        async def slow_ok_provider(prompt: str, history=None):
            nonlocal call_count
            call_count += 1
            gate_start.set()
            await gate_finish.wait()
            return "Single computed reply", 12.0

        with (
            patch.object(chat_service_mod.ai_provider, "generate_response", new=slow_ok_provider),
            patch.object(settings, "CHAT_IDEMPOTENCY_MAX_ENTRIES", 1),
        ):
            req = ChatRequest(message="Coalesce me", request_id="dup-success-1")
            t1 = asyncio.create_task(ChatService.process_chat(db_session, user, req))
            await gate_start.wait()

            # Evicting idempotency cache while t1 is in flight must NOT disturb _inflight_entries
            ChatService._store_idempotency_response(
                "other:key",
                ChatResponse(conversation_id="cx", reply="rx", latency_ms=1.0, model="ollama/llama3.2"),
                now=time_now(),
            )
            assert f"{user.id}:dup-success-1" in _inflight_entries
            orig_inflight = _inflight_entries[f"{user.id}:dup-success-1"]

            t2 = asyncio.create_task(ChatService.process_chat(db_session, user, req))
            await asyncio.sleep(0)
            assert _inflight_entries[f"{user.id}:dup-success-1"] is orig_inflight

            gate_finish.set()
            res1, res2 = await asyncio.gather(t1, t2)

        assert call_count == 1
        assert res1 == res2
        assert res1.reply == "Single computed reply"
        assert _inflight_entries == {}

        # --- 2. Concurrent failure: initiator fails 503 -> waiter receives 503 without extra call ---
        ChatService.clear_idempotency_cache()
        fail_start = asyncio.Event()
        fail_release = asyncio.Event()
        fail_calls = 0

        async def failing_provider(prompt: str, history=None):
            nonlocal fail_calls
            fail_calls += 1
            fail_start.set()
            await fail_release.wait()
            raise RuntimeError("boom")

        with patch.object(chat_service_mod.ai_provider, "generate_response", new=failing_provider):
            req_f = ChatRequest(message="Coalesce fail", request_id="dup-fail-1")
            tf1 = asyncio.create_task(ChatService.process_chat(db_session, user, req_f))
            await fail_start.wait()
            tf2 = asyncio.create_task(ChatService.process_chat(db_session, user, req_f))
            await asyncio.sleep(0)
            fail_release.set()
            outcomes = await asyncio.gather(tf1, tf2, return_exceptions=True)

        assert fail_calls == 1
        assert all(isinstance(o, HTTPException) and o.status_code == 503 for o in outcomes)
        assert _inflight_entries == {}

        # --- 3. Wait duration beyond 30s & safe 504 without overwriting active _inflight_entries ---
        ChatService.clear_idempotency_cache()
        captured_wait_timeouts = []
        real_wait_for = asyncio.wait_for

        async def spy_wait_for(aw, timeout=None):
            captured_wait_timeouts.append(timeout)
            return await real_wait_for(aw, timeout=timeout)

        long_start = asyncio.Event()
        long_release = asyncio.Event()

        async def long_provider(prompt: str, history=None):
            long_start.set()
            await long_release.wait()
            return "Finished after long wait", 35.0

        with (
            patch.object(chat_service_mod.ai_provider, "generate_response", new=long_provider),
            patch("backend.app.services.chat_service.asyncio.wait_for", side_effect=spy_wait_for),
            patch.object(settings, "OLLAMA_TIMEOUT", 120.0),
        ):
            req_l = ChatRequest(message="Long wait test", request_id="dup-long-1")
            tl1 = asyncio.create_task(ChatService.process_chat(db_session, user, req_l))
            await long_start.wait()
            tl2 = asyncio.create_task(ChatService.process_chat(db_session, user, req_l))
            await asyncio.sleep(0)
            long_release.set()
            rl1, rl2 = await asyncio.gather(tl1, tl2)

        assert rl1 == rl2
        assert captured_wait_timeouts and captured_wait_timeouts[0] == 135.0
        assert captured_wait_timeouts[0] > 30.0
        assert _inflight_entries == {}

        # If waiter times out, it returns 504 and does NOT replace initiator's entry
        ChatService.clear_idempotency_cache()
        to_start = asyncio.Event()
        to_release = asyncio.Event()

        async def slow_initiator(prompt: str, history=None):
            to_start.set()
            await to_release.wait()
            return "Initiator done", 10.0

        async def force_timeout_wait_for(aw, timeout=None):
            # Cancel/close passed coroutine cleanly and raise TimeoutError immediately
            if hasattr(aw, "close"):
                aw.close()
            raise asyncio.TimeoutError

        with patch.object(chat_service_mod.ai_provider, "generate_response", new=slow_initiator):
            req_to = ChatRequest(message="Timeout waiter", request_id="dup-timeout-1")
            tto1 = asyncio.create_task(ChatService.process_chat(db_session, user, req_to))
            await to_start.wait()
            active_obj = _inflight_entries[f"{user.id}:dup-timeout-1"]

            with patch(
                "backend.app.services.chat_service.asyncio.wait_for",
                side_effect=force_timeout_wait_for,
            ):
                with pytest.raises(HTTPException) as exc_info:
                    await ChatService.process_chat(db_session, user, req_to)
            assert exc_info.value.status_code == 504
            assert _inflight_entries.get(f"{user.id}:dup-timeout-1") is active_obj

            to_release.set()
            done_res = await tto1
            assert done_res.reply == "Initiator done"
        assert _inflight_entries == {}

        # --- 4. Cancellation of initiator cleans up _inflight_entries and notifies waiter ---
        ChatService.clear_idempotency_cache()
        c_start = asyncio.Event()
        c_hang = asyncio.Event()

        async def hang_provider(prompt: str, history=None):
            c_start.set()
            await c_hang.wait()
            return "never", 0.0

        with patch.object(chat_service_mod.ai_provider, "generate_response", new=hang_provider):
            req_c = ChatRequest(message="Cancel me", request_id="dup-cancel-1")
            tc1 = asyncio.create_task(ChatService.process_chat(db_session, user, req_c))
            await c_start.wait()
            tc2 = asyncio.create_task(ChatService.process_chat(db_session, user, req_c))
            await asyncio.sleep(0)
            tc1.cancel()
            with pytest.raises(asyncio.CancelledError):
                await tc1
            with pytest.raises(HTTPException) as w_exc:
                await tc2
            assert w_exc.value.status_code == 503
        assert _inflight_entries == {}

    def time_now() -> float:
        import time

        return time.monotonic()

    asyncio.run(scenario())


# ------------------------------------------------------------------------------
# 2. OllamaProvider Timeouts, Validation & Dynamic Model Reporting
# ------------------------------------------------------------------------------


def test_ollama_provider_timeouts_connection_and_payload_validation(client, db_session):
    """Verify separate HTTPX timeouts, error classifications, strict JSON validation, and configured model."""
    provider = OllamaProvider()
    captured_timeouts = []

    def make_client_ctx(outcome):
        mock_client = MagicMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        if isinstance(outcome, BaseException):
            mock_client.post = AsyncMock(side_effect=outcome)
        else:
            mock_client.post = AsyncMock(return_value=outcome)

        def factory(*args, **kwargs):
            captured_timeouts.append(kwargs.get("timeout"))
            return mock_client

        return factory

    async def check_all():
        # 1. ConnectTimeout
        with (
            patch.object(settings, "OLLAMA_CONNECT_TIMEOUT", 4.5),
            patch.object(settings, "OLLAMA_TIMEOUT", 95.0),
            patch(
                "backend.app.services.ai_provider.httpx.AsyncClient",
                side_effect=make_client_ctx(httpx.ConnectTimeout("connect timed out")),
            ),
        ):
            r = await provider.generate_chat_result("hi?")
        assert r.status == ProviderStatus.TIMEOUT
        assert not r.is_success
        assert r.reply == UNAVAILABLE_MESSAGE
        t = captured_timeouts[-1]
        assert isinstance(t, httpx.Timeout)
        assert t.connect == 4.5 and t.read == 95.0 and t.write == 10.0 and t.pool == 5.0

        # 2. ReadTimeout
        with patch(
            "backend.app.services.ai_provider.httpx.AsyncClient",
            side_effect=make_client_ctx(httpx.ReadTimeout("read timed out")),
        ):
            r = await provider.generate_chat_result("hi?")
        assert r.status == ProviderStatus.TIMEOUT
        assert r.reply == UNAVAILABLE_MESSAGE

        # 2b. WriteTimeout and PoolTimeout also classify as ProviderStatus.TIMEOUT cleanly
        for timeout_exc in (
            httpx.WriteTimeout("write timed out"),
            httpx.PoolTimeout("pool timed out"),
        ):
            with patch(
                "backend.app.services.ai_provider.httpx.AsyncClient",
                side_effect=make_client_ctx(timeout_exc),
            ):
                r_to = await provider.generate_chat_result("hi?")
            assert r_to.status == ProviderStatus.TIMEOUT
            assert r_to.reply == UNAVAILABLE_MESSAGE

        # 2c. Unexpected internal error classifies as INTERNAL_ERROR without leaking exception details
        with patch(
            "backend.app.services.ai_provider.httpx.AsyncClient",
            side_effect=make_client_ctx(RuntimeError("internal secret socket error")),
        ):
            r_int = await provider.generate_chat_result("hi?")
        assert r_int.status == ProviderStatus.INTERNAL_ERROR
        assert r_int.reply == UNAVAILABLE_MESSAGE

        # 3. ConnectError
        with patch(
            "backend.app.services.ai_provider.httpx.AsyncClient",
            side_effect=make_client_ctx(httpx.ConnectError("connection refused")),
        ):
            r = await provider.generate_chat_result("hi?")
        assert r.status == ProviderStatus.CONNECTION_ERROR
        assert r.reply == UNAVAILABLE_MESSAGE

        # 4. Malformed JSON
        req_obj = httpx.Request("POST", "http://localhost:11434/api/chat")
        with patch(
            "backend.app.services.ai_provider.httpx.AsyncClient",
            side_effect=make_client_ctx(httpx.Response(200, request=req_obj, content=b"{bad-json")),
        ):
            r = await provider.generate_chat_result("hi?")
        assert r.status == ProviderStatus.INVALID_RESPONSE
        assert r.reply == UNAVAILABLE_MESSAGE

        # 5. Missing 'message'
        with patch(
            "backend.app.services.ai_provider.httpx.AsyncClient",
            side_effect=make_client_ctx(httpx.Response(200, request=req_obj, json={"done": True})),
        ):
            r = await provider.generate_chat_result("hi?")
        assert r.status == ProviderStatus.INVALID_RESPONSE

        # 6. Non-dict top-level and non-dict 'message' (None)
        for bad_body in (["not-a-dict"], {"message": None}, {"message": "string-msg"}):
            with patch(
                "backend.app.services.ai_provider.httpx.AsyncClient",
                side_effect=make_client_ctx(httpx.Response(200, request=req_obj, json=bad_body)),
            ):
                r = await provider.generate_chat_result("hi?")
            assert r.status == ProviderStatus.INVALID_RESPONSE

        # 7. Missing / empty / non-string content
        for bad_msg in ({}, {"content": "   "}, {"content": 123}, {"content": None}):
            with patch(
                "backend.app.services.ai_provider.httpx.AsyncClient",
                side_effect=make_client_ctx(
                    httpx.Response(200, request=req_obj, json={"message": bad_msg})
                ),
            ):
                r = await provider.generate_chat_result("hi?")
            assert r.status == ProviderStatus.INVALID_RESPONSE
        # Empty whitespace content specifically preserves EMPTY_AI_RESPONSE_MESSAGE
        assert r.reply == UNAVAILABLE_MESSAGE  # from {"content": None}
        with patch(
            "backend.app.services.ai_provider.httpx.AsyncClient",
            side_effect=make_client_ctx(
                httpx.Response(200, request=req_obj, json={"message": {"content": "   "}})
            ),
        ):
            r_empty = await provider.generate_chat_result("hi?")
        assert r_empty.status == ProviderStatus.INVALID_RESPONSE
        assert r_empty.reply == EMPTY_AI_RESPONSE_MESSAGE

        # 8. Valid response & dynamic configured model name (even if reply echoes UNAVAILABLE_MESSAGE text)
        with (
            patch.object(settings, "OLLAMA_MODEL", "mistral-nemo:latest"),
            patch(
                "backend.app.services.ai_provider.httpx.AsyncClient",
                side_effect=make_client_ctx(
                    httpx.Response(
                        200,
                        request=req_obj,
                        json={"message": {"content": f"{UNAVAILABLE_MESSAGE} is just a string example."}},
                    )
                ),
            ),
        ):
            r_ok = await provider.generate_chat_result("Quote the banner")
        assert r_ok.status == ProviderStatus.SUCCESS
        assert r_ok.is_success
        assert r_ok.model == "ollama/mistral-nemo:latest"
        assert UNAVAILABLE_MESSAGE in r_ok.reply

    asyncio.run(check_all())

    # Verify ChatService uses dynamic model from settings/provider in ChatResponse
    headers = _register_and_headers(client, "dynamic_model@example.com")
    with patch.object(settings, "OLLAMA_MODEL", "qwen2.5:7b"):
        chat_resp = client.post("/api/chat", headers=headers, json={"message": "Model test"})
        assert chat_resp.status_code == 200
        assert chat_resp.json()["model"] == "ollama/qwen2.5:7b"


# ------------------------------------------------------------------------------
# 3. Request Input Bounds & Character-Budget History Tests
# ------------------------------------------------------------------------------


def test_request_input_length_and_history_char_budget(client):
    """Reject empty/whitespace/oversized prompts & request_ids; enforce newest-first char budget."""
    headers = _register_and_headers(client, "bounds_2_2_4a@example.com")
    provider = chat_service_mod.ai_provider
    provider.call_history.clear()

    # Empty, whitespace-only, oversized prompt (>8000), oversized/blank request_id
    assert client.post("/api/chat", headers=headers, json={"message": ""}).status_code == 422
    assert client.post("/api/chat", headers=headers, json={"message": "   \t\n "}).status_code == 422
    assert client.post("/api/chat", headers=headers, json={"message": "x" * 8001}).status_code == 422
    assert (
        client.post(
            "/api/chat", headers=headers, json={"message": "Valid", "request_id": "r" * 129}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/chat", headers=headers, json={"message": "Valid", "request_id": "   "}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/chat", headers=headers, json={"message": "Valid", "conversation_id": ""}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/chat", headers=headers, json={"message": "Valid", "conversation_id": "   "}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/chat", headers=headers, json={"message": "Valid", "conversation_id": "c" * 65}
        ).status_code
        == 422
    )

    # Message count limit & character budget test:
    # Each MockAIProvider turn creates: user ("Prompt N - 1234567890", 21 chars)
    # and assistant ("Mock AI answer to: Prompt N - 1234567890", 40 chars) => 61 chars per pair.
    with (
        patch.object(settings, "CHAT_HISTORY_LIMIT", 10),
        patch.object(settings, "CHAT_HISTORY_MAX_CHARS", 125),
    ):
        cid = client.post(
            "/api/chat", headers=headers, json={"message": "Prompt 1 - 1234567890"}
        ).json()["conversation_id"]
        client.post("/api/chat", headers=headers, json={"conversation_id": cid, "message": "Prompt 2 - 1234567890"})
        client.post("/api/chat", headers=headers, json={"conversation_id": cid, "message": "Prompt 3 - 1234567890"})

        # Turn 4 sees 6 messages (183 chars total); budget=125 keeps newest 4 messages (2+3 = 122 chars) in order
        client.post("/api/chat", headers=headers, json={"conversation_id": cid, "message": "Prompt 4 - 1234567890"})
        hist = provider.call_history[-1]["history"]
        total_chars = sum(len(m["content"]) for m in hist)
        assert total_chars <= 125
        assert [(m["role"], m["content"]) for m in hist] == [
            ("user", "Prompt 2 - 1234567890"),
            ("assistant", "Mock AI answer to: Prompt 2 - 1234567890"),
            ("user", "Prompt 3 - 1234567890"),
            ("assistant", "Mock AI answer to: Prompt 3 - 1234567890"),
        ]


# ------------------------------------------------------------------------------
# 4. Logging Redaction & Global Exception Handler Tests
# ------------------------------------------------------------------------------


def test_sensitive_data_filter_uri_and_secret_regression():
    """SensitiveDataFilter masks URI credentials without dropping hosts/paths and keeps legacy rules."""
    flt = SensitiveDataFilter()

    cases = [
        (
            "DB failed on postgresql+psycopg://my_db_user:SuperSecret123!@127.0.0.1:5432/oliver_db",
            "postgresql+psycopg://***MASKED***:***MASKED***@127.0.0.1:5432/oliver_db",
            ("my_db_user", "SuperSecret123!"),
        ),
        (
            "Proxy http://alice:pw999@proxy.local:8080/ollama/api/chat",
            "http://***MASKED***:***MASKED***@proxy.local:8080/ollama/api/chat",
            ("alice", "pw999"),
        ),
        (
            "HTTPS endpoint https://svc:tok_abc@host.invalid/v1",
            "https://***MASKED***:***MASKED***@host.invalid/v1",
            ("svc", "tok_abc"),
        ),
        (
            "Auth password='abc', token='xyz', Bearer eyJabc.def.ghi, refresh_token='rt123'",
            "***MASKED***",
            ("abc", "xyz", "eyJabc.def.ghi", "rt123"),
        ),
        (
            "Unquoted password=rawpass123 token=rawtok456 jwt=eyJhbGciOiJIUzI1NiJ9 api_key=secretKey99=",
            "password=***MASKED*** token=***MASKED*** jwt=***MASKED*** api_key=***MASKED***",
            ("rawpass123", "rawtok456", "eyJhbGciOiJIUzI1NiJ9", "secretKey99="),
        ),
    ]

    for raw_msg, expected_substr, forbidden_secrets in cases:
        rec = logging.LogRecord("oliver_backend", logging.ERROR, __file__, 1, raw_msg, None, None)
        assert flt.filter(rec) is True
        assert expected_substr in rec.msg
        for secret in forbidden_secrets:
            assert secret not in rec.msg

    # Dict args redaction regression
    dict_rec = logging.LogRecord(
        "oliver_backend",
        logging.INFO,
        __file__,
        1,
        "Auth payload",
        {"password": "pw", "safe": "ok"},
        None,
    )
    flt.filter(dict_rec)
    assert dict_rec.args["password"] == "***MASKED***"
    assert dict_rec.args["safe"] == "ok"


def test_global_exception_handler_http_validation_and_cancellation(client):
    """Unhandled exceptions return generic 500 without leaks; HTTPException, 422, and CancelledError preserved."""
    headers = _register_and_headers(client, "exc_handler@example.com")

    # 1. HTTPException (404) preserved
    assert client.get("/api/conversations/nonexistent-id", headers=headers).status_code == 404

    # 2. RequestValidationError (422) preserved
    assert client.post("/api/chat", headers=headers, json={"message": "   "}).status_code == 422

    # 3. Unhandled Exception inside route converted cleanly to sanitized 500
    with (
        patch.object(
            chat_service_mod.ChatService,
            "get_user_conversations",
            side_effect=RuntimeError("postgresql://admin:leakedpass@127.0.0.1/oliver_db"),
        ),
        TestClient(app, raise_server_exceptions=False) as safe_client,
    ):
        err_resp = safe_client.get("/api/conversations", headers=headers)
        assert err_resp.status_code == 500
        assert err_resp.json() == {"detail": "Internal server error."}
        assert "leakedpass" not in err_resp.text
        assert "postgresql" not in err_resp.text

    # 4. asyncio.CancelledError is never swallowed by global_exception_handler
    scope = {"type": "http", "method": "GET", "path": "/api/conversations", "headers": []}
    fake_req = Request(scope)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(global_exception_handler(fake_req, asyncio.CancelledError()))

    # 5. Normal chat logs do not log private prompt content
    captured_records: list[logging.LogRecord] = []

    class CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured_records.append(record)

    from backend.app.core.logging import logger as app_logger
    cap = CaptureHandler()
    app_logger.addHandler(cap)
    try:
        secret_prompt = "PRIVATE_PROMPT_CANARY_987654"
        r_chat = client.post("/api/chat", headers=headers, json={"message": secret_prompt})
        assert r_chat.status_code == 200
        joined_logs = "\n".join(rec.getMessage() for rec in captured_records)
        assert secret_prompt not in joined_logs
    finally:
        app_logger.removeHandler(cap)
