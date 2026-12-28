"""Central HTTP Client for OLIVER 3.0 Backend Integration."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from typing import Any, Callable, Optional

import httpx

from desktop.api_client.auth import AuthManager
from desktop.api_client.exceptions import (
    AmbiguousTimeoutError,
    AuthenticationError,
    BackendConnectionError,
    BackendRateLimitError,
    BackendServerError,
    OLIVERClientError,
    TokenExpiredError,
)

logger = logging.getLogger("oliver.api_client.client")


class OLIVERBackendClient:
    """Manages secure HTTP communication, authentication, error classification, and idempotency."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        connect_timeout: float = 5.0,
        read_timeout: float = 30.0,
        auth_manager: Optional[AuthManager] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth = auth_manager or AuthManager()
        self._custom_client = http_client is not None
        self._client = http_client or httpx.Client(
            timeout=httpx.Timeout(
                connect=connect_timeout,
                read=read_timeout,
                write=5.0,
                pool=5.0,
            )
        )

    def close(self) -> None:
        """Close the underlying HTTPX client connection pool."""
        if not self._custom_client:
            self._client.close()

    def check_health(self) -> tuple[bool, dict[str, Any]]:
        """Probe GET /api/health to verify backend connectivity."""
        url = f"{self.base_url}/api/health"
        try:
            resp = self._client.get(url, timeout=3.0)
            if resp.status_code == 200:
                return True, resp.json()
            return False, {"status_code": resp.status_code, "text": resp.text}
        except Exception as exc:
            return False, {"error": str(exc)}

    def login(self, email: str, password: str) -> dict[str, Any]:
        """Authenticate user with email and password."""
        return self.auth.login(self._client, self.base_url, email, password)

    def logout(self) -> bool:
        """Log out the current user session."""
        return self.auth.logout(self._client, self.base_url)

    def chat(
        self,
        message: str,
        conversation_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Send chat message with client-generated idempotency request_id.
        
        Triages errors strictly:
        - ConnectError: Backend down -> raises BackendConnectionError (safe for local fallback)
        - ReadTimeout: In-flight execution -> raises AmbiguousTimeoutError (never blind fallback)
        - 401 Unauthorized: Transparently refreshes token and retries once
        """
        token = self.auth.get_valid_access_token(self._client, self.base_url)
        if not token:
            raise AuthenticationError("User is not authenticated. Please log in.", status_code=401)

        req_id = request_id or str(uuid.uuid4())
        url = f"{self.base_url}/api/chat"
        payload = {
            "message": message,
            "conversation_id": conversation_id,
            "request_id": req_id,
        }
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Request-ID": req_id,
            "Content-Type": "application/json",
        }

        # First attempt
        try:
            resp = self._send_chat_request(url, payload, headers)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise BackendConnectionError(f"Backend connection refused: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise AmbiguousTimeoutError(
                f"Backend chat generation timed out after request was sent (request_id={req_id})."
            ) from exc
        except httpx.RequestError as exc:
            raise BackendConnectionError(f"Backend request error: {exc}") from exc

        # Handle 401 retry with fresh token
        if resp.status_code == 401:
            logger.info("Received 401 on /api/chat. Attempting transparent token refresh...")
            try:
                new_token = self.auth.refresh_tokens(self._client, self.base_url, force=True)
                headers["Authorization"] = f"Bearer {new_token}"
                resp = self._send_chat_request(url, payload, headers)
            except TokenExpiredError:
                raise
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                raise BackendConnectionError(f"Backend connection lost during refresh: {exc}") from exc
            except httpx.TimeoutException as exc:
                raise AmbiguousTimeoutError(f"Chat retry timed out (request_id={req_id}).") from exc
            except httpx.RequestError as exc:
                raise BackendConnectionError(f"Backend request error during retry: {exc}") from exc

        if resp.status_code == 200:
            return resp.json()
        self._raise_for_http_error(resp, context="chat")

    def _send_chat_request(self, url: str, payload: dict[str, Any], headers: dict[str, str]) -> httpx.Response:
        """Internal helper for executing POST /api/chat."""
        return self._client.post(url, json=payload, headers=headers)

    def chat_stream(
        self,
        message: str,
        conversation_id: Optional[str] = None,
        request_id: Optional[str] = None,
        on_token: Optional[Callable[[str], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> dict[str, Any]:
        """Stream chat tokens from POST /api/chat/stream with automatic fallback to POST /api/chat."""
        token = self.auth.get_valid_access_token(self._client, self.base_url)
        if not token:
            raise AuthenticationError("User is not authenticated. Please log in.", status_code=401)

        req_id = request_id or str(uuid.uuid4())
        url = f"{self.base_url}/api/chat/stream"
        payload = {
            "message": message,
            "conversation_id": conversation_id,
            "request_id": req_id,
        }
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Request-ID": req_id,
            "Content-Type": "application/json",
        }

        for attempt in range(2):
            tokens_seen: list[str] = []
            try:
                with self._client.stream("POST", url, json=payload, headers=headers) as resp:
                    if resp.status_code == 401 and attempt == 0:
                        new_token = self.auth.refresh_tokens(self._client, self.base_url, force=True)
                        headers["Authorization"] = f"Bearer {new_token}"
                        continue
                    if resp.status_code in (404, 405):
                        fallback_resp = self.chat(
                            message=message,
                            conversation_id=conversation_id,
                            request_id=req_id,
                        )
                        if on_token and fallback_resp.get("reply"):
                            on_token(str(fallback_resp["reply"]))
                        return fallback_resp
                    if resp.status_code != 200:
                        # Trigger body read for proper HTTP error mapping
                        resp.read()
                        self._raise_for_http_error(resp, context="chat stream")

                    done_payload: Optional[dict[str, Any]] = None
                    for line in resp.iter_lines():
                        if cancel_event and cancel_event.is_set():
                            break
                        if not line:
                            continue
                        try:
                            event = json.loads(line)
                        except ValueError:
                            continue
                        if not isinstance(event, dict):
                            continue

                        ev_type = event.get("type")
                        if ev_type == "token":
                            delta = str(event.get("delta") or "")
                            if delta:
                                tokens_seen.append(delta)
                                if on_token:
                                    on_token(delta)
                        elif ev_type == "error":
                            status_code = int(event.get("status_code") or 500)
                            detail = str(event.get("detail") or "Streaming error.")
                            if status_code == 404:
                                raise OLIVERClientError(detail, status_code=404)
                            if status_code == 409:
                                raise OLIVERClientError(detail, status_code=409)
                            if status_code == 401:
                                raise AuthenticationError(detail, status_code=401)
                            raise BackendServerError(detail, status_code=status_code)
                        elif ev_type == "done":
                            done_payload = event
                            break

                    if cancel_event and cancel_event.is_set():
                        return {
                            "conversation_id": conversation_id or "",
                            "reply": "".join(tokens_seen),
                            "latency_ms": 0.0,
                            "model": "",
                            "cancelled": True,
                        }
                    if done_payload is not None:
                        if not tokens_seen and done_payload.get("reply") and on_token:
                            on_token(str(done_payload["reply"]))
                        return {
                            "conversation_id": done_payload.get("conversation_id", ""),
                            "reply": done_payload.get("reply", "".join(tokens_seen)),
                            "latency_ms": float(done_payload.get("latency_ms") or 0.0),
                            "ttft_ms": done_payload.get("ttft_ms"),
                            "model": str(done_payload.get("model") or ""),
                        }
                    raise AmbiguousTimeoutError(
                        f"Stream closed before completion confirmation (request_id={req_id})."
                    )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                raise BackendConnectionError(f"Backend connection refused: {exc}") from exc
            except httpx.TimeoutException as exc:
                raise AmbiguousTimeoutError(
                    f"Backend chat stream timed out (request_id={req_id})."
                ) from exc
            except httpx.RequestError as exc:
                if tokens_seen:
                    raise AmbiguousTimeoutError(
                        f"Backend stream interrupted mid-response (request_id={req_id})."
                    ) from exc
                raise BackendConnectionError(f"Backend request error: {exc}") from exc

        raise AuthenticationError("Authentication failed after token refresh.", status_code=401)

    def reconcile_conversation(
        self,
        conversation_id: Optional[str],
        request_id: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Query GET /api/conversations/{id}/messages to verify whether an in-flight prompt was answered."""
        if not conversation_id:
            return None

        token = self.auth.get_valid_access_token(self._client, self.base_url)
        if not token:
            return None

        url = f"{self.base_url}/api/conversations/{conversation_id}/messages"
        headers = {"Authorization": f"Bearer {token}"}

        try:
            resp = self._client.get(url, headers=headers, timeout=5.0)
            if resp.status_code == 200:
                data = resp.json()
                messages = data.get("messages", [])
                if messages and messages[-1].get("role") == "assistant":
                    # Last recorded message is from assistant
                    return messages[-1]
            return None
        except Exception as exc:
            logger.warning("Reconciliation query failed: %s", exc)
            return None

    def _raise_for_http_error(self, resp: httpx.Response, context: str = "request") -> None:
        """Map HTTP error responses cleanly to typed OLIVERClientError subclasses."""
        if resp.status_code == 401:
            raise AuthenticationError("Authentication failed after token refresh.", status_code=401)
        if resp.status_code == 403:
            raise AuthenticationError("Access forbidden: account inactive or unauthorized.", status_code=403)
        if resp.status_code == 404:
            raise OLIVERClientError("Conversation not found or access denied.", status_code=404)
        if resp.status_code == 409:
            raise OLIVERClientError("Conversation was modified concurrently. Please retry.", status_code=409)
        if resp.status_code == 429:
            raise BackendRateLimitError("Rate limit exceeded. Please wait a moment.", status_code=429)
        if resp.status_code >= 500:
            raise BackendServerError(f"Backend {context} error: {resp.text}", status_code=resp.status_code)
        raise OLIVERClientError(f"Unexpected {context} response: {resp.text}", status_code=resp.status_code)

    def _request_with_auth_retry(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        context: str = "request",
    ) -> Any:
        """Execute an authenticated HTTP request with transparent 401 refresh and typed error mapping."""
        token = self.auth.get_valid_access_token(self._client, self.base_url)
        if not token:
            raise AuthenticationError("User is not authenticated.", status_code=401)

        url = f"{self.base_url}{path}"
        headers = {"Authorization": f"Bearer {token}"}

        def _send() -> httpx.Response:
            return self._client.request(method, url, headers=headers, params=params, json=json_body)

        try:
            resp = _send()
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise BackendConnectionError(f"Backend connection refused: {exc}") from exc
        except httpx.TimeoutException as exc:
            raise BackendConnectionError(f"Backend request timed out: {exc}") from exc
        except httpx.RequestError as exc:
            raise BackendConnectionError(f"Backend request failed: {exc}") from exc

        if resp.status_code == 401:
            new_token = self.auth.refresh_tokens(self._client, self.base_url, force=True)
            headers["Authorization"] = f"Bearer {new_token}"
            try:
                resp = _send()
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                raise BackendConnectionError(f"Backend connection lost during refresh: {exc}") from exc
            except httpx.TimeoutException as exc:
                raise BackendConnectionError(f"Backend request timed out during retry: {exc}") from exc
            except httpx.RequestError as exc:
                raise BackendConnectionError(f"Backend request failed during retry: {exc}") from exc

        if 200 <= resp.status_code < 300:
            return resp.json()
        self._raise_for_http_error(resp, context=context)

    def get_conversations(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """List conversations for authenticated user with pagination."""
        return self._request_with_auth_retry(
            "GET",
            "/api/conversations",
            params={"limit": limit, "offset": offset},
            context="conversations",
        )

    def create_conversation(self, title: Optional[str] = None) -> dict[str, Any]:
        """Create a new conversation for the authenticated user."""
        payload = {"title": title} if title is not None else {}
        return self._request_with_auth_retry(
            "POST",
            "/api/conversations",
            json_body=payload,
            context="conversation creation",
        )

    def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        """Retrieve metadata for a single conversation."""
        return self._request_with_auth_retry(
            "GET",
            f"/api/conversations/{conversation_id}",
            context="conversation retrieval",
        )

    def update_conversation(self, conversation_id: str, title: str) -> dict[str, Any]:
        """Update title on an owned conversation."""
        return self._request_with_auth_retry(
            "PATCH",
            f"/api/conversations/{conversation_id}",
            json_body={"title": title},
            context="conversation update",
        )

    def delete_conversation(self, conversation_id: str) -> dict[str, Any]:
        """Delete an owned conversation."""
        return self._request_with_auth_retry(
            "DELETE",
            f"/api/conversations/{conversation_id}",
            context="conversation deletion",
        )

    def get_conversation_messages(self, conversation_id: str) -> dict[str, Any]:
        """Retrieve ordered messages for a conversation."""
        return self._request_with_auth_retry(
            "GET",
            f"/api/conversations/{conversation_id}/messages",
            context="conversation messages",
        )
