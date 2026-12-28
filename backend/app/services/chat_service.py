"""Chat service managing user-isolated conversations, messages, and AI generation."""

from __future__ import annotations

import asyncio
import inspect
import json
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Dict, List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.core.logging import logger
from backend.app.models.conversation import Conversation, Message
from backend.app.models.user import User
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
from backend.app.services.ai_provider import (
    AIResult,
    ProviderStatus,
    ai_provider,
    get_last_provider_result,
    is_unavailable_response,
    reset_last_provider_result,
    restore_last_provider_result,
)


@dataclass(frozen=True)
class _IdempotencyEntry:
    expires_at: float
    response: ChatResponse


@dataclass
class _InFlightRequest:
    event: asyncio.Event = field(default_factory=asyncio.Event)
    response: Optional[ChatResponse] = None
    error: Optional[BaseException] = None


def _monotonic_now() -> float:
    """Module-local monotonic clock wrapper for deterministic cache TTL testing."""
    return time.monotonic()


# Process-local single-worker cache and in-flight coordinator.
# NOTE: Does NOT provide cross-process (multi-worker) or restart-durable idempotency.
_idempotency_cache: OrderedDict[str, _IdempotencyEntry] = OrderedDict()
_inflight_entries: Dict[str, _InFlightRequest] = {}


class ChatService:
    """Chat service with mandatory user-id filtering for absolute isolation."""

    @classmethod
    def clear_idempotency_cache(cls) -> None:
        """Clear in-memory idempotency cache and in-flight coordination state."""
        _idempotency_cache.clear()
        _inflight_entries.clear()

    @staticmethod
    def _purge_expired_idempotency_entries(now: float) -> None:
        """Evict all expired entries from the process-local idempotency cache."""
        expired_keys = [
            key for key, entry in list(_idempotency_cache.items()) if entry.expires_at <= now
        ]
        for key in expired_keys:
            _idempotency_cache.pop(key, None)

    @staticmethod
    def _get_cached_idempotency_response(
        cache_key: str, now: float
    ) -> Optional[ChatResponse]:
        """Lookup active idempotency entry, purging expired items and refreshing LRU order."""
        ChatService._purge_expired_idempotency_entries(now)
        entry = _idempotency_cache.get(cache_key)
        if entry is None:
            return None
        _idempotency_cache.move_to_end(cache_key)
        return entry.response

    @staticmethod
    def _store_idempotency_response(
        cache_key: str, response: ChatResponse, now: float
    ) -> None:
        """Store committed response in bounded LRU + TTL cache."""
        ChatService._purge_expired_idempotency_entries(now)
        if cache_key in _idempotency_cache:
            _idempotency_cache.pop(cache_key, None)
        _idempotency_cache[cache_key] = _IdempotencyEntry(
            expires_at=now + settings.CHAT_IDEMPOTENCY_TTL_SECONDS,
            response=response,
        )
        _idempotency_cache.move_to_end(cache_key)
        max_entries = max(1, settings.CHAT_IDEMPOTENCY_MAX_ENTRIES)
        while len(_idempotency_cache) > max_entries:
            _idempotency_cache.popitem(last=False)

    @staticmethod
    def _release_session(db: Session, expunge_loaded: bool = False) -> None:
        """Close real SQLAlchemy sessions cleanly so no connection remains checked out."""
        if isinstance(db, Session):
            try:
                if expunge_loaded:
                    db.expunge_all()
                if db.in_transaction():
                    db.rollback()
            finally:
                db.close()

    @staticmethod
    def _get_owned_conversation_by_id(
        db: Session, user_id: str, conversation_id: str
    ) -> Conversation:
        """Fetch a conversation strictly owned by user_id or raise uniform 404."""
        conversation = db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        ).scalar_one_or_none()

        if not conversation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found or access denied.",
            )
        return conversation

    @staticmethod
    def _get_owned_conversation(
        db: Session, user: User, conversation_id: str
    ) -> Conversation:
        """Fetch a conversation strictly owned by the authenticated user or raise uniform 404."""
        return ChatService._get_owned_conversation_by_id(
            db=db, user_id=user.id, conversation_id=conversation_id
        )

    @staticmethod
    def _to_conversation_response(conversation: Conversation) -> ConversationResponse:
        """Map Conversation ORM instance to response schema."""
        return ConversationResponse(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
        )

    @staticmethod
    def create_conversation(
        db: Session, user: User, req: ConversationCreateRequest
    ) -> ConversationResponse:
        """Create a new conversation strictly owned by the authenticated user."""
        conversation = Conversation(
            user_id=user.id,
            title=req.title if req.title is not None else "New Chat",
        )
        try:
            db.add(conversation)
            db.commit()
            db.refresh(conversation)
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Conversation creation failed (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Database error while creating conversation.",
            ) from exc

        return ChatService._to_conversation_response(conversation)

    @staticmethod
    def _get_recent_history(
        db: Session,
        user_id: str,
        conversation_id: str,
        limit: Optional[int] = None,
        max_chars: Optional[int] = None,
    ) -> List[Dict[str, str]]:
        """Fetch bounded prior messages within both count and character budgets in chronological order."""
        effective_limit = settings.CHAT_HISTORY_LIMIT if limit is None else limit
        effective_max_chars = (
            settings.CHAT_HISTORY_MAX_CHARS if max_chars is None else max_chars
        )
        if effective_limit <= 0 or effective_max_chars <= 0:
            return []

        recent_desc = db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.user_id == user_id,
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(effective_limit)
        ).scalars().all()

        selected_desc: List[Dict[str, str]] = []
        total_chars = 0
        for msg in recent_desc:
            if msg.role not in ("user", "assistant") or not isinstance(msg.content, str):
                continue
            if not msg.content.strip():
                continue
            msg_len = len(msg.content)
            if total_chars + msg_len > effective_max_chars:
                break
            selected_desc.append({"role": msg.role, "content": msg.content})
            total_chars += msg_len
        return list(reversed(selected_desc))

    @staticmethod
    async def _invoke_provider(
        prompt: str, history: List[Dict[str, str]]
    ) -> AIResult:
        """Invoke active AI provider and normalize outcome into structured AIResult."""
        params = inspect.signature(ai_provider.generate_response).parameters
        supports_history = "history" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )
        token = reset_last_provider_result()
        try:
            if supports_history:
                reply_text, latency_ms = await ai_provider.generate_response(
                    prompt, history=history
                )
            else:
                reply_text, latency_ms = await ai_provider.generate_response(prompt)
            recorded = get_last_provider_result()
        finally:
            restore_last_provider_result(token)

        if recorded is not None:
            return recorded

        status_val = (
            ProviderStatus.UNAVAILABLE
            if is_unavailable_response(reply_text)
            else ProviderStatus.SUCCESS
        )
        return AIResult(
            reply=reply_text,
            latency_ms=latency_ms,
            model=f"ollama/{settings.OLLAMA_MODEL}",
            status=status_val,
        )

    @staticmethod
    def _next_turn_timestamps(
        snapshot_updated_at: Optional[datetime], is_new_conversation: bool
    ) -> Tuple[datetime, datetime]:
        """Return strictly ordered UTC timestamps for (user_msg, assistant_msg)."""
        now_utc = datetime.now(timezone.utc)
        user_ts = now_utc
        if not is_new_conversation and snapshot_updated_at is not None:
            prev_ts = snapshot_updated_at
            if prev_ts.tzinfo is None:
                prev_ts = prev_ts.replace(tzinfo=timezone.utc)
            if user_ts <= prev_ts:
                user_ts = prev_ts + timedelta(microseconds=1)
        assistant_ts = user_ts + timedelta(microseconds=1)
        return user_ts, assistant_ts

    @staticmethod
    async def process_chat(db: Session, user: User, req: ChatRequest) -> ChatResponse:
        """Process chat turn using 3-phase short-session transactions and optimistic CAS concurrency."""
        user_id = str(user.id)
        cache_key: Optional[str] = None
        inflight: Optional[_InFlightRequest] = None
        is_initiator = False

        if req.request_id:
            cache_key = f"{user_id}:{req.request_id}"
            now_mono = _monotonic_now()
            cached_resp = ChatService._get_cached_idempotency_response(cache_key, now_mono)
            if cached_resp is not None:
                ChatService._release_session(db, expunge_loaded=True)
                return cached_resp

            existing_inflight = _inflight_entries.get(cache_key)
            if existing_inflight is not None:
                # Duplicate concurrent waiter: release DB session/connection before waiting,
                # and never overwrite initiator's coordination entry.
                ChatService._release_session(db, expunge_loaded=True)
                wait_timeout = settings.OLLAMA_TIMEOUT + 15.0
                try:
                    await asyncio.wait_for(
                        existing_inflight.event.wait(), timeout=wait_timeout
                    )
                except asyncio.TimeoutError as exc:
                    raise HTTPException(
                        status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                        detail="Duplicate chat request is still processing. Please retry shortly.",
                    ) from exc

                if existing_inflight.response is not None:
                    return existing_inflight.response
                if existing_inflight.error is not None:
                    if isinstance(existing_inflight.error, HTTPException):
                        raise HTTPException(
                            status_code=existing_inflight.error.status_code,
                            detail=existing_inflight.error.detail,
                        )
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Concurrent chat request failed or was cancelled.",
                    )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Concurrent chat request completed without a result.",
                )

            inflight = _InFlightRequest()
            _inflight_entries[cache_key] = inflight
            is_initiator = True

        try:
            clean_prompt = req.message.strip()
            conv_id: str
            conv_title: str
            history: List[Dict[str, str]]
            snapshot_updated_at: Optional[datetime] = None
            is_new_conversation = False

            # ------------------------------------------------------------------
            # PHASE 1: Short Initial Read Transaction (closed before inference)
            # ------------------------------------------------------------------
            try:
                if req.conversation_id:
                    conversation = ChatService._get_owned_conversation_by_id(
                        db=db,
                        user_id=user_id,
                        conversation_id=req.conversation_id,
                    )
                    conv_id = conversation.id
                    conv_title = conversation.title
                    snapshot_updated_at = conversation.updated_at
                    history = ChatService._get_recent_history(
                        db=db,
                        user_id=user_id,
                        conversation_id=conv_id,
                    )
                else:
                    is_new_conversation = True
                    conv_id = str(uuid.uuid4())
                    conv_title = clean_prompt[:40] if clean_prompt else "New Chat"
                    history = []
            finally:
                # Guarantee DB connection and transaction are released prior to AI await
                ChatService._release_session(db, expunge_loaded=True)

            # ------------------------------------------------------------------
            # PHASE 2: AI Provider Execution (zero DB connections/tx held)
            # ------------------------------------------------------------------
            try:
                ai_result = await ChatService._invoke_provider(clean_prompt, history)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("AI provider invocation failed (%s)", type(exc).__name__)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="AI provider failed to generate a response.",
                ) from exc

            if not ai_result.is_success:
                unavailable_resp = ChatResponse(
                    conversation_id=conv_id if not is_new_conversation else "",
                    reply=ai_result.reply,
                    latency_ms=ai_result.latency_ms,
                    model=ai_result.model,
                )
                if inflight is not None:
                    inflight.response = unavailable_resp
                return unavailable_resp

            # ------------------------------------------------------------------
            # PHASE 3: Short Final Atomic Persistence + Optimistic CAS
            # ------------------------------------------------------------------
            user_ts, assistant_ts = ChatService._next_turn_timestamps(
                snapshot_updated_at, is_new_conversation
            )
            user_msg = Message(
                conversation_id=conv_id,
                user_id=user_id,
                role="user",
                content=clean_prompt,
                created_at=user_ts,
            )
            assistant_msg = Message(
                conversation_id=conv_id,
                user_id=user_id,
                role="assistant",
                content=ai_result.reply,
                latency_ms=ai_result.latency_ms,
                created_at=assistant_ts,
            )

            try:
                if is_new_conversation:
                    new_conversation = Conversation(
                        id=conv_id,
                        user_id=user_id,
                        title=conv_title,
                        created_at=user_ts,
                        updated_at=assistant_ts,
                    )
                    db.add(new_conversation)
                else:
                    cas_stmt = (
                        update(Conversation)
                        .where(
                            Conversation.id == conv_id,
                            Conversation.user_id == user_id,
                            Conversation.updated_at == snapshot_updated_at,
                        )
                        .values(updated_at=assistant_ts)
                    )
                    cas_res = db.execute(cas_stmt)
                    if cas_res.rowcount != 1:
                        still_owned = db.execute(
                            select(Conversation.id).where(
                                Conversation.id == conv_id,
                                Conversation.user_id == user_id,
                            )
                        ).scalar_one_or_none()
                        db.rollback()
                        if still_owned is None:
                            raise HTTPException(
                                status_code=status.HTTP_404_NOT_FOUND,
                                detail="Conversation not found or access denied.",
                            )
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail="Conversation was modified concurrently. Please retry.",
                        )

                db.add(user_msg)
                db.add(assistant_msg)
                db.commit()
            except HTTPException:
                raise
            except asyncio.CancelledError:
                if isinstance(db, Session) and db.in_transaction():
                    db.rollback()
                raise
            except SQLAlchemyError as exc:
                db.rollback()
                logger.error("Chat turn persistence failed (%s)", type(exc).__name__)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Database error while saving chat turn.",
                ) from exc
            finally:
                ChatService._release_session(db)

            resp = ChatResponse(
                conversation_id=conv_id,
                reply=ai_result.reply,
                latency_ms=ai_result.latency_ms,
                model=ai_result.model,
            )

            if cache_key:
                ChatService._store_idempotency_response(cache_key, resp, _monotonic_now())
            if inflight is not None:
                inflight.response = resp

            return resp
        except BaseException as exc:
            if inflight is not None:
                inflight.error = exc
            raise
        finally:
            if is_initiator and cache_key and inflight is not None:
                if _inflight_entries.get(cache_key) is inflight:
                    _inflight_entries.pop(cache_key, None)
                inflight.event.set()

    @staticmethod
    async def stream_chat(
        db: Session, user: User, req: ChatRequest
    ) -> AsyncIterator[str]:
        """Stream NDJSON chat events cleanly across 3 short-session phases with CAS & idempotency."""
        user_id = str(user.id)
        cache_key: Optional[str] = None
        inflight: Optional[_InFlightRequest] = None
        is_initiator = False

        if req.request_id:
            cache_key = f"{user_id}:{req.request_id}"
            now_mono = _monotonic_now()
            cached_resp = ChatService._get_cached_idempotency_response(cache_key, now_mono)
            if cached_resp is not None:
                ChatService._release_session(db, expunge_loaded=True)
                yield json.dumps({
                    "type": "done",
                    "conversation_id": cached_resp.conversation_id,
                    "reply": cached_resp.reply,
                    "latency_ms": cached_resp.latency_ms,
                    "ttft_ms": 0.0,
                    "model": cached_resp.model,
                    "cached": True,
                }) + "\n"
                return

            existing_inflight = _inflight_entries.get(cache_key)
            if existing_inflight is not None:
                ChatService._release_session(db, expunge_loaded=True)
                wait_timeout = settings.OLLAMA_TIMEOUT + 15.0
                try:
                    await asyncio.wait_for(existing_inflight.event.wait(), timeout=wait_timeout)
                except asyncio.TimeoutError:
                    yield json.dumps({"type": "error", "status_code": 504, "detail": "Duplicate chat request is still processing."}) + "\n"
                    return
                if existing_inflight.response is not None:
                    r = existing_inflight.response
                    yield json.dumps({
                        "type": "done",
                        "conversation_id": r.conversation_id,
                        "reply": r.reply,
                        "latency_ms": r.latency_ms,
                        "ttft_ms": 0.0,
                        "model": r.model,
                        "cached": True,
                    }) + "\n"
                    return
                detail = "Concurrent chat request failed or was cancelled."
                code = 503
                if isinstance(existing_inflight.error, HTTPException):
                    detail = str(existing_inflight.error.detail)
                    code = int(existing_inflight.error.status_code)
                yield json.dumps({"type": "error", "status_code": code, "detail": detail}) + "\n"
                return

            inflight = _InFlightRequest()
            _inflight_entries[cache_key] = inflight
            is_initiator = True

        try:
            clean_prompt = req.message.strip()
            conv_id: str
            conv_title: str
            history: List[Dict[str, str]]
            snapshot_updated_at: Optional[datetime] = None
            is_new_conversation = False

            # Phase 1: short read transaction, released before opening Ollama stream
            try:
                if req.conversation_id:
                    conversation = ChatService._get_owned_conversation_by_id(
                        db=db,
                        user_id=user_id,
                        conversation_id=req.conversation_id,
                    )
                    conv_id = conversation.id
                    conv_title = conversation.title
                    snapshot_updated_at = conversation.updated_at
                    history = ChatService._get_recent_history(
                        db=db,
                        user_id=user_id,
                        conversation_id=conv_id,
                    )
                else:
                    is_new_conversation = True
                    conv_id = str(uuid.uuid4())
                    conv_title = clean_prompt[:40] if clean_prompt else "New Chat"
                    history = []
            finally:
                ChatService._release_session(db, expunge_loaded=True)

            # Phase 2: stream tokens incrementally (zero DB connections held)
            ai_result: Optional[AIResult] = None
            ttft_ms: Optional[float] = None
            stream_fn = getattr(ai_provider, "stream_chat_result", None)
            if callable(stream_fn):
                async for item in stream_fn(clean_prompt, history=history):
                    kind = item.get("type")
                    if kind == "token":
                        delta = item.get("delta")
                        if delta:
                            yield json.dumps({"type": "token", "delta": delta}) + "\n"
                    elif kind == "result":
                        ai_result = item.get("result")
                        ttft_ms = item.get("ttft_ms")
            else:
                ai_result = await ChatService._invoke_provider(clean_prompt, history)
                if ai_result.is_success and ai_result.reply:
                    yield json.dumps({"type": "token", "delta": ai_result.reply}) + "\n"

            if ai_result is None or not ai_result.is_success:
                err_reply = ai_result.reply if ai_result else "Local AI is offline. Please start Ollama."
                err_latency = ai_result.latency_ms if ai_result else 0.0
                err_model = ai_result.model if ai_result else f"ollama/{settings.OLLAMA_MODEL}"
                unavail_resp = ChatResponse(
                    conversation_id=conv_id if not is_new_conversation else "",
                    reply=err_reply,
                    latency_ms=err_latency,
                    model=err_model,
                )
                if inflight is not None:
                    inflight.response = unavail_resp
                yield json.dumps({
                    "type": "done",
                    "conversation_id": unavail_resp.conversation_id,
                    "reply": unavail_resp.reply,
                    "latency_ms": unavail_resp.latency_ms,
                    "ttft_ms": ttft_ms,
                    "model": unavail_resp.model,
                    "unavailable": True,
                }) + "\n"
                return

            # Phase 3: atomic persistence + optimistic CAS
            user_ts, assistant_ts = ChatService._next_turn_timestamps(
                snapshot_updated_at, is_new_conversation
            )
            user_msg = Message(
                conversation_id=conv_id,
                user_id=user_id,
                role="user",
                content=clean_prompt,
                created_at=user_ts,
            )
            assistant_msg = Message(
                conversation_id=conv_id,
                user_id=user_id,
                role="assistant",
                content=ai_result.reply,
                latency_ms=ai_result.latency_ms,
                created_at=assistant_ts,
            )
            try:
                if is_new_conversation:
                    db.add(Conversation(
                        id=conv_id,
                        user_id=user_id,
                        title=conv_title,
                        created_at=user_ts,
                        updated_at=assistant_ts,
                    ))
                else:
                    cas_res = db.execute(
                        update(Conversation)
                        .where(
                            Conversation.id == conv_id,
                            Conversation.user_id == user_id,
                            Conversation.updated_at == snapshot_updated_at,
                        )
                        .values(updated_at=assistant_ts)
                    )
                    if cas_res.rowcount != 1:
                        still_owned = db.execute(
                            select(Conversation.id).where(
                                Conversation.id == conv_id,
                                Conversation.user_id == user_id,
                            )
                        ).scalar_one_or_none()
                        db.rollback()
                        if still_owned is None:
                            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found or access denied.")
                        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Conversation was modified concurrently. Please retry.")

                db.add(user_msg)
                db.add(assistant_msg)
                db.commit()
            except HTTPException as exc:
                if inflight is not None:
                    inflight.error = exc
                yield json.dumps({"type": "error", "status_code": exc.status_code, "detail": exc.detail}) + "\n"
                return
            except SQLAlchemyError as exc:
                db.rollback()
                logger.error("Streaming chat turn persistence failed (%s)", type(exc).__name__)
                http_err = HTTPException(status_code=500, detail="Database error while saving chat turn.")
                if inflight is not None:
                    inflight.error = http_err
                yield json.dumps({"type": "error", "status_code": 500, "detail": http_err.detail}) + "\n"
                return
            finally:
                ChatService._release_session(db)

            resp = ChatResponse(
                conversation_id=conv_id,
                reply=ai_result.reply,
                latency_ms=ai_result.latency_ms,
                model=ai_result.model,
            )
            if cache_key:
                ChatService._store_idempotency_response(cache_key, resp, _monotonic_now())
            if inflight is not None:
                inflight.response = resp

            yield json.dumps({
                "type": "done",
                "conversation_id": resp.conversation_id,
                "reply": resp.reply,
                "latency_ms": resp.latency_ms,
                "ttft_ms": ttft_ms,
                "model": resp.model,
            }) + "\n"
        except HTTPException as exc:
            if inflight is not None:
                inflight.error = exc
            yield json.dumps({"type": "error", "status_code": exc.status_code, "detail": exc.detail}) + "\n"
        except asyncio.CancelledError:
            if isinstance(db, Session) and db.in_transaction():
                db.rollback()
            raise
        except BaseException as exc:
            if inflight is not None:
                inflight.error = exc
            yield json.dumps({"type": "error", "status_code": 503, "detail": "AI streaming interrupted."}) + "\n"
        finally:
            ChatService._release_session(db)
            if is_initiator and cache_key and inflight is not None:
                if _inflight_entries.get(cache_key) is inflight:
                    _inflight_entries.pop(cache_key, None)
                inflight.event.set()

    @staticmethod
    def get_user_conversations(
        db: Session, user: User, limit: int = 50, offset: int = 0
    ) -> List[ConversationResponse]:
        """Fetch paginated conversations belonging to the authenticated user."""
        conversations = db.execute(
            select(Conversation)
            .where(Conversation.user_id == user.id)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .offset(offset)
            .limit(limit)
        ).scalars().all()

        return [ChatService._to_conversation_response(c) for c in conversations]

    @staticmethod
    def get_conversation(
        db: Session, user: User, conversation_id: str
    ) -> ConversationResponse:
        """Fetch metadata for a single conversation strictly owned by the authenticated user."""
        conversation = ChatService._get_owned_conversation(
            db=db, user=user, conversation_id=conversation_id
        )
        return ChatService._to_conversation_response(conversation)

    @staticmethod
    def update_conversation(
        db: Session,
        user: User,
        conversation_id: str,
        req: ConversationUpdateRequest,
    ) -> ConversationResponse:
        """Update editable metadata on an owned conversation."""
        conversation = ChatService._get_owned_conversation(
            db=db, user=user, conversation_id=conversation_id
        )
        conversation.title = req.title
        conversation.updated_at = ChatService._next_turn_timestamps(
            conversation.updated_at, False
        )[0]
        try:
            db.commit()
            db.refresh(conversation)
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Conversation update failed (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Database error while updating conversation.",
            ) from exc

        return ChatService._to_conversation_response(conversation)

    @staticmethod
    def delete_conversation(
        db: Session, user: User, conversation_id: str
    ) -> ConversationDeleteResponse:
        """Delete an owned conversation, cascading its child messages cleanly."""
        conversation = ChatService._get_owned_conversation(
            db=db, user=user, conversation_id=conversation_id
        )
        try:
            db.delete(conversation)
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            logger.error("Conversation deletion failed (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Database error while deleting conversation.",
            ) from exc

        return ConversationDeleteResponse(
            id=conversation_id,
            deleted=True,
            message="Conversation deleted successfully.",
        )

    @staticmethod
    def get_conversation_messages(db: Session, user: User, conversation_id: str) -> ConversationDetailResponse:
        """Fetch all messages for a specific conversation, strictly verifying user ownership."""
        conversation = ChatService._get_owned_conversation(
            db=db, user=user, conversation_id=conversation_id
        )

        messages = db.execute(
            select(Message)
            .where(
                Message.conversation_id == conversation.id,
                Message.user_id == user.id,
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
        ).scalars().all()

        return ConversationDetailResponse(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            messages=[
                MessageResponse(
                    id=m.id,
                    role=m.role,
                    content=m.content,
                    latency_ms=m.latency_ms,
                    created_at=m.created_at,
                )
                for m in messages
            ],
        )

