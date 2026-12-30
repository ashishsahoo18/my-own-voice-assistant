"""Regression tests for OLIVER 3.0 Low-Latency Voice, HTTP Streaming Client, and Session Reuse."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import httpx
import pytest

from ai.ai_service import AIService
from desktop.api_client.auth import AuthManager
from desktop.api_client.client import OLIVERBackendClient
from desktop.api_client.exceptions import AmbiguousTimeoutError
from desktop.api_client.token_store import WindowsCredentialStore
from voice.stt.vosk_engine import VoskSTTEngine


class _MemStore(WindowsCredentialStore):
    def __init__(self) -> None:
        super().__init__(service_name="OLIVER_STREAM_TEST")
        self._keyring_available = False
        self._data: dict[str, str] = {}

    def save_refresh_token(self, email: str, refresh_token: str) -> bool:
        self._data[email.lower()] = refresh_token
        return True

    def get_refresh_token(self, email: str) -> str | None:
        return self._data.get(email.lower())

    def delete_refresh_token(self, email: str) -> bool:
        return self._data.pop(email.lower(), None) is not None


def test_backend_client_chat_stream_tokens_fallback_and_interruption() -> None:
    """Verify OLIVERBackendClient.chat_stream streams deltas, falls back cleanly on 404, and detects broken streams."""
    auth = AuthManager(token_store=_MemStore())
    auth.set_session("stream@example.com", "valid-jwt", expires_in=900)

    def stream_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat/stream":
            lines = (
                json.dumps({"type": "token", "delta": "Hi "}) + "\n"
                + json.dumps({"type": "token", "delta": "there!"}) + "\n"
                + json.dumps({
                    "type": "done",
                    "conversation_id": "conv-stream-1",
                    "reply": "Hi there!",
                    "latency_ms": 18.4,
                    "ttft_ms": 4.2,
                    "model": "ollama/llama3.2",
                }) + "\n"
            )
            return httpx.Response(200, content=lines.encode("utf-8"))
        return httpx.Response(404)

    client = OLIVERBackendClient(
        auth_manager=auth,
        http_client=httpx.Client(transport=httpx.MockTransport(stream_handler)),
    )
    seen: list[str] = []
    out = client.chat_stream("Hello", request_id="req-stream-1", on_token=seen.append)
    assert seen == ["Hi ", "there!"]
    assert out["reply"] == "Hi there!"
    assert out["conversation_id"] == "conv-stream-1"

    # 404 fallback to POST /api/chat
    def fallback_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat/stream":
            return httpx.Response(404, json={"detail": "Not Found"})
        if request.url.path == "/api/chat":
            return httpx.Response(
                200,
                json={"conversation_id": "conv-legacy", "reply": "Legacy OK", "latency_ms": 9.0, "model": "m"},
            )
        return httpx.Response(404)

    fb_client = OLIVERBackendClient(
        auth_manager=auth,
        http_client=httpx.Client(transport=httpx.MockTransport(fallback_handler)),
    )
    fb_seen: list[str] = []
    fb_out = fb_client.chat_stream("Hello", request_id="req-fb-1", on_token=fb_seen.append)
    assert fb_seen == ["Legacy OK"]
    assert fb_out["conversation_id"] == "conv-legacy"

    # Broken stream without 'done' raises AmbiguousTimeoutError
    def broken_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=(json.dumps({"type": "token", "delta": "Cut off"}) + "\n").encode("utf-8"))

    broken_client = OLIVERBackendClient(
        auth_manager=auth,
        http_client=httpx.Client(transport=httpx.MockTransport(broken_handler)),
    )
    with pytest.raises(AmbiguousTimeoutError):
        broken_client.chat_stream("Hello", request_id="req-broken-1")


def test_vosk_recognizer_pooling_reset_and_partial_skip() -> None:
    """Verify Vosk skips PartialResult when on_partial is None and safely recycles resettable recognizers."""
    eng = VoskSTTEngine(language="en-us")
    eng._is_initialized = True
    eng._model = MagicMock()

    mock_rec = MagicMock()
    mock_rec.AcceptWaveform.return_value = False
    mock_rec.FinalResult.return_value = json.dumps({"text": "hello oliver", "result": [{"word": "hello", "conf": 0.9}]})

    with patch("voice.stt.vosk_engine.VoskSTTEngine._is_recognizer_patched", return_value=False):
        eng._rec_pool[16000] = mock_rec
        sess = eng.start_streaming_session(language="en-us", sample_rate=16000)
        sess.feed_pcm(b"\x01\x00" * 256, on_partial=None)
        mock_rec.PartialResult.assert_not_called()
        res = sess.finalize()
        assert res.text == "hello oliver"
        mock_rec.Reset.assert_called_once()
        # Returned cleanly to pool for instant next utterance reuse
        assert 16000 in eng._rec_pool


def test_ai_service_uses_persistent_session_and_respects_mocks() -> None:
    """Verify AIService instantiates requests.Session for keep-alive while honoring patched module requests."""
    svc = AIService()
    assert svc._session is not None
    assert svc._health_cache_ttl >= 60.0

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"models": [{"name": "llama3.2:latest"}]}
    with patch("ai.ai_service.requests.get", return_value=mock_resp) as m_get:
        ok, _url, model, _avail, _err = svc.check_health(force_refresh=True)
        assert ok is True
        assert model == "llama3.2:latest"
        m_get.assert_called_once()
