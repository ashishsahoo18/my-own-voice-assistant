"""Focused unit and PostgreSQL integration tests for Conversation CRUD and pagination."""

from __future__ import annotations

import uuid
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.app.models.conversation import Conversation, Message


def _register_and_headers(client, email: str, full_name: str = "Test User") -> dict[str, str]:
    resp = client.post(
        "/api/auth/register",
        json={"email": email, "password": "SecurePassword123!", "full_name": full_name},
    )
    assert resp.status_code == 201
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_create_conversation_default_and_custom_title(client):
    """Authenticated users can create conversations with default or custom titles."""
    headers = _register_and_headers(client, "conv_create@example.com")

    # Default title with empty JSON object
    r1 = client.post("/api/conversations", headers=headers, json={})
    assert r1.status_code == 201
    d1 = r1.json()
    assert len(d1["id"]) == 36
    assert d1["title"] == "New Chat"
    assert "created_at" in d1 and "updated_at" in d1

    # Custom title with whitespace trimmed
    r2 = client.post("/api/conversations", headers=headers, json={"title": "  Sprint Planning  "})
    assert r2.status_code == 201
    d2 = r2.json()
    assert d2["id"] != d1["id"]
    assert d2["title"] == "Sprint Planning"

    # Blank title rejected
    r_blank = client.post("/api/conversations", headers=headers, json={"title": "   "})
    assert r_blank.status_code == 422


def test_list_conversations_desktop_contract_and_pagination(client):
    """GET /api/conversations returns list[dict] and honors deterministic limit/offset pagination."""
    headers = _register_and_headers(client, "conv_list@example.com")

    created_ids = []
    for idx in range(5):
        resp = client.post("/api/conversations", headers=headers, json={"title": f"Topic {idx}"})
        assert resp.status_code == 201
        created_ids.append(resp.json()["id"])

    # Default list remains raw JSON list[dict] compatible with desktop/api_client/client.py
    all_resp = client.get("/api/conversations", headers=headers)
    assert all_resp.status_code == 200
    all_items = all_resp.json()
    assert isinstance(all_items, list)
    assert len(all_items) == 5
    for item in all_items:
        assert {"id", "title", "created_at", "updated_at"}.issubset(item.keys())

    # Paginated slices cover exact non-overlapping union
    page1 = client.get("/api/conversations?limit=2&offset=0", headers=headers)
    page2 = client.get("/api/conversations?limit=2&offset=2", headers=headers)
    page3 = client.get("/api/conversations?limit=2&offset=4", headers=headers)
    page_empty = client.get("/api/conversations?limit=2&offset=5", headers=headers)

    assert page1.status_code == 200 and len(page1.json()) == 2
    assert page2.status_code == 200 and len(page2.json()) == 2
    assert page3.status_code == 200 and len(page3.json()) == 1
    assert page_empty.status_code == 200 and page_empty.json() == []

    paged_ids = [c["id"] for p in (page1, page2, page3) for c in p.json()]
    assert paged_ids == [c["id"] for c in all_items]
    assert set(paged_ids) == set(created_ids)


def test_pagination_validation_bounds(client):
    """Negative offsets and invalid/excessive limits are rejected with 422."""
    headers = _register_and_headers(client, "conv_bounds@example.com")

    assert client.get("/api/conversations?offset=-1", headers=headers).status_code == 422
    assert client.get("/api/conversations?limit=0", headers=headers).status_code == 422
    assert client.get("/api/conversations?limit=-5", headers=headers).status_code == 422
    assert client.get("/api/conversations?limit=101", headers=headers).status_code == 422
    assert client.get("/api/conversations?limit=abc", headers=headers).status_code == 422


def test_get_update_delete_conversation_lifecycle(client, db_session):
    """Authenticated owner can retrieve, update title, and cascade-delete a conversation."""
    headers = _register_and_headers(client, "conv_crud@example.com")

    # Create a separate conversation that must remain untouched on delete
    other_conv = client.post("/api/conversations", headers=headers, json={"title": "Keep Me"}).json()

    # Create target via /api/chat so child messages exist to test cascade deletion
    chat_resp = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Initial message for cascade check"},
    )
    assert chat_resp.status_code == 200
    conv_id = chat_resp.json()["conversation_id"]

    # Retrieve single conversation
    get_resp = client.get(f"/api/conversations/{conv_id}", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == conv_id

    # Update title (whitespace trimmed)
    patch_resp = client.patch(
        f"/api/conversations/{conv_id}",
        headers=headers,
        json={"title": "  Renamed Thread  "},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["title"] == "Renamed Thread"

    # Reject blank update title
    bad_patch = client.patch(
        f"/api/conversations/{conv_id}",
        headers=headers,
        json={"title": "   "},
    )
    assert bad_patch.status_code == 422

    # Verify child messages exist prior to deletion
    msgs_before = db_session.execute(
        select(Message).where(Message.conversation_id == conv_id)
    ).scalars().all()
    assert len(msgs_before) == 2

    # Delete conversation -> cascades child messages
    del_resp = client.delete(f"/api/conversations/{conv_id}", headers=headers)
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True
    assert del_resp.json()["id"] == conv_id

    assert client.get(f"/api/conversations/{conv_id}", headers=headers).status_code == 404
    msgs_after = db_session.execute(
        select(Message).where(Message.conversation_id == conv_id)
    ).scalars().all()
    assert len(msgs_after) == 0

    # Sibling conversation untouched
    assert client.get(f"/api/conversations/{other_conv['id']}", headers=headers).status_code == 200


def test_missing_conversation_returns_404(client):
    """Nonexistent conversation IDs return uniform 404 across GET, PATCH, and DELETE."""
    headers = _register_and_headers(client, "conv_missing@example.com")
    missing_id = str(uuid.uuid4())

    assert client.get(f"/api/conversations/{missing_id}", headers=headers).status_code == 404
    assert (
        client.patch(f"/api/conversations/{missing_id}", headers=headers, json={"title": "New"}).status_code
        == 404
    )
    assert client.delete(f"/api/conversations/{missing_id}", headers=headers).status_code == 404


def test_cross_user_isolation_on_crud_endpoints(client):
    """User B cannot retrieve, update, or delete User A's conversations (uniform 404)."""
    headers_a = _register_and_headers(client, "owner_a@example.com", "Owner A")
    headers_b = _register_and_headers(client, "attacker_b@example.com", "Attacker B")

    conv_a = client.post("/api/conversations", headers=headers_a, json={"title": "Private A"}).json()
    conv_a_id = conv_a["id"]

    # User B GET / PATCH / DELETE all return 404
    r_get = client.get(f"/api/conversations/{conv_a_id}", headers=headers_b)
    assert r_get.status_code == 404
    assert "not found" in r_get.json()["detail"].lower()

    r_patch = client.patch(
        f"/api/conversations/{conv_a_id}",
        headers=headers_b,
        json={"title": "Hijacked"},
    )
    assert r_patch.status_code == 404

    r_del = client.delete(f"/api/conversations/{conv_a_id}", headers=headers_b)
    assert r_del.status_code == 404

    # Verify User A's conversation title and existence remain intact
    verify_a = client.get(f"/api/conversations/{conv_a_id}", headers=headers_a)
    assert verify_a.status_code == 200
    assert verify_a.json()["title"] == "Private A"


def test_unauthenticated_requests_rejected(client):
    """All conversation CRUD endpoints reject missing Bearer tokens with 401."""
    cid = str(uuid.uuid4())
    assert client.post("/api/conversations", json={"title": "NoAuth"}).status_code == 401
    assert client.get("/api/conversations").status_code == 401
    assert client.get(f"/api/conversations/{cid}").status_code == 401
    assert client.patch(f"/api/conversations/{cid}", json={"title": "NoAuth"}).status_code == 401
    assert client.delete(f"/api/conversations/{cid}").status_code == 401


def test_client_supplied_user_id_cannot_override_identity(client):
    """Client-supplied user_id or id in request body never overrides JWT identity."""
    headers_a = _register_and_headers(client, "real_user@example.com", "Real User")
    headers_b = _register_and_headers(client, "other_user@example.com", "Other User")

    other_profile = client.get("/api/user/profile", headers=headers_b).json()
    spoof_user_id = other_profile["id"]
    spoof_conv_id = str(uuid.uuid4())

    # Attempt to spoof user_id and id during create
    create_resp = client.post(
        "/api/conversations",
        headers=headers_a,
        json={
            "id": spoof_conv_id,
            "user_id": spoof_user_id,
            "title": "Owned By Real User",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["id"] != spoof_conv_id

    # Real owner sees it; spoofed target user sees 0 conversations and gets 404
    assert len(client.get("/api/conversations", headers=headers_a).json()) == 1
    assert len(client.get("/api/conversations", headers=headers_b).json()) == 0
    assert client.get(f"/api/conversations/{created['id']}", headers=headers_b).status_code == 404

    # Attempt to spoof user_id/id during update -> ownership stays with Real User
    upd_resp = client.patch(
        f"/api/conversations/{created['id']}",
        headers=headers_a,
        json={"title": "Updated Safely", "user_id": spoof_user_id, "id": spoof_conv_id},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["id"] == created["id"]
    assert client.get(f"/api/conversations/{created['id']}", headers=headers_b).status_code == 404


def test_failed_commit_rolls_back_cleanly(client, db_session):
    """Database commit failure rolls back cleanly without leaving partial records."""
    headers = _register_and_headers(client, "rollback_user@example.com")

    with patch.object(db_session, "commit", side_effect=SQLAlchemyError("simulated failure")):
        resp = client.post("/api/conversations", headers=headers, json={"title": "Should Rollback"})
        assert resp.status_code == 500
        assert "simulated failure" not in resp.json()["detail"]

    # Session remains clean and zero partial conversations exist
    remaining = db_session.execute(select(Conversation)).scalars().all()
    assert remaining == []
