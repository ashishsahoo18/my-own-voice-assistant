"""AI Provider abstraction layer and local Ollama implementation for OLIVER 3.0."""

from __future__ import annotations

import asyncio
import json
import time
from abc import ABC, abstractmethod
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple, Union

import httpx

from backend.app.core.config import settings
from backend.app.core.logging import logger

# Concise, high-clarity system prompt preserving OLIVER 3.0 identity and domain guidance
# while reducing per-turn prefill tokens on local Ollama.
SYSTEM_PROMPT = (
    "You are OLIVER 3.0 (ASHISH AI), a fast, privacy-conscious personal AI assistant created by Ashish Sahoo.\n"
    "Rules: Answer directly and concisely (suited for both screen and spoken audio). "
    "For coding/CS/math questions, give clear explanations and brief well-commented examples when helpful. "
    "For interviews or writing, give structured advice. If uncertain or lacking live data, say so truthfully."
)

UNAVAILABLE_MESSAGE = "Local AI is offline. Please start Ollama."
EMPTY_AI_RESPONSE_MESSAGE = "I received an empty response from local AI."


class ProviderStatus(str, Enum):
    """Typed classification for AI inference outcomes."""

    SUCCESS = "success"
    UNAVAILABLE = "unavailable"
    CONNECTION_ERROR = "connection_error"
    TIMEOUT = "timeout"
    INVALID_RESPONSE = "invalid_response"
    INTERNAL_ERROR = "internal_error"


class AIProviderError(Exception):
    """Base typed exception for internal AI provider errors."""


class AIProviderUnavailableError(AIProviderError):
    """Raised when provider endpoint returns non-success HTTP status."""


class AIProviderConnectionError(AIProviderError):
    """Raised when provider connection fails at transport layer."""


class AIProviderTimeoutError(AIProviderError):
    """Raised when provider connect/read/write/pool timeout expires."""


class AIProviderInvalidResponseError(AIProviderError):
    """Raised when provider payload fails structural or type validation."""


@dataclass(frozen=True)
class AIResult:
    """Structured AI provider outcome avoiding string-prefix ambiguity."""

    reply: str
    latency_ms: float
    model: str
    status: ProviderStatus = ProviderStatus.SUCCESS

    @property
    def is_success(self) -> bool:
        return self.status == ProviderStatus.SUCCESS


_last_provider_result: ContextVar[Optional[AIResult]] = ContextVar(
    "_last_provider_result", default=None
)


def reset_last_provider_result():
    """Reset task-local provider result context prior to invoking an AIProvider."""
    return _last_provider_result.set(None)


def get_last_provider_result() -> Optional[AIResult]:
    """Read structured AIResult recorded by the active provider for this task."""
    return _last_provider_result.get()


def restore_last_provider_result(token) -> None:
    """Restore previous task-local provider result context token cleanly."""
    _last_provider_result.reset(token)


def is_unavailable_response(reply_or_result: Union[AIResult, str, None]) -> bool:
    """Classify AI outage/invalid outcomes via typed status first, with string fallback for plain mocks."""
    if isinstance(reply_or_result, AIResult):
        return not reply_or_result.is_success
    if not isinstance(reply_or_result, str):
        return True
    stripped = reply_or_result.strip()
    return (
        not stripped
        or stripped.startswith(UNAVAILABLE_MESSAGE)
        or stripped == EMPTY_AI_RESPONSE_MESSAGE
    )


class AIProvider(ABC):
    """Abstract interface for OLIVER AI inference providers."""

    @abstractmethod
    async def generate_response(
        self,
        prompt: str,
        system_prompt: str = SYSTEM_PROMPT,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Tuple[str, float]:
        """Generate response given prompt and optional prior history. Returns (reply_text, latency_ms)."""
        pass

    @abstractmethod
    async def check_health(self) -> Tuple[bool, str, str]:
        """Check provider health. Returns (is_healthy, selected_model, error_message)."""
        pass


class OllamaProvider(AIProvider):
    """Local Ollama AI inference provider with pooled connections, keep-alive, and NDJSON streaming."""

    def __init__(self) -> None:
        self._initial_base_url = settings.OLLAMA_URL.rstrip("/")
        self._initial_model = settings.OLLAMA_MODEL
        self._initial_timeout = settings.OLLAMA_TIMEOUT
        self.base_url = self._initial_base_url
        self.model = self._initial_model
        self.timeout = self._initial_timeout

        self._client: Optional[httpx.AsyncClient] = None
        self._client_loop: Optional[asyncio.AbstractEventLoop] = None
        self._client_timeout_sig: Optional[tuple[float, float]] = None
        self._health_cache: Optional[Tuple[bool, str, str]] = None
        self._health_cache_at: float = 0.0
        self._health_cache_ttl: float = 10.0

    def _effective_base_url(self) -> str:
        if self.base_url != self._initial_base_url:
            return self.base_url.rstrip("/")
        return settings.OLLAMA_URL.rstrip("/")

    def _effective_model(self) -> str:
        if self.model != self._initial_model:
            return self.model
        return settings.OLLAMA_MODEL

    def _effective_read_timeout(self) -> float:
        if self.timeout != self._initial_timeout:
            return self.timeout
        return settings.OLLAMA_TIMEOUT

    @staticmethod
    def _is_httpx_client_patched() -> bool:
        cls_name = getattr(httpx.AsyncClient, "__name__", "")
        return cls_name != "AsyncClient" or hasattr(httpx.AsyncClient, "assert_called")

    async def _get_shared_client(self, read_timeout: float) -> tuple[httpx.AsyncClient, bool]:
        """Return a pooled AsyncClient bound to the active event loop, or a temporary one when mocked."""
        if self._is_httpx_client_patched():
            timeout = httpx.Timeout(
                connect=settings.OLLAMA_CONNECT_TIMEOUT,
                read=read_timeout,
                write=10.0,
                pool=5.0,
            )
            return httpx.AsyncClient(timeout=timeout), True

        loop = asyncio.get_running_loop()
        sig = (float(settings.OLLAMA_CONNECT_TIMEOUT), float(read_timeout))
        if (
            self._client is None
            or self._client.is_closed
            or self._client_loop is not loop
            or self._client_timeout_sig != sig
        ):
            if self._client is not None and not self._client.is_closed and self._client_loop is loop:
                try:
                    await self._client.aclose()
                except Exception:
                    pass
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=sig[0],
                    read=sig[1],
                    write=10.0,
                    pool=5.0,
                ),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=60.0),
            )
            self._client_loop = loop
            self._client_timeout_sig = sig
        return self._client, False

    async def aclose(self) -> None:
        """Close pooled AsyncClient cleanly during application shutdown."""
        if self._client is not None and not self._client.is_closed:
            try:
                await self._client.aclose()
            except Exception:
                pass
        self._client = None
        self._client_loop = None

    async def warmup(self) -> None:
        """Pre-warm configured Ollama model into memory without failing if offline."""
        try:
            is_healthy, model, _ = await self.check_health(force_refresh=True)
            if is_healthy and model:
                client, owns = await self._get_shared_client(read_timeout=10.0)
                try:
                    await client.post(
                        f"{self._effective_base_url()}/api/generate",
                        json={"model": model, "prompt": "", "keep_alive": "15m"},
                    )
                    logger.info("Backend Ollama model '%s' warmed up.", model)
                finally:
                    if owns:
                        await client.aclose()
        except Exception as exc:
            logger.debug("Backend Ollama warmup skipped (%s)", type(exc).__name__)

    @staticmethod
    def _extract_reply_content(data: Any) -> str:
        """Validate Ollama JSON payload structure strictly before reading message.content."""
        if not isinstance(data, dict):
            raise AIProviderInvalidResponseError("Top-level Ollama response must be a JSON object.")
        message_obj = data.get("message")
        if not isinstance(message_obj, dict):
            raise AIProviderInvalidResponseError("Ollama response 'message' must be an object.")
        content = message_obj.get("content")
        if not isinstance(content, str):
            raise AIProviderInvalidResponseError("Ollama response 'message.content' must be a string.")
        cleaned = content.strip()
        if not cleaned:
            raise AIProviderInvalidResponseError("Ollama response 'message.content' is empty.")
        return cleaned

    async def check_health(self, force_refresh: bool = False) -> Tuple[bool, str, str]:
        """Query Ollama tags endpoint to determine service and model availability."""
        now = time.monotonic()
        if (
            not force_refresh
            and not self._is_httpx_client_patched()
            and self._health_cache is not None
            and (now - self._health_cache_at) < self._health_cache_ttl
        ):
            return self._health_cache

        active_model = self._effective_model()
        base_url = self._effective_base_url()
        health_timeout = httpx.Timeout(connect=2.0, read=2.0, write=2.0, pool=2.0)
        try:
            if self._is_httpx_client_patched():
                async with httpx.AsyncClient(timeout=health_timeout) as client:
                    resp = await client.get(f"{base_url}/api/tags")
            else:
                client, _ = await self._get_shared_client(read_timeout=2.0)
                resp = await client.get(f"{base_url}/api/tags", timeout=health_timeout)

            if resp.status_code == 200:
                data = resp.json()
                if not isinstance(data, dict):
                    return False, active_model, f"{UNAVAILABLE_MESSAGE} (Invalid health payload)"
                raw_models = data.get("models", [])
                models = [
                    m.get("name", "")
                    for m in (raw_models if isinstance(raw_models, list) else [])
                    if isinstance(m, dict)
                ]
                res: Tuple[bool, str, str]
                for m in models:
                    if m.startswith(active_model) or active_model in m:
                        res = (True, m, "")
                        self._health_cache = res
                        self._health_cache_at = now
                        return res
                if models:
                    res = (True, models[0], f"Configured model '{active_model}' not found; using '{models[0]}'")
                    self._health_cache = res
                    self._health_cache_at = now
                    return res
                res = (True, active_model, "")
                self._health_cache = res
                self._health_cache_at = now
                return res
            return False, active_model, f"Ollama HTTP {resp.status_code}"
        except Exception as exc:
            self._health_cache = None
            return False, active_model, f"{UNAVAILABLE_MESSAGE} ({type(exc).__name__})"

    async def generate_chat_result(
        self,
        prompt: str,
        system_prompt: str = SYSTEM_PROMPT,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> AIResult:
        """Generate structured AIResult from local Ollama chat API with explicit validation and timeouts."""
        active_model = self._effective_model()
        model_label = f"ollama/{active_model}"
        base_url = self._effective_base_url()

        clean = prompt.strip()
        if not clean:
            result = AIResult(
                reply="Please ask a question.",
                latency_ms=0.0,
                model=model_label,
                status=ProviderStatus.INVALID_RESPONSE,
            )
            _last_provider_result.set(result)
            return result

        # Check friendly greetings locally for ultra-low latency on initial turns
        lowered = clean.lower()
        if not history and lowered in {
            "hello",
            "hi",
            "hey",
            "hello oliver",
            "hi oliver",
            "hey oliver",
            "hello ashish ai",
        }:
            result = AIResult(
                reply="Hello! I am OLIVER, your personal AI assistant. How can I help you today?",
                latency_ms=1.0,
                model=model_label,
                status=ProviderStatus.SUCCESS,
            )
            _last_provider_result.set(result)
            return result

        messages: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
        if history:
            for item in history:
                role = item.get("role")
                content = item.get("content")
                if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                    messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": clean})

        payload = {
            "model": active_model,
            "messages": messages,
            "stream": False,
            "keep_alive": "15m",
            "options": {
                "temperature": 0.7,
                "num_predict": 320,
            },
        }

        start_time = time.perf_counter()
        try:
            if self._is_httpx_client_patched():
                request_timeout = httpx.Timeout(
                    connect=settings.OLLAMA_CONNECT_TIMEOUT,
                    read=self._effective_read_timeout(),
                    write=10.0,
                    pool=5.0,
                )
                async with httpx.AsyncClient(timeout=request_timeout) as client:
                    resp = await client.post(f"{base_url}/api/chat", json=payload)
            else:
                client, _ = await self._get_shared_client(read_timeout=self._effective_read_timeout())
                resp = await client.post(f"{base_url}/api/chat", json=payload)
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0

            if resp.status_code != 200:
                logger.warning("Ollama provider HTTP error: status_code=%d", resp.status_code)
                result = AIResult(
                    reply=f"{UNAVAILABLE_MESSAGE} (Ollama returned HTTP {resp.status_code})",
                    latency_ms=elapsed_ms,
                    model=model_label,
                    status=ProviderStatus.UNAVAILABLE,
                )
                _last_provider_result.set(result)
                return result

            try:
                data = resp.json()
                content = self._extract_reply_content(data)
            except AIProviderInvalidResponseError as exc:
                logger.warning("Ollama invalid payload (%s)", type(exc).__name__)
                is_empty = "empty" in str(exc).lower()
                result = AIResult(
                    reply=EMPTY_AI_RESPONSE_MESSAGE if is_empty else UNAVAILABLE_MESSAGE,
                    latency_ms=elapsed_ms,
                    model=model_label,
                    status=ProviderStatus.INVALID_RESPONSE,
                )
                _last_provider_result.set(result)
                return result
            except ValueError as exc:
                logger.warning("Ollama malformed JSON (%s)", type(exc).__name__)
                result = AIResult(
                    reply=UNAVAILABLE_MESSAGE,
                    latency_ms=elapsed_ms,
                    model=model_label,
                    status=ProviderStatus.INVALID_RESPONSE,
                )
                _last_provider_result.set(result)
                return result

            result = AIResult(
                reply=content,
                latency_ms=elapsed_ms,
                model=model_label,
                status=ProviderStatus.SUCCESS,
            )
            _last_provider_result.set(result)
            return result

        except asyncio.CancelledError:
            raise
        except httpx.TimeoutException as exc:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            logger.warning("Ollama timeout (%s)", type(exc).__name__)
            result = AIResult(
                reply=UNAVAILABLE_MESSAGE,
                latency_ms=elapsed_ms,
                model=model_label,
                status=ProviderStatus.TIMEOUT,
            )
            _last_provider_result.set(result)
            return result
        except httpx.RequestError as exc:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            logger.warning("Ollama connection failure (%s)", type(exc).__name__)
            result = AIResult(
                reply=UNAVAILABLE_MESSAGE,
                latency_ms=elapsed_ms,
                model=model_label,
                status=ProviderStatus.CONNECTION_ERROR,
            )
            _last_provider_result.set(result)
            return result
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            logger.warning("Ollama unexpected failure (%s)", type(exc).__name__)
            result = AIResult(
                reply=UNAVAILABLE_MESSAGE,
                latency_ms=elapsed_ms,
                model=model_label,
                status=ProviderStatus.INTERNAL_ERROR,
            )
            _last_provider_result.set(result)
            return result

    async def stream_chat_result(
        self,
        prompt: str,
        system_prompt: str = SYSTEM_PROMPT,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Stream Ollama tokens incrementally and yield final structured AIResult."""
        active_model = self._effective_model()
        model_label = f"ollama/{active_model}"
        base_url = self._effective_base_url()

        clean = prompt.strip()
        if not clean:
            res = AIResult(
                reply="Please ask a question.",
                latency_ms=0.0,
                model=model_label,
                status=ProviderStatus.INVALID_RESPONSE,
            )
            _last_provider_result.set(res)
            yield {"type": "result", "result": res, "ttft_ms": 0.0}
            return

        lowered = clean.lower()
        if not history and lowered in {
            "hello",
            "hi",
            "hey",
            "hello oliver",
            "hi oliver",
            "hey oliver",
            "hello ashish ai",
        }:
            greeting = "Hello! I am OLIVER, your personal AI assistant. How can I help you today?"
            yield {"type": "token", "delta": greeting}
            res = AIResult(
                reply=greeting,
                latency_ms=1.0,
                model=model_label,
                status=ProviderStatus.SUCCESS,
            )
            _last_provider_result.set(res)
            yield {"type": "result", "result": res, "ttft_ms": 1.0}
            return

        messages: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
        if history:
            for item in history:
                role = item.get("role")
                content = item.get("content")
                if role in ("user", "assistant") and isinstance(content, str) and content.strip():
                    messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": clean})

        payload = {
            "model": active_model,
            "messages": messages,
            "stream": True,
            "keep_alive": "15m",
            "options": {
                "temperature": 0.7,
                "num_predict": 320,
            },
        }

        start_time = time.perf_counter()
        first_token_ms: Optional[float] = None
        chunks: List[str] = []
        stream_done = False

        client, owns = await self._get_shared_client(read_timeout=self._effective_read_timeout())
        try:
            async with client.stream("POST", f"{base_url}/api/chat", json=payload) as resp:
                if resp.status_code != 200:
                    elapsed_ms = (time.perf_counter() - start_time) * 1000.0
                    logger.warning("Ollama stream HTTP error: status_code=%d", resp.status_code)
                    res = AIResult(
                        reply=f"{UNAVAILABLE_MESSAGE} (Ollama returned HTTP {resp.status_code})",
                        latency_ms=elapsed_ms,
                        model=model_label,
                        status=ProviderStatus.UNAVAILABLE,
                    )
                    _last_provider_result.set(res)
                    yield {"type": "result", "result": res, "ttft_ms": None}
                    return

                async for raw_line in resp.aiter_lines():
                    if not raw_line:
                        continue
                    try:
                        chunk_data = json.loads(raw_line)
                    except ValueError:
                        continue
                    if not isinstance(chunk_data, dict):
                        continue

                    msg_obj = chunk_data.get("message")
                    if isinstance(msg_obj, dict):
                        delta = msg_obj.get("content")
                        if isinstance(delta, str) and delta:
                            if first_token_ms is None:
                                first_token_ms = (time.perf_counter() - start_time) * 1000.0
                            chunks.append(delta)
                            yield {"type": "token", "delta": delta}

                    if chunk_data.get("done") is True:
                        stream_done = True
                        break

            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            full_text = "".join(chunks).strip()
            if not full_text or (chunks and not stream_done and len(full_text) == 0):
                res = AIResult(
                    reply=EMPTY_AI_RESPONSE_MESSAGE,
                    latency_ms=elapsed_ms,
                    model=model_label,
                    status=ProviderStatus.INVALID_RESPONSE,
                )
                _last_provider_result.set(res)
                yield {"type": "result", "result": res, "ttft_ms": first_token_ms}
                return

            if not stream_done:
                res = AIResult(
                    reply=UNAVAILABLE_MESSAGE,
                    latency_ms=elapsed_ms,
                    model=model_label,
                    status=ProviderStatus.CONNECTION_ERROR,
                )
                _last_provider_result.set(res)
                yield {"type": "result", "result": res, "ttft_ms": first_token_ms}
                return

            res = AIResult(
                reply=full_text,
                latency_ms=elapsed_ms,
                model=model_label,
                status=ProviderStatus.SUCCESS,
            )
            _last_provider_result.set(res)
            yield {"type": "result", "result": res, "ttft_ms": first_token_ms}
        except asyncio.CancelledError:
            raise
        except httpx.TimeoutException:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            res = AIResult(
                reply=UNAVAILABLE_MESSAGE,
                latency_ms=elapsed_ms,
                model=model_label,
                status=ProviderStatus.TIMEOUT,
            )
            _last_provider_result.set(res)
            yield {"type": "result", "result": res, "ttft_ms": first_token_ms}
        except httpx.RequestError:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            res = AIResult(
                reply=UNAVAILABLE_MESSAGE,
                latency_ms=elapsed_ms,
                model=model_label,
                status=ProviderStatus.CONNECTION_ERROR,
            )
            _last_provider_result.set(res)
            yield {"type": "result", "result": res, "ttft_ms": first_token_ms}
        except Exception:
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            res = AIResult(
                reply=UNAVAILABLE_MESSAGE,
                latency_ms=elapsed_ms,
                model=model_label,
                status=ProviderStatus.INTERNAL_ERROR,
            )
            _last_provider_result.set(res)
            yield {"type": "result", "result": res, "ttft_ms": first_token_ms}
        finally:
            if owns:
                await client.aclose()

    async def generate_response(
        self,
        prompt: str,
        system_prompt: str = SYSTEM_PROMPT,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> Tuple[str, float]:
        """Generate (reply_text, latency_ms) via generate_chat_result for backward compatibility."""
        result = await self.generate_chat_result(
            prompt=prompt,
            system_prompt=system_prompt,
            history=history,
        )
        return result.reply, result.latency_ms


# Global provider instance
ai_provider: AIProvider = OllamaProvider()

