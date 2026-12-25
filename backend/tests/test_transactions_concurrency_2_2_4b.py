"""Focused transaction lifecycle, connection release, and CAS concurrency tests for Stage 2.2.4B."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

import backend.app.services.chat_service as chat_service_mod
from backend.app.models.conversation import Conversation, Message
from backend.app.models.user import User
from backend.app.schemas.chat import ChatRequest
from backend.app.services.ai_provider import UNAVAILABLE_MESSAGE
from backend.app.services.chat_service import (
    ChatService,
    _idempotency_cache,
    _inflight_entries,
)


def _register_and_headers(client, email: str) -> dict[str, str]:
    resp = client.post(
        "/api/auth/register",
        json={"email": email, "password": "SecurePassword123!", "full_name": "Tx User"},
    )
    assert resp.status_code == 201
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _session_factory(db_session):
    return sessionmaker(autocommit=False, autoflush=False, bind=db_session.get_bind())


def _create_user_row(db_session, email: str) -> User:
    SessionFactory = _session_factory(db_session)
    s = SessionFactory()
    try:
        u = User(email=email, hashed_password="non_secret_test_hash", full_name="Tx Async User")
        s.add(u)
        s.commit()
        s.refresh(u)
        s.expunge(u)
        return u
    finally:
        s.close()


def test_connection_and_transaction_released_during_provider_inference(client, db_session):
    """No DB connection or transaction stays open while waiting on AI provider inference."""
    headers = _register_and_headers(client, "conn_release@example.com")
    conv_id = client.post("/api/conversations", headers=headers, json={"title": "Pool Release"}).json()["id"]

    # Seed Turn 1 cleanly
    seed_resp = client.post(
        "/api/chat",
        headers=headers,
        json={"conversation_id": conv_id, "message": "Turn 1"},
    )
    assert seed_resp.status_code == 200

    # Instrument SQLAlchemy pool checkout/checkin around /api/chat Turn 2
    pool_stats = {"checkouts": 0, "checkins": 0, "active": 0}

    def on_checkout(dbapi_conn, conn_record, conn_proxy):
        pool_stats["checkouts"] += 1
        pool_stats["active"] += 1

    def on_checkin(dbapi_conn, conn_record):
        pool_stats["checkins"] += 1
        pool_stats["active"] -= 1

    observations = {}
    pool_obj = db_session.get_bind().pool
    event.listen(pool_obj, "checkout", on_checkout)
    event.listen(pool_obj, "checkin", on_checkin)

    async def inspecting_provider(prompt: str, history=None):
        observations["active_during_ai"] = pool_stats["active"]
        observations["checkouts_before_ai"] = pool_stats["checkouts"]
        observations["checkins_before_ai"] = pool_stats["checkins"]
        observations["session_in_tx_during_ai"] = db_session.in_transaction()
        if hasattr(pool_obj, "checkedout"):
            observations["checkedout_during_ai"] = pool_obj.checkedout()
        return "Inspected reply", 11.0

    try:
        # Ensure clean starting state before Turn 2
        if db_session.in_transaction():
            db_session.rollback()
        db_session.close()
        pool_stats["checkouts"] = 0
        pool_stats["checkins"] = 0
        pool_stats["active"] = 0

        with patch.object(chat_service_mod.ai_provider, "generate_response", new=inspecting_provider):
            r2 = client.post(
                "/api/chat",
                headers=headers,
                json={"conversation_id": conv_id, "message": "Turn 2"},
            )
        assert r2.status_code == 200
    finally:
        event.remove(pool_obj, "checkout", on_checkout)
        event.remove(pool_obj, "checkin", on_checkin)

    # During AI await: Phase 1 read checked out & checked back in completely -> 0 active connections
    assert observations["checkouts_before_ai"] >= 1
    assert observations["checkins_before_ai"] == observations["checkouts_before_ai"]
    assert observations["active_during_ai"] == 0
    assert observations["session_in_tx_during_ai"] is False
    if "checkedout_during_ai" in observations:
        assert observations["checkedout_during_ai"] == 0

    # Phase 3 opened a separate short checkout after AI finished, then released everything
    assert pool_stats["checkouts"] >= observations["checkouts_before_ai"] + 1
    assert pool_stats["active"] == 0
    if hasattr(pool_obj, "checkedout"):
        assert pool_obj.checkedout() == 0


def test_concurrent_requests_same_conversation_cas_conflict_409(client, db_session):
    """Simultaneous distinct requests read same snapshot; winner commits, loser gets HTTP 409 with 0 duplicates."""
    SessionFactory = _session_factory(db_session)
    user = _create_user_row(db_session, "cas_conflict@example.com")

    s_init = SessionFactory()
    try:
        conv = Conversation(user_id=user.id, title="CAS Thread")
        s_init.add(conv)
        s_init.flush()
        cid = conv.id
        s_init.add(Message(conversation_id=cid, user_id=user.id, role="user", content="Initial Q"))
        s_init.add(
            Message(conversation_id=cid, user_id=user.id, role="assistant", content="Initial A", latency_ms=1.0)
        )
        s_init.commit()
    finally:
        s_init.close()

    async def scenario():
        ChatService.clear_idempotency_cache()
        both_in_phase2 = asyncio.Event()
        release_t1 = asyncio.Event()
        release_t2 = asyncio.Event()
        seen_histories = []
        entered_count = 0

        async def gated_provider(prompt: str, history=None):
            nonlocal entered_count
            entered_count += 1
            seen_histories.append(list(history or []))
            if entered_count == 2:
                both_in_phase2.set()
            if prompt == "First concurrent prompt":
                await release_t1.wait()
                return "Winner reply", 10.0
            await release_t2.wait()
            return "Loser reply", 10.0

        db1 = SessionFactory()
        db2 = SessionFactory()
        try:
            with patch.object(chat_service_mod.ai_provider, "generate_response", new=gated_provider):
                t1 = asyncio.create_task(
                    ChatService.process_chat(
                        db1, user, ChatRequest(conversation_id=cid, message="First concurrent prompt")
                    )
                )
                t2 = asyncio.create_task(
                    ChatService.process_chat(
                        db2, user, ChatRequest(conversation_id=cid, message="Second concurrent prompt")
                    )
                )
                await both_in_phase2.wait()
                assert len(seen_histories) == 2
                assert seen_histories[0] == seen_histories[1]

                # Let t1 persist first, then let t2 try Phase 3 with stale snapshot
                release_t1.set()
                res1 = await t1
                assert res1.reply == "Winner reply"

                release_t2.set()
                with pytest.raises(HTTPException) as conflict_exc:
                    await t2

                assert conflict_exc.value.status_code == 409
                detail_low = conflict_exc.value.detail.lower()
                assert "concurrent" in detail_low
                assert "select" not in detail_low and "update" not in detail_low
        finally:
            db1.close()
            db2.close()

    asyncio.run(scenario())

    # Verify DB has ONLY Initial pair + Winner pair (4 messages total, never partial or overwritten)
    s_check = SessionFactory()
    try:
        msgs = (
            s_check.execute(
                select(Message)
                .where(Message.conversation_id == cid)
                .order_by(Message.created_at.asc(), Message.id.asc())
            )
            .scalars()
            .all()
        )
        assert [(m.role, m.content) for m in msgs] == [
            ("user", "Initial Q"),
            ("assistant", "Initial A"),
            ("user", "First concurrent prompt"),
            ("assistant", "Winner reply"),
        ]
    finally:
        s_check.close()


def test_http_endpoint_stale_conversation_returns_409(client, db_session):
    """End-to-end POST /api/chat returns HTTP 409 if conversation updated_at changes mid-inference."""
    SessionFactory = _session_factory(db_session)
    headers = _register_and_headers(client, "http_cas@example.com")
    conv_id = client.post("/api/conversations", headers=headers, json={"title": "Before Race"}).json()["id"]

    async def mutating_provider(prompt: str, history=None):
        # Simulate another concurrent request updating the conversation while Ollama runs
        s_other = SessionFactory()
        try:
            conv_row = s_other.execute(select(Conversation).where(Conversation.id == conv_id)).scalar_one()
            conv_row.title = "Mutated Mid-Flight"
            s_other.commit()
        finally:
            s_other.close()
        return "Stale reply", 10.0

    with patch.object(chat_service_mod.ai_provider, "generate_response", new=mutating_provider):
        resp = client.post(
            "/api/chat",
            headers=headers,
            json={"conversation_id": conv_id, "message": "Should conflict", "request_id": "cas-409-key"},
        )
    assert resp.status_code == 409
    assert f"{conv_id}" not in _idempotency_cache
    assert _idempotency_cache == {}
    assert _inflight_entries == {}


def test_conversation_deleted_or_reassigned_mid_inference_returns_404(client, db_session):
    """Deleting or reassigning conversation during Phase 2 fails Phase 3 cleanly with 404 and zero messages."""
    SessionFactory = _session_factory(db_session)
    headers_a = _register_and_headers(client, "mid_del_a@example.com")
    headers_b = _register_and_headers(client, "mid_del_b@example.com")
    user_b_id = client.get("/api/user/profile", headers=headers_b).json()["id"]

    # 1. Deleted mid-flight
    cid_del = client.post("/api/conversations", headers=headers_a, json={"title": "Delete Me"}).json()["id"]

    async def deleting_provider(prompt: str, history=None):
        s_del = SessionFactory()
        try:
            c = s_del.execute(select(Conversation).where(Conversation.id == cid_del)).scalar_one()
            s_del.delete(c)
            s_del.commit()
        finally:
            s_del.close()
        return "Too late reply", 5.0

    with patch.object(chat_service_mod.ai_provider, "generate_response", new=deleting_provider):
        r_del = client.post("/api/chat", headers=headers_a, json={"conversation_id": cid_del, "message": "Hello?"})
    assert r_del.status_code == 404

    s_chk = SessionFactory()
    try:
        assert s_chk.execute(select(Message).where(Message.conversation_id == cid_del)).scalars().all() == []
    finally:
        s_chk.close()

    # 2. Ownership reassigned mid-flight
    cid_own = client.post("/api/conversations", headers=headers_a, json={"title": "Reassign Me"}).json()["id"]

    async def reassigning_provider(prompt: str, history=None):
        s_own = SessionFactory()
        try:
            s_own.execute(
                text("UPDATE conversations SET user_id = :uid WHERE id = :cid"),
                {"uid": user_b_id, "cid": cid_own},
            )
            s_own.commit()
        finally:
            s_own.close()
        return "Wrong owner reply", 5.0

    with patch.object(chat_service_mod.ai_provider, "generate_response", new=reassigning_provider):
        r_own = client.post("/api/chat", headers=headers_a, json={"conversation_id": cid_own, "message": "Hello?"})
    assert r_own.status_code == 404

    s_chk2 = SessionFactory()
    try:
        assert s_chk2.execute(select(Message).where(Message.conversation_id == cid_own)).scalars().all() == []
    finally:
        s_chk2.close()


def test_new_conversation_deferred_during_phase2_and_failure_cleanup(client, db_session):
    """New conversation is created ONLY in Phase 3 after successful inference; failure leaves zero rows."""
    SessionFactory = _session_factory(db_session)
    headers = _register_and_headers(client, "deferred_new@example.com")
    ChatService.clear_idempotency_cache()
    db_counts_during_phase2 = {}

    async def inspect_new_conv_provider(prompt: str, history=None):
        s_mid = SessionFactory()
        try:
            db_counts_during_phase2["convs"] = len(s_mid.execute(select(Conversation)).scalars().all())
            db_counts_during_phase2["msgs"] = len(s_mid.execute(select(Message)).scalars().all())
        finally:
            s_mid.close()
        return "Created after AI", 9.0

    with patch.object(chat_service_mod.ai_provider, "generate_response", new=inspect_new_conv_provider):
        ok = client.post("/api/chat", headers=headers, json={"message": "First turn deferred"})
    assert ok.status_code == 200
    assert db_counts_during_phase2 == {"convs": 0, "msgs": 0}
    conv_id = ok.json()["conversation_id"]

    s_post = SessionFactory()
    try:
        assert len(s_post.execute(select(Conversation)).scalars().all()) == 1
        assert len(s_post.execute(select(Message).where(Message.conversation_id == conv_id)).scalars().all()) == 2
    finally:
        s_post.close()

    # Provider unavailable on another new prompt leaves zero extra conversations/messages
    async def offline_provider(prompt: str, history=None):
        return UNAVAILABLE_MESSAGE, 3.0

    with patch.object(chat_service_mod.ai_provider, "generate_response", new=offline_provider):
        off = client.post("/api/chat", headers=headers, json={"message": "Offline prompt"})
    assert off.status_code == 200 and off.json()["conversation_id"] == ""

    s_post2 = SessionFactory()
    try:
        assert len(s_post2.execute(select(Conversation)).scalars().all()) == 1
        assert len(s_post2.execute(select(Message)).scalars().all()) == 2
    finally:
        s_post2.close()


def test_cancellation_during_phase2_and_phase3_and_persistence_failure(db_session):
    """Cancellation and commit failures roll back cleanly, keep idempotency uncached, and release pools."""
    SessionFactory = _session_factory(db_session)
    user = _create_user_row(db_session, "cancel_2_2_4b@example.com")

    async def scenario():
        # 1. Cancellation during Phase 2 provider inference
        ChatService.clear_idempotency_cache()
        p2_started = asyncio.Event()
        p2_wait = asyncio.Event()

        async def blocking_p2(prompt: str, history=None):
            p2_started.set()
            await p2_wait.wait()
            return "unreachable", 0.0

        db_p2 = SessionFactory()
        try:
            with patch.object(chat_service_mod.ai_provider, "generate_response", new=blocking_p2):
                req = ChatRequest(message="Cancel Phase 2", request_id="cancel-p2")
                task = asyncio.create_task(ChatService.process_chat(db_p2, user, req))
                await p2_started.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            assert _idempotency_cache == {}
            assert _inflight_entries == {}
            assert db_p2.in_transaction() is False
        finally:
            db_p2.close()

        # 2. Cancellation during Phase 3 persistence rolls back DB writes cleanly
        ChatService.clear_idempotency_cache()
        db_p3 = SessionFactory()
        try:
            with patch.object(db_p3, "commit", side_effect=asyncio.CancelledError()):
                req3 = ChatRequest(message="Cancel Phase 3", request_id="cancel-p3")
                with pytest.raises(asyncio.CancelledError):
                    await ChatService.process_chat(db_p3, user, req3)
            assert _idempotency_cache == {}
            assert _inflight_entries == {}
            assert db_p3.in_transaction() is False
        finally:
            db_p3.close()

        # 3. Persistence failure (SQLAlchemyError) does not populate idempotency cache and rolls back
        ChatService.clear_idempotency_cache()
        db_err = SessionFactory()
        try:
            with patch.object(db_err, "commit", side_effect=SQLAlchemyError("commit boom")):
                req_err = ChatRequest(message="Fail commit", request_id="err-p3")
                with pytest.raises(HTTPException) as exc_i:
                    await ChatService.process_chat(db_err, user, req_err)
                assert exc_i.value.status_code == 500
            assert _idempotency_cache == {}
            assert _inflight_entries == {}
            assert db_err.in_transaction() is False
        finally:
            db_err.close()

        # 4. Concurrent duplicate request_id coalesces cleanly WITHOUT false 409 Conflict
        ChatService.clear_idempotency_cache()
        s_seed = SessionFactory()
        try:
            c_dup = Conversation(user_id=user.id, title="Idemp CAS Coalesce")
            s_seed.add(c_dup)
            s_seed.commit()
            cid_dup = c_dup.id
        finally:
            s_seed.close()

        d_started = asyncio.Event()
        d_release = asyncio.Event()
        dup_calls = 0

        async def gated_dup(prompt: str, history=None):
            nonlocal dup_calls
            dup_calls += 1
            d_started.set()
            await d_release.wait()
            return "Coalesced CAS reply", 8.0

        db_d1 = SessionFactory()
        db_d2 = SessionFactory()
        try:
            with patch.object(chat_service_mod.ai_provider, "generate_response", new=gated_dup):
                req_same = ChatRequest(
                    conversation_id=cid_dup, message="Same key", request_id="same-key-4b"
                )
                td1 = asyncio.create_task(ChatService.process_chat(db_d1, user, req_same))
                await d_started.wait()
                td2 = asyncio.create_task(ChatService.process_chat(db_d2, user, req_same))
                await asyncio.sleep(0)
                d_release.set()
                rd1, rd2 = await asyncio.gather(td1, td2)
            assert dup_calls == 1
            assert rd1 == rd2
        finally:
            db_d1.close()
            db_d2.close()

    asyncio.run(scenario())

    # Confirm zero orphan conversations/messages remain from failed/cancelled turns
    s_verify = SessionFactory()
    try:
        all_convs = s_verify.execute(select(Conversation)).scalars().all()
        assert len(all_convs) == 1 and all_convs[0].title == "Idemp CAS Coalesce"
        msgs = s_verify.execute(select(Message)).scalars().all()
        assert [(m.role, m.content) for m in msgs] == [
            ("user", "Same key"),
            ("assistant", "Coalesced CAS reply"),
        ]
    finally:
        s_verify.close()


def test_duplicate_waiter_and_health_check_release_db_before_await(client, db_session):
    """Duplicate idempotency waiters and /api/health both release DB pool connections before awaiting."""
    SessionFactory = _session_factory(db_session)
    user = _create_user_row(db_session, "waiter_pool@example.com")
    pool_obj = db_session.get_bind().pool

    # 1. Verify /api/health releases DB connection before awaiting ai_provider.check_health()
    import backend.app.routers.health as health_mod

    health_obs = {}

    async def inspecting_health():
        if hasattr(pool_obj, "checkedout"):
            health_obs["checkedout"] = pool_obj.checkedout()
        health_obs["db_tx"] = db_session.in_transaction()
        return True, "llama3.2", ""

    if db_session.in_transaction():
        db_session.rollback()
    db_session.close()
    with patch.object(health_mod.ai_provider, "check_health", new=inspecting_health):
        h_resp = client.get("/api/health")
    assert h_resp.status_code == 200
    assert health_obs["db_tx"] is False
    if "checkedout" in health_obs:
        assert health_obs["checkedout"] == 0

    # 2. Verify concurrent duplicate request_id waiter releases its DB session/connection before waiting
    async def run_waiter_pool_check():
        ChatService.clear_idempotency_cache()
        entered = asyncio.Event()
        release = asyncio.Event()
        waiter_obs = {}

        async def slow_ai(prompt: str, history=None):
            entered.set()
            await release.wait()
            return "Pool-safe coalesced reply", 5.0

        db_init = SessionFactory()
        db_wait = SessionFactory()
        try:
            # Simulate FastAPI dependency pre-query (like get_current_user) opening a DB transaction on db_wait
            db_wait.execute(select(User).where(User.id == user.id)).scalar_one()
            assert db_wait.in_transaction() is True

            with patch.object(chat_service_mod.ai_provider, "generate_response", new=slow_ai):
                req = ChatRequest(message="Coalesce pool", request_id="waiter-pool-key")
                t_init = asyncio.create_task(ChatService.process_chat(db_init, user, req))
                await entered.wait()

                t_wait = asyncio.create_task(ChatService.process_chat(db_wait, user, req))
                await asyncio.sleep(0)

                waiter_obs["wait_in_tx"] = db_wait.in_transaction()
                if hasattr(pool_obj, "checkedout"):
                    waiter_obs["checkedout_during_wait"] = pool_obj.checkedout()

                release.set()
                r1, r2 = await asyncio.gather(t_init, t_wait)
                assert r1 == r2
        finally:
            db_init.close()
            db_wait.close()

        assert waiter_obs["wait_in_tx"] is False
        if "checkedout_during_wait" in waiter_obs:
            assert waiter_obs["checkedout_during_wait"] == 0

    asyncio.run(run_waiter_pool_check())
