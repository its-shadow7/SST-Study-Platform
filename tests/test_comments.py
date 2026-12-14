import uuid
import pytest
from fastapi.testclient import TestClient
from api.core.config import settings
from api.index import app
from api.core.database import in_memory_store, get_mongo_db

@pytest.fixture(autouse=True)
def setup_test_env(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    # Clear in-memory stores for clean testing
    in_memory_store.comments.clear()
    in_memory_store.users.clear()
    in_memory_store.sub_to_id.clear()
    in_memory_store.username_to_id.clear()
    for stale_id in [nid for nid in in_memory_store.notes if nid.startswith("test-note-")]:
        in_memory_store.delete_note(stale_id)
    # Clean up test comments & notes in MongoDB if connected
    db = get_mongo_db()
    if db is not None:
        db.comments.delete_many({"note_id": {"$regex": "^test-note-"}})
        db.notes.delete_many({"note_id": {"$regex": "^test-note-"}})


def _new_test_note(term_number: int = 1, approval_status: str = "approved") -> str:
    note_id = f"test-note-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": 1,
        "note_id": note_id,
        "term": f"Term {term_number}",
        "term_number": term_number,
        "subject_code": "TST",
        "topic_title": f"Test Note {note_id}",
        "summary": "Fixture note for comment tests",
        "sections": [],
        "approval_status": approval_status,
        "last_updated": "2026-10-27T00:00:00Z",
    }
    in_memory_store.save_note(payload)
    db = get_mongo_db()
    if db is not None:
        db.notes.update_one({"note_id": note_id}, {"$set": payload}, upsert=True)
    return note_id

def _login(client: TestClient, email: str = "alice.25bcs10001@sst.scaler.com"):
    resp = client.post("/api/auth/google", json={"id_token": f"mock:{email}"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    csrf = data["csrf_token"]
    user_id = data["user"]["user_id"]
    return csrf, user_id

def test_comments_endpoints_require_jwt():
    client = TestClient(app)
    # GET
    res_get = client.get("/api/notes/test-note-1/comments")
    assert res_get.status_code == 401

    # POST
    res_post = client.post("/api/notes/test-note-1/comments", json={"content": "Hello"})
    assert res_post.status_code == 401

    # DELETE
    res_del = client.delete("/api/comments/non-existent-id")
    assert res_del.status_code == 401

def test_comments_create_get_and_lookup():
    client = TestClient(app)
    csrf, user_id = _login(client, f"alice_{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    # Set avatar and bio in settings
    up_res = client.patch(
        "/api/users/me",
        json={"avatar_url": "https://example.com/alice.png"},
        headers={"x-csrf-token": csrf}
    )
    assert up_res.status_code == 200

    # Post a comment
    post_res = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Great lecture on distributed systems!"},
        headers={"x-csrf-token": csrf}
    )
    assert post_res.status_code == 201
    comment = post_res.json()
    assert comment["note_id"] == note_id
    assert comment["content"] == "Great lecture on distributed systems!"
    assert comment["user_id"] == user_id
    assert comment["avatar_url"] == "https://example.com/alice.png"
    assert comment["username"] is not None

    # Get comments for note
    get_res = client.get(f"/api/notes/{note_id}/comments")
    assert get_res.status_code == 200
    data = get_res.json()
    assert data["total"] == 1
    assert data["comments"][0]["id"] == comment["id"]
    assert data["comments"][0]["username"] == comment["username"]
    assert data["comments"][0]["avatar_url"] == "https://example.com/alice.png"

def test_comments_xss_sanitization():
    client = TestClient(app)
    csrf, _ = _login(client, f"sec_{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    # Code syntax with angle brackets, generics, comparisons, Markdown, math, and raw HTML payload
    raw_content = (
        "Use `std::map<string, vector<int>>` when a < b && b > c.\n"
        "<script>alert('xss')</script><img src=x onerror=alert(1)> $O(n)$"
    )
    post_res = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": f"{raw_content}\x00"},
        headers={"x-csrf-token": csrf},
    )
    assert post_res.status_code == 201
    data = post_res.json()
    assert data["content"] == raw_content
    assert "\x00" not in data["content"]
    assert "std::map<string, vector<int>>" in data["content"]
    assert "a < b && b > c" in data["content"]

    # Spam/moderation pipeline remains active after backend regex removal
    spam_res = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Free crypto airdrop now at https://claim-bonus.example/gift"},
        headers={"x-csrf-token": csrf},
    )
    assert spam_res.status_code == 201
    assert spam_res.json()["status"] == "quarantined"

def test_comments_rate_limit_10_per_minute():
    client = TestClient(app)
    csrf, _ = _login(client, f"spammer.{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    # 10 allowed
    for i in range(10):
        res = client.post(
            f"/api/notes/{note_id}/comments",
            json={"content": f"Comment #{i+1}"},
            headers={"x-csrf-token": csrf}
        )
        assert res.status_code == 201, res.text

    # 11th request must be rate limited with 429
    res_blocked = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Comment #11 - should fail"},
        headers={"x-csrf-token": csrf}
    )
    assert res_blocked.status_code == 429
    err = res_blocked.json()
    assert "Maximum 10 comments" in err["message"] or "Too Many Requests" in err["message"]

def test_delete_comment_author_enforcement():
    alice_client = TestClient(app)
    alice_csrf, _ = _login(alice_client, f"alice.{uuid.uuid4().hex[:6]}@sst.scaler.com")

    bob_client = TestClient(app)
    bob_csrf, _ = _login(bob_client, f"bob.{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    # Alice creates a comment
    post_res = alice_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Alice's comment"},
        headers={"x-csrf-token": alice_csrf}
    )
    assert post_res.status_code == 201
    comment_id = post_res.json()["id"]

    # Bob tries to delete Alice's comment -> 403 Forbidden
    bob_del_res = bob_client.delete(
        f"/api/comments/{comment_id}",
        headers={"x-csrf-token": bob_csrf}
    )
    assert bob_del_res.status_code == 403

    # Alice deletes her own comment -> 200 OK
    alice_del_res = alice_client.delete(
        f"/api/comments/{comment_id}",
        headers={"x-csrf-token": alice_csrf}
    )
    assert alice_del_res.status_code == 200
    assert alice_del_res.json()["status"] == "deleted"

    # Subsequent delete should be 404
    alice_del_again = alice_client.delete(
        f"/api/comments/{comment_id}",
        headers={"x-csrf-token": alice_csrf}
    )
    assert alice_del_again.status_code == 404

def test_threaded_comments_and_parent_redaction():
    alice_client = TestClient(app)
    alice_csrf, _ = _login(alice_client, f"alice.{uuid.uuid4().hex[:6]}@sst.scaler.com")

    bob_client = TestClient(app)
    bob_csrf, _ = _login(bob_client, f"bob.{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    # Alice posts parent comment
    res1 = alice_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Root parent comment"},
        headers={"x-csrf-token": alice_csrf}
    )
    assert res1.status_code == 201
    parent_id = res1.json()["id"]

    # Bob posts reply with parent_id
    res2 = bob_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Child reply to root", "parent_id": parent_id},
        headers={"x-csrf-token": bob_csrf}
    )
    assert res2.status_code == 201
    assert res2.json()["parent_id"] == parent_id

    # Alice deletes her parent comment -> should be redacted to [Deleted] to preserve child replies
    del_res = alice_client.delete(
        f"/api/comments/{parent_id}",
        headers={"x-csrf-token": alice_csrf}
    )
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "redacted"

    # Fetch comments -> parent is [Deleted] and child is intact
    get_res = alice_client.get(f"/api/notes/{note_id}/comments")
    assert get_res.status_code == 200
    comments = get_res.json()["comments"]
    assert len(comments) == 2
    parent_doc = next(c for c in comments if c["id"] == parent_id)
    assert parent_doc["content"] == "[Deleted]"

def test_reddit_style_voting_3_state():
    alice_client = TestClient(app)
    alice_csrf, _ = _login(alice_client, f"alice.{uuid.uuid4().hex[:6]}@sst.scaler.com")

    bob_client = TestClient(app)
    bob_csrf, bob_id = _login(bob_client, f"bob.{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    post_res = alice_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Interesting insight here"},
        headers={"x-csrf-token": alice_csrf}
    )
    assert post_res.status_code == 201
    comment_id = post_res.json()["id"]

    # 1. Bob upvotes neutral -> +1
    uv_res = bob_client.post(
        f"/api/comments/{comment_id}/vote",
        json={"action": "upvote"},
        headers={"x-csrf-token": bob_csrf}
    )
    assert uv_res.status_code == 200
    assert uv_res.json()["user_vote"] == "upvote"
    assert uv_res.json()["score"] == 1

    # 2. Bob upvotes again -> toggle off (score -1 -> 0)
    uv_res2 = bob_client.post(
        f"/api/comments/{comment_id}/vote",
        json={"action": "upvote"},
        headers={"x-csrf-token": bob_csrf}
    )
    assert uv_res2.status_code == 200
    assert uv_res2.json()["user_vote"] is None
    assert uv_res2.json()["score"] == 0

    # 3. Bob downvotes neutral -> -1
    dv_res = bob_client.post(
        f"/api/comments/{comment_id}/vote",
        json={"action": "downvote"},
        headers={"x-csrf-token": bob_csrf}
    )
    assert dv_res.status_code == 200
    assert dv_res.json()["user_vote"] == "downvote"
    assert dv_res.json()["score"] == -1

    # 4. Bob upvotes while currently downvoted -> switch to upvote (score +2 -> 1)
    switch_res = bob_client.post(
        f"/api/comments/{comment_id}/vote",
        json={"action": "upvote"},
        headers={"x-csrf-token": bob_csrf}
    )
    assert switch_res.status_code == 200
    assert switch_res.json()["user_vote"] == "upvote"
    assert switch_res.json()["score"] == 1

    # 5. Bob downvotes while currently upvoted -> switch to downvote (score -2 -> -1)
    switch_back = bob_client.post(
        f"/api/comments/{comment_id}/vote",
        json={"action": "downvote"},
        headers={"x-csrf-token": bob_csrf}
    )
    assert switch_back.status_code == 200
    assert switch_back.json()["user_vote"] == "downvote"
    assert switch_back.json()["score"] == -1

    # 6. Bob downvotes again -> toggle off (score +1 -> 0)
    dv_off = bob_client.post(
        f"/api/comments/{comment_id}/vote",
        json={"action": "downvote"},
        headers={"x-csrf-token": bob_csrf}
    )
    assert dv_off.status_code == 200
    assert dv_off.json()["user_vote"] is None
    assert dv_off.json()["score"] == 0

def test_sorting_newest_and_top():
    client1 = TestClient(app)
    csrf1, _ = _login(client1, f"user1.{uuid.uuid4().hex[:6]}@sst.scaler.com")
    client2 = TestClient(app)
    csrf2, _ = _login(client2, f"user2.{uuid.uuid4().hex[:6]}@sst.scaler.com")

    note_id = _new_test_note()

    # Post Comment A
    res_a = client1.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "First Comment A"},
        headers={"x-csrf-token": csrf1}
    )
    id_a = res_a.json()["id"]

    # Post Comment B (brief delay guarantees distinct timestamp on Windows clock tick)
    import time
    time.sleep(0.02)
    res_b = client1.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Second Comment B"},
        headers={"x-csrf-token": csrf1}
    )
    id_b = res_b.json()["id"]

    # Upvote Comment A twice
    client1.post(f"/api/comments/{id_a}/vote", json={"action": "upvote"}, headers={"x-csrf-token": csrf1})
    client2.post(f"/api/comments/{id_a}/vote", json={"action": "upvote"}, headers={"x-csrf-token": csrf2})

    # Default sort is top -> Comment A (score 2) should be first
    get_default = client1.get(f"/api/notes/{note_id}/comments")
    assert get_default.status_code == 200
    assert get_default.json()["comments"][0]["id"] == id_a

    # Explicit sort=newest -> Comment B should be first
    get_newest = client1.get(f"/api/notes/{note_id}/comments?sort=newest")
    assert get_newest.status_code == 200
    assert get_newest.json()["comments"][0]["id"] == id_b

    # Explicit sort=top -> Comment A should be first
    get_top = client1.get(f"/api/notes/{note_id}/comments?sort=top")
    assert get_top.status_code == 200
    assert get_top.json()["comments"][0]["id"] == id_a


def test_content_moderation_flags_violation(monkeypatch):
    client = TestClient(app)
    csrf, _ = _login(client, f"mod_{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    import httpx

    # Mock OpenAI Moderation response returning flagged: True for hate / self-harm
    class MockFlaggedResponse:
        status_code = 200
        def json(self):
            return {
                "id": "modr-123",
                "results": [
                    {
                        "flagged": True,
                        "categories": {
                            "hate": True,
                            "harassment": False,
                            "self-harm": True
                        }
                    }
                ]
            }

    async def mock_post(self, *args, **kwargs):
        return MockFlaggedResponse()

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-mock-key")

    res_flagged = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Flagged content evaluated by AI"},
        headers={"x-csrf-token": csrf}
    )
    # AI flagged content is saved as quarantined; public POST response must omit moderation_reasons
    assert res_flagged.status_code == 201
    flagged_data = res_flagged.json()
    assert flagged_data["status"] == "quarantined"
    assert "moderation_reasons" not in flagged_data
    stored_flagged = in_memory_store.get_comment_by_id(flagged_data["id"])
    assert "hate" in stored_flagged["moderation_reasons"]
    assert "self-harm" in stored_flagged["moderation_reasons"]

    # Quarantined comments should NOT appear in the public list
    public_res = client.get(f"/api/notes/{note_id}/comments")
    assert public_res.status_code == 200
    assert not any(c["id"] == flagged_data["id"] for c in public_res.json()["comments"])

    # Test unflagged clean content passes through as published
    class MockCleanResponse:
        status_code = 200
        def json(self):
            return {
                "id": "modr-456",
                "results": [
                    {
                        "flagged": False,
                        "categories": {
                            "hate": False,
                            "harassment": False,
                            "self-harm": False
                        }
                    }
                ]
            }

    async def mock_clean_post(self, *args, **kwargs):
        return MockCleanResponse()

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_clean_post)

    res_clean = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Clean helpful lecture discussion comment."},
        headers={"x-csrf-token": csrf}
    )
    assert res_clean.status_code == 201
    assert res_clean.json()["status"] == "published"

    # Test proactive spam detection auto-quarantines scam/promotional comments
    res_spam = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Claim your free bitcoin now at http://crypto.xyz airdrop!"},
        headers={"x-csrf-token": csrf}
    )
    assert res_spam.status_code == 201
    spam_data = res_spam.json()
    assert spam_data["status"] == "quarantined"
    assert "moderation_reasons" not in spam_data
    stored_spam = in_memory_store.get_comment_by_id(spam_data["id"])
    assert any("spam" in r for r in stored_spam["moderation_reasons"])


def test_comment_reporting_pipeline():
    suffix = uuid.uuid4().hex[:6]
    alice_client = TestClient(app)
    alice_csrf, alice_id = _login(alice_client, f"alice.{suffix}.25bcs10001@sst.scaler.com")

    bob_client = TestClient(app)
    bob_csrf, bob_id = _login(bob_client, f"bob.{suffix}.25bcs10002@sst.scaler.com")

    charlie_client = TestClient(app)
    charlie_csrf, charlie_id = _login(charlie_client, f"charlie.{suffix}.25bcs10003@sst.scaler.com")

    note_id = _new_test_note()

    # Alice posts comment
    post_res = alice_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Suspicious promotion link"},
        headers={"x-csrf-token": alice_csrf}
    )
    assert post_res.status_code == 201
    comment_id = post_res.json()["id"]
    assert post_res.json()["status"] == "published"

    # Bob reports comment as Spam
    rep1 = bob_client.post(
        f"/api/comments/{comment_id}/report",
        json={"reason": "Spam"},
        headers={"x-csrf-token": bob_csrf}
    )
    assert rep1.status_code == 200
    assert rep1.json()["status"] == "reported"

    # Bob reports again (duplicate report by same user)
    rep2 = bob_client.post(
        f"/api/comments/{comment_id}/report",
        json={"reason": "Spam"},
        headers={"x-csrf-token": bob_csrf}
    )
    assert rep2.status_code == 200

    # Charlie reports as Harassment
    rep3 = charlie_client.post(
        f"/api/comments/{comment_id}/report",
        json={"reason": "Harassment / Toxicity"},
        headers={"x-csrf-token": charlie_csrf}
    )
    assert rep3.status_code == 200

    # Reported comments must remain visible in public comments
    public_res = alice_client.get(f"/api/notes/{note_id}/comments")
    assert public_res.status_code == 200
    comments = public_res.json()["comments"]
    matching = [c for c in comments if c["id"] == comment_id]
    assert len(matching) == 1
    target = matching[0]
    assert target["status"] == "reported"
    assert "reported_by" not in target
    assert "report_history" not in target
    assert "moderation_reasons" not in target
    stored = in_memory_store.get_comment_by_id(comment_id)
    assert bob_id in stored["reported_by"]
    assert charlie_id in stored["reported_by"]
    assert stored["reported_by"].count(bob_id) == 1


def test_moderation_queue_rbac_and_resolution():
    suffix = uuid.uuid4().hex[:6]
    student_client = TestClient(app)
    student_csrf, student_id = _login(student_client, f"student.{suffix}.25bcs10005@sst.scaler.com")

    mod_client = TestClient(app)
    mod_csrf, mod_id = _login(mod_client, f"mod.{suffix}.25bcs10006@sst.scaler.com")

    # Promote mod user to "moderator" role
    db = get_mongo_db()
    if db is not None:
        try:
            from bson import ObjectId
            db.users.update_one({"_id": ObjectId(mod_id)}, {"$set": {"role": "moderator"}})
        except Exception:
            db.users.update_one({"_id": mod_id}, {"$set": {"role": "moderator"}})
    else:
        in_memory_store.users[mod_id]["role"] = "moderator"

    # Student attempts to access moderation queue -> 403 Forbidden
    student_queue_res = student_client.get("/api/moderation/queue")
    assert student_queue_res.status_code == 403

    # Student posts a comment and reports it
    note_id = _new_test_note()
    post_res = student_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Content needing mod review"},
        headers={"x-csrf-token": student_csrf}
    )
    comment_id = post_res.json()["id"]

    student_client.post(
        f"/api/comments/{comment_id}/report",
        json={"reason": "Spam"},
        headers={"x-csrf-token": student_csrf}
    )

    # Moderator accesses moderation queue -> 200 OK
    mod_queue_res = mod_client.get("/api/moderation/queue")
    assert mod_queue_res.status_code == 200
    queue = mod_queue_res.json()["queue"]
    assert any(c["id"] == comment_id for c in queue)

    # Moderator approves comment -> status becomes published
    approve_res = mod_client.post(
        f"/api/moderation/queue/{comment_id}/resolve",
        json={"action": "approve"},
        headers={"x-csrf-token": mod_csrf}
    )
    assert approve_res.status_code == 200
    assert approve_res.json()["status"] == "published"

    # Moderator deletes comment -> status becomes deleted
    delete_res = mod_client.post(
        f"/api/moderation/queue/{comment_id}/resolve",
        json={"action": "delete"},
        headers={"x-csrf-token": mod_csrf}
    )
    assert delete_res.status_code == 200
    assert delete_res.json()["status"] == "deleted"


def test_comment_rate_limiting_upstash_failure_dev_fallback(monkeypatch):
    """
    Reliability check: When Upstash Redis fails in local development,
    the fallback path falls back cleanly to the in-memory limiter.
    """
    import asyncio
    from api.routes.comments import check_comment_rate_limit
    from fastapi import HTTPException

    async def mock_upstash_fail(*args, **kwargs):
        raise HTTPException(status_code=503, detail="Simulated Upstash connection outage")

    monkeypatch.setattr("api.core.rate_limiter.check_upstash_rate_limit_async", mock_upstash_fail)
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://mock-redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "mock-token")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.delenv("VERCEL_ENV", raising=False)

    try:
        asyncio.run(check_comment_rate_limit("test-user-dev-fallback"))
    except NameError as ne:
        pytest.fail(f"NameError raised during Upstash fallback: {ne}")
    except HTTPException as he:
        pytest.fail(f"HTTPException raised instead of falling back in dev mode: {he}")


def test_comment_sanitization_adversarial_xss():
    """
    Code/Markdown preservation check: backend sanitizer strips null bytes and enforces
    the 1000-char limit without regex-mangling angle brackets in C++ generics or
    comparisons (HTML/script safety is enforced in ReactMarkdown + rehype-sanitize).
    """
    from api.routes.comments import sanitize_comment_content

    cpp = "vector<int> v; std::map<string, vector<int>> m; if (a < b && b > c) return 1;"
    assert sanitize_comment_content(cpp) == cpp

    md = "**Bold Title** and `code_snippet()` and ```cpp\nvector<pair<int, int>> adj;\n```"
    assert sanitize_comment_content(md) == md

    # Null bytes are stripped and length is bounded to 1000 chars
    assert sanitize_comment_content("  hello\x00world  ") == "helloworld"
    long_text = "x<y>" * 400
    assert len(sanitize_comment_content(long_text)) == 1000


def test_delete_account_recalculates_comment_scores():
    """Deleting a voter account scrubs votes and recalculates score = upvotes - downvotes."""
    author_client = TestClient(app)
    author_csrf, _ = _login(author_client, f"author.{uuid.uuid4().hex[:6]}.25bcs101@sst.scaler.com")

    bob_client = TestClient(app)
    bob_csrf, _ = _login(bob_client, f"bobdel.{uuid.uuid4().hex[:6]}.25bcs102@sst.scaler.com")

    carol_client = TestClient(app)
    carol_csrf, _ = _login(carol_client, f"carol.{uuid.uuid4().hex[:6]}.25bcs103@sst.scaler.com")

    dave_client = TestClient(app)
    dave_csrf, _ = _login(dave_client, f"dave.{uuid.uuid4().hex[:6]}.25bcs104@sst.scaler.com")

    note_id = _new_test_note()
    c_up = author_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Single upvote target"},
        headers={"x-csrf-token": author_csrf},
    ).json()["id"]
    c_down = author_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Single downvote target"},
        headers={"x-csrf-token": author_csrf},
    ).json()["id"]
    c_multi = author_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Multi voter target"},
        headers={"x-csrf-token": author_csrf},
    ).json()["id"]

    # Bob upvotes c_up (+1), downvotes c_down (-1), upvotes c_multi (+1)
    assert bob_client.post(f"/api/comments/{c_up}/vote", json={"action": "upvote"}, headers={"x-csrf-token": bob_csrf}).json()["score"] == 1
    assert bob_client.post(f"/api/comments/{c_down}/vote", json={"action": "downvote"}, headers={"x-csrf-token": bob_csrf}).json()["score"] == -1
    assert bob_client.post(f"/api/comments/{c_multi}/vote", json={"action": "upvote"}, headers={"x-csrf-token": bob_csrf}).json()["score"] == 1
    # Carol upvotes c_multi (+2), Dave downvotes c_multi (+1)
    assert carol_client.post(f"/api/comments/{c_multi}/vote", json={"action": "upvote"}, headers={"x-csrf-token": carol_csrf}).json()["score"] == 2
    assert dave_client.post(f"/api/comments/{c_multi}/vote", json={"action": "downvote"}, headers={"x-csrf-token": dave_csrf}).json()["score"] == 1

    # Bob deletes account
    del_res = bob_client.delete("/api/users/me", headers={"x-csrf-token": bob_csrf})
    assert del_res.status_code == 204

    comments = author_client.get(f"/api/notes/{note_id}/comments").json()["comments"]
    by_id = {c["id"]: c for c in comments}

    assert by_id[c_up]["score"] == 0
    assert by_id[c_down]["score"] == 0
    assert by_id[c_multi]["score"] == 0
    for item in by_id.values():
        assert "upvoted_by" not in item
        assert "downvoted_by" not in item
    assert in_memory_store.get_comment_by_id(c_up)["upvoted_by"] == []
    assert in_memory_store.get_comment_by_id(c_down)["downvoted_by"] == []
    assert len(in_memory_store.get_comment_by_id(c_multi)["upvoted_by"]) == 1
    assert len(in_memory_store.get_comment_by_id(c_multi)["downvoted_by"]) == 1


def test_comment_vote_and_report_rate_limits(monkeypatch):
    """POST vote and report endpoints enforce configurable rate limits and fail closed in prod."""
    from api.core.rate_limiter import _local_rate_limit_store

    _local_rate_limit_store.clear()
    author_client = TestClient(app)
    author_csrf, _ = _login(author_client, f"rlauthor.{uuid.uuid4().hex[:6]}.25bcs105@sst.scaler.com")
    voter_client = TestClient(app)
    voter_csrf, _ = _login(voter_client, f"rlvoter.{uuid.uuid4().hex[:6]}.25bcs106@sst.scaler.com")
    note_id = _new_test_note()

    c1 = author_client.post(f"/api/notes/{note_id}/comments", json={"content": "C1"}, headers={"x-csrf-token": author_csrf}).json()["id"]
    c2 = author_client.post(f"/api/notes/{note_id}/comments", json={"content": "C2"}, headers={"x-csrf-token": author_csrf}).json()["id"]
    c3 = author_client.post(f"/api/notes/{note_id}/comments", json={"content": "C3"}, headers={"x-csrf-token": author_csrf}).json()["id"]

    monkeypatch.setattr(settings, "RATE_LIMIT_COMMENT_VOTE_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_COMMENT_REPORT_MAX", 2)

    assert voter_client.post(f"/api/comments/{c1}/vote", json={"action": "upvote"}, headers={"x-csrf-token": voter_csrf}).status_code == 200
    assert voter_client.post(f"/api/comments/{c2}/vote", json={"action": "upvote"}, headers={"x-csrf-token": voter_csrf}).status_code == 200
    vote_blocked = voter_client.post(f"/api/comments/{c3}/vote", json={"action": "upvote"}, headers={"x-csrf-token": voter_csrf})
    assert vote_blocked.status_code == 429

    assert voter_client.post(f"/api/comments/{c1}/report", json={"reason": "Spam"}, headers={"x-csrf-token": voter_csrf}).status_code == 200
    assert voter_client.post(f"/api/comments/{c2}/report", json={"reason": "Spam"}, headers={"x-csrf-token": voter_csrf}).status_code == 200
    report_blocked = voter_client.post(f"/api/comments/{c3}/report", json={"reason": "Spam"}, headers={"x-csrf-token": voter_csrf})
    assert report_blocked.status_code == 429

    # Production without Upstash fails closed with 503
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
    prod_vote = voter_client.post(f"/api/comments/{c1}/vote", json={"action": "upvote"}, headers={"x-csrf-token": voter_csrf})
    assert prod_vote.status_code == 503


def test_comments_reject_nonexistent_term_locked_and_draft_notes():
    """Comment endpoints must enforce note existence, term eligibility, and publication status."""
    y1_client = TestClient(app)
    y1_csrf, _ = _login(y1_client, f"y1.{uuid.uuid4().hex[:6]}.26bcs1001@sst.scaler.com")

    y2_client = TestClient(app)
    y2_csrf, _ = _login(y2_client, f"y2.{uuid.uuid4().hex[:6]}.25bcs1002@sst.scaler.com")

    mod_client = TestClient(app)
    mod_csrf, mod_id = _login(mod_client, f"mod.{uuid.uuid4().hex[:6]}.25bcs1003@sst.scaler.com")
    in_memory_store.users[mod_id]["role"] = "moderator"

    # 1. Missing note -> 404 on GET and POST
    missing_id = f"test-note-missing-{uuid.uuid4().hex[:6]}"
    assert y1_client.get(f"/api/notes/{missing_id}/comments").status_code == 404
    assert y1_client.post(
        f"/api/notes/{missing_id}/comments",
        json={"content": "Should fail"},
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 404

    # 2. Term 5 approved note -> Year 2 can comment/read, Year 1 is blocked with 403 across actions
    t5_note_id = _new_test_note(term_number=5, approval_status="approved")
    seed_comment = y2_client.post(
        f"/api/notes/{t5_note_id}/comments",
        json={"content": "Year 2 discussion"},
        headers={"x-csrf-token": y2_csrf},
    )
    assert seed_comment.status_code == 201
    t5_comment_id = seed_comment.json()["id"]

    assert y1_client.get(f"/api/notes/{t5_note_id}/comments").status_code == 403
    assert y1_client.post(
        f"/api/notes/{t5_note_id}/comments",
        json={"content": "Bypass term gate"},
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 403
    assert y1_client.post(
        f"/api/comments/{t5_comment_id}/vote",
        json={"action": "upvote"},
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 403
    assert y1_client.post(
        f"/api/comments/{t5_comment_id}/report",
        json={"reason": "Spam"},
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 403
    assert y1_client.delete(
        f"/api/comments/{t5_comment_id}",
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 403

    # 3. Unpublished draft note -> regular student blocked with 403, moderator allowed
    draft_note_id = _new_test_note(term_number=1, approval_status="draft")
    assert y1_client.get(f"/api/notes/{draft_note_id}/comments").status_code == 403
    assert y1_client.post(
        f"/api/notes/{draft_note_id}/comments",
        json={"content": "Commenting on unpublished draft"},
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 403
    assert mod_client.get(f"/api/notes/{draft_note_id}/comments").status_code == 200
    assert mod_client.post(
        f"/api/notes/{draft_note_id}/comments",
        json={"content": "Moderator review note"},
        headers={"x-csrf-token": mod_csrf},
    ).status_code == 201


def test_comments_reject_cross_note_parent_reply():
    """Replying under note B to a parent_id belonging to note A must fail with 400 Bad Request."""
    client = TestClient(app)
    csrf, _ = _login(client, f"reply.{uuid.uuid4().hex[:6]}.25bcs1004@sst.scaler.com")

    note_a = _new_test_note(term_number=1)
    note_b = _new_test_note(term_number=1)

    parent_res = client.post(
        f"/api/notes/{note_a}/comments",
        json={"content": "Parent comment on note A"},
        headers={"x-csrf-token": csrf},
    )
    assert parent_res.status_code == 201
    parent_id = parent_res.json()["id"]

    cross_reply = client.post(
        f"/api/notes/{note_b}/comments",
        json={"content": "Cross-note orphan reply", "parent_id": parent_id},
        headers={"x-csrf-token": csrf},
    )
    assert cross_reply.status_code == 400
    assert "different" in cross_reply.json()["message"].lower() or "belong" in cross_reply.json()["message"].lower()
    assert client.get(f"/api/notes/{note_b}/comments").json()["total"] == 0


def test_mongo_comment_report_quarantine_promotion_is_concurrency_safe():
    """
    Concurrent reports arriving simultaneously near the auto-quarantine threshold must
    evaluate threshold against post-write history and declare newly_quarantined=True
    for exactly one winning worker.
    """
    import copy
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timezone
    from pymongo import ReturnDocument
    from api.repositories.mongo.community import _MongoCommentsRepo

    now_iso = datetime.now(timezone.utc).isoformat()
    lock = threading.Lock()
    docs = {
        "c-race-1": {
            "_id": "c-race-1",
            "note_id": "test-t1-note",
            "status": "reported",
            "reported_by": ["u1", "u2", "u3"],
            "moderation_reasons": ["Spam"],
            "report_history": [
                {"user_id": f"u{i}", "reason": "Spam", "reported_at": now_iso}
                for i in (1, 2, 3)
            ],
        }
    }

    def _matches(doc, query):
        for k, v in query.items():
            if k == "$or":
                if not any(_matches(doc, sub) for sub in v):
                    return False
            elif k == "$and":
                if not all(_matches(doc, sub) for sub in v):
                    return False
            elif k == "_id" and doc.get("_id") != v:
                return False
            elif k == "status" and isinstance(v, dict):
                if "$ne" in v and doc.get("status") == v["$ne"]:
                    return False
                if "$in" in v and doc.get("status") not in v["$in"]:
                    return False
            elif k == "status" and not isinstance(v, dict):
                if doc.get("status") != v:
                    return False
            elif k == "reported_by" and isinstance(v, dict) and "$ne" in v:
                if v["$ne"] in doc.get("reported_by", []):
                    return False
        return True

    class _AtomicFakeCommentsCol:
        def find_one(self, query):
            with lock:
                for d in docs.values():
                    if _matches(d, query):
                        return copy.deepcopy(d)
                return None

        def find_one_and_update(self, query, update, return_document=ReturnDocument.AFTER):
            with lock:
                for _key, d in docs.items():
                    if not _matches(d, query):
                        continue
                    for field, val in update.get("$addToSet", {}).items():
                        lst = d.setdefault(field, [])
                        if val not in lst:
                            lst.append(val)
                    for field, val in update.get("$push", {}).items():
                        d.setdefault(field, []).append(val)
                    for field, val in update.get("$set", {}).items():
                        d[field] = val
                    return copy.deepcopy(d)
                return None

    class _FakeDb:
        def __getitem__(self, name):
            return _AtomicFakeCommentsCol()

    repo = _MongoCommentsRepo(_FakeDb())

    barrier = threading.Barrier(2)

    def _worker(uid):
        barrier.wait()
        return repo.report("c-race-1", uid, "Abuse", threshold=5, window_hours=2)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_worker, ["u4", "u5"]))

    assert docs["c-race-1"]["status"] == "quarantined"
    assert set(docs["c-race-1"]["reported_by"]) == {"u1", "u2", "u3", "u4", "u5"}
    assert sum(1 for _, newly in results if newly) == 1


def test_public_comment_privacy_and_moderation_isolation():
    """
    Verifies all student-facing comment endpoints omit internal voter lists, reporter
    lists, report_history, and moderation_reasons while returning per-viewer user_vote,
    and ensures moderation queue access stays strictly restricted to moderators/admins.
    """
    suffix = uuid.uuid4().hex[:6]
    alice_client = TestClient(app)
    alice_csrf, alice_id = _login(alice_client, f"priv_alice.{suffix}.25bcs111@sst.scaler.com")
    bob_client = TestClient(app)
    bob_csrf, bob_id = _login(bob_client, f"priv_bob.{suffix}.25bcs112@sst.scaler.com")
    mod_client = TestClient(app)
    _, mod_id = _login(mod_client, f"priv_mod.{suffix}.25bcs113@sst.scaler.com")
    in_memory_store.users[mod_id]["role"] = "moderator"

    note_id = _new_test_note()
    created_pub = alice_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Privacy check public comment"},
        headers={"x-csrf-token": alice_csrf},
    )
    assert created_pub.status_code == 201
    pub_json = created_pub.json()
    for private_key in ("upvoted_by", "downvoted_by", "reported_by", "report_history", "moderation_reasons"):
        assert private_key not in pub_json
    assert pub_json["user_vote"] is None

    # Alice upvotes and Bob reports the comment
    cid = pub_json["id"]
    assert alice_client.post(f"/api/comments/{cid}/vote", json={"action": "upvote"}, headers={"x-csrf-token": alice_csrf}).json()["user_vote"] == "upvote"
    assert bob_client.post(f"/api/comments/{cid}/report", json={"reason": "Privacy test flag"}, headers={"x-csrf-token": bob_csrf}).status_code == 200

    # Alice sees her own user_vote == "upvote" and no private arrays
    alice_list = alice_client.get(f"/api/notes/{note_id}/comments").json()["comments"]
    alice_item = next(c for c in alice_list if c["id"] == cid)
    assert alice_item["user_vote"] == "upvote"
    for private_key in ("upvoted_by", "downvoted_by", "reported_by", "report_history", "moderation_reasons"):
        assert private_key not in alice_item

    # Bob sees user_vote == None (Alice's vote is never exposed) and no report metadata
    bob_list = bob_client.get(f"/api/notes/{note_id}/comments").json()["comments"]
    bob_item = next(c for c in bob_list if c["id"] == cid)
    assert bob_item["user_vote"] is None
    for private_key in ("upvoted_by", "downvoted_by", "reported_by", "report_history", "moderation_reasons"):
        assert private_key not in bob_item

    # Quarantined post response also hides moderation_reasons from the student
    quarantined_post = alice_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Claim free bitcoin airdrop at http://crypto.xyz now!"},
        headers={"x-csrf-token": alice_csrf},
    )
    assert quarantined_post.status_code == 201
    assert quarantined_post.json()["status"] == "quarantined"
    assert "moderation_reasons" not in quarantined_post.json()

    # Ordinary student cannot access moderation queue
    assert alice_client.get("/api/moderation/queue").status_code == 403
    assert bob_client.get("/api/moderation/queue").status_code == 403

    # Authorized moderator receives full ModerationCommentResponse details
    mod_queue = mod_client.get("/api/moderation/queue")
    assert mod_queue.status_code == 200
    queue_by_id = {q["id"]: q for q in mod_queue.json()["queue"]}
    assert alice_id in queue_by_id[cid]["upvoted_by"]
    assert bob_id in queue_by_id[cid]["reported_by"]
    assert "Privacy test flag" in queue_by_id[cid]["moderation_reasons"]
    assert len(queue_by_id[cid]["report_history"]) == 1


def test_cursor_pagination_threads_replies_and_deep_links(monkeypatch):
    """
    Tests keyset pagination across top/newest sorts, deterministic tie breaking,
    no duplicates across pages, malformed cursor rejection (400), bounded reply
    previews + paginated /replies, and deep-link ancestor chain inclusion.
    """
    monkeypatch.setattr(settings, "RATE_LIMIT_COMMENT_MAX", 100)
    suffix = uuid.uuid4().hex[:6]
    client = TestClient(app)
    csrf, user_id = _login(client, f"pager.{suffix}.25bcs140@sst.scaler.com")
    note_id = _new_test_note()

    # Seed 7 root comments directly with controlled scores and timestamps (including ties)
    roots = []
    for i in range(7):
        created = in_memory_store.add_comment(
            note_id=note_id,
            user_id=user_id,
            content=f"Root comment {i}",
            parent_id=None,
            status="published",
        )
        # Deterministic timestamps and score ties on i=2,3 (score=5) and i=4,5 (score=1)
        created["created_at"] = f"2026-10-01T00:0{i}:00+00:00"
        if i in (2, 3):
            created["score"] = 5
        elif i in (4, 5):
            created["score"] = 1
        elif i == 6:
            created["score"] = 10
        roots.append(created)

    # Empty final check on single-page large limit
    full = client.get(f"/api/notes/{note_id}/comments?sort=top&limit=50")
    assert full.status_code == 200
    assert full.json()["has_more"] is False
    assert full.json()["next_cursor"] is None
    assert len(full.json()["comments"]) == 7

    # Walk pages (limit=3) in sort=top without duplicates
    seen_top = []
    cursor = None
    pages = 0
    while True:
        url = f"/api/notes/{note_id}/comments?sort=top&limit=3"
        if cursor:
            url += f"&cursor={cursor}"
        res = client.get(url)
        assert res.status_code == 200
        body = res.json()
        page_roots = [c["id"] for c in body["comments"] if not c["parent_id"]]
        seen_top.extend(page_roots)
        pages += 1
        if not body["has_more"]:
            assert body["next_cursor"] is None
            break
        cursor = body["next_cursor"]
        assert cursor
        if pages == 1:
            p1_cursor = cursor

    assert pages == 3
    assert len(seen_top) == 7
    assert len(set(seen_top)) == 7
    # Top score first (roots[6]=10), then score=5 tie broken by newer created_at (roots[3], roots[2])
    assert seen_top[0] == roots[6]["id"]
    assert seen_top[1] == roots[3]["id"]
    assert seen_top[2] == roots[2]["id"]

    # Walk pages in sort=newest without duplicates
    seen_newest = []
    cursor_n = None
    while True:
        url = f"/api/notes/{note_id}/comments?sort=newest&limit=4"
        if cursor_n:
            url += f"&cursor={cursor_n}"
        res = client.get(url)
        assert res.status_code == 200
        body = res.json()
        seen_newest.extend(c["id"] for c in body["comments"] if not c["parent_id"])
        if not body["has_more"]:
            break
        cursor_n = body["next_cursor"]

    assert seen_newest == [r["id"] for r in reversed(roots)]

    # Invalid & mismatched-sort cursors must be rejected with 400 Bad Request
    assert client.get(f"/api/notes/{note_id}/comments?cursor=not-valid-base64!").status_code == 400
    assert client.get(f"/api/notes/{note_id}/comments?sort=newest&cursor={p1_cursor}").status_code == 400

    # Add 8 replies under roots[6] (first page top root) and verify bounded preview=3 + paginated /replies
    reply_ids = []
    for j in range(8):
        rep = in_memory_store.add_comment(
            note_id=note_id,
            user_id=user_id,
            content=f"Reply {j}",
            parent_id=roots[6]["id"],
            status="published",
        )
        rep["created_at"] = f"2026-10-01T01:0{j}:00+00:00"
        reply_ids.append(rep["id"])

    p1 = client.get(f"/api/notes/{note_id}/comments?sort=top&limit=2").json()
    top_root = next(c for c in p1["comments"] if c["id"] == roots[6]["id"])
    assert top_root["reply_count"] == 8
    assert top_root["has_more_replies"] is True
    loaded_replies = [c for c in p1["comments"] if c["parent_id"] == roots[6]["id"]]
    assert len(loaded_replies) == 3

    # Paginate /replies endpoint
    rep_p1 = client.get(f"/api/notes/{note_id}/comments/{roots[6]['id']}/replies?limit=5")
    assert rep_p1.status_code == 200
    rp1_data = rep_p1.json()
    assert len(rp1_data["comments"]) == 5
    assert rp1_data["has_more"] is True
    rep_p2 = client.get(
        f"/api/notes/{note_id}/comments/{roots[6]['id']}/replies?limit=5&cursor={rp1_data['next_cursor']}"
    )
    assert rep_p2.status_code == 200
    rp2_data = rep_p2.json()
    assert len(rp2_data["comments"]) == 3
    assert rp2_data["has_more"] is False
    all_rep_ids = [c["id"] for c in rp1_data["comments"]] + [c["id"] for c in rp2_data["comments"]]
    assert all_rep_ids == reply_ids

    # Deep link to nested reply under roots[0] (not on top page 1) includes ancestor chain on page 1
    deep_child = in_memory_store.add_comment(
        note_id=note_id,
        user_id=user_id,
        content="Deep-linked child reply",
        parent_id=roots[0]["id"],
        status="published",
    )
    deep_res = client.get(
        f"/api/notes/{note_id}/comments?sort=top&limit=2&comment_id={deep_child['id']}"
    )
    assert deep_res.status_code == 200
    deep_ids = [c["id"] for c in deep_res.json()["comments"]]
    assert len(deep_ids) == len(set(deep_ids))
    assert roots[0]["id"] in deep_ids
    assert deep_child["id"] in deep_ids


def test_reply_creation_succeeds_even_if_notification_fails():
    """
    Notification delivery failure must not fail comment creation (201) after the
    comment has already been persisted, preventing duplicate comment retries.
    """
    from dataclasses import replace
    from api.repositories import get_repositories

    suffix = uuid.uuid4().hex[:6]
    parent_client = TestClient(app)
    p_csrf, _ = _login(parent_client, f"notif_p.{suffix}.25bcs150@sst.scaler.com")
    reply_client = TestClient(app)
    r_csrf, _ = _login(reply_client, f"notif_r.{suffix}.25bcs151@sst.scaler.com")
    note_id = _new_test_note()

    root_res = parent_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Parent comment before notification outage"},
        headers={"x-csrf-token": p_csrf},
    )
    assert root_res.status_code == 201
    parent_id = root_res.json()["id"]

    real_repos = get_repositories()

    class FailingNotificationsRepo:
        def __getattr__(self, name):
            return getattr(real_repos.notifications, name)

        def create(self, *args, **kwargs):
            raise RuntimeError("Simulated notification store outage")

    app.dependency_overrides[get_repositories] = lambda: replace(
        real_repos, notifications=FailingNotificationsRepo()
    )
    try:
        reply_res = reply_client.post(
            f"/api/notes/{note_id}/comments",
            json={"content": "Persisted reply despite notif error", "parent_id": parent_id},
            headers={"x-csrf-token": r_csrf},
        )
        assert reply_res.status_code == 201
        assert reply_res.json()["content"] == "Persisted reply despite notif error"

        listed = parent_client.get(f"/api/notes/{note_id}/comments").json()["comments"]
        assert any(c["id"] == reply_res.json()["id"] for c in listed)
    finally:
        app.dependency_overrides.pop(get_repositories, None)


def test_moderation_resolve_cas_prevents_duplicates_and_preserves_child_replies():
    """
    Concurrent/repeat resolve_moderation returns 409 without duplicate audit logs or
    notifications, skips notifying '[deleted]', and preserves active child replies.
    """
    from api.repositories import get_repositories

    suffix = uuid.uuid4().hex[:6]
    stu_client = TestClient(app)
    s_csrf, s_user = _login(stu_client, f"cas_stu.{suffix}.25bcs401@sst.scaler.com")

    rep_client = TestClient(app)
    r_csrf, _ = _login(rep_client, f"cas_rep.{suffix}.25bcs402@sst.scaler.com")

    mod_client = TestClient(app)
    m_csrf, mod_id = _login(mod_client, f"cas_mod.{suffix}.25bcs403@sst.scaler.com")
    in_memory_store.users[mod_id]["role"] = "moderator"

    note_id = _new_test_note()

    root_res = stu_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Reported parent with child reply"},
        headers={"x-csrf-token": s_csrf},
    )
    assert root_res.status_code == 201
    parent_id = root_res.json()["id"]

    child_res = rep_client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Legitimate child reply stays visible", "parent_id": parent_id},
        headers={"x-csrf-token": r_csrf},
    )
    assert child_res.status_code == 201
    child_id = child_res.json()["id"]

    assert (
        rep_client.post(
            f"/api/comments/{parent_id}/report",
            json={"reason": "Abuse"},
            headers={"x-csrf-token": r_csrf},
        ).status_code
        == 200
    )

    # First approve succeeds (200); repeat approve conflicts (409) with 1 audit log
    first_app = mod_client.post(
        f"/api/moderation/queue/{parent_id}/resolve",
        json={"action": "approve"},
        headers={"x-csrf-token": m_csrf},
    )
    assert first_app.status_code == 200
    second_app = mod_client.post(
        f"/api/moderation/queue/{parent_id}/resolve",
        json={"action": "approve"},
        headers={"x-csrf-token": m_csrf},
    )
    assert second_app.status_code == 409

    # Moderator deletes parent that has an active child reply -> redacts parent, preserves child
    first_del = mod_client.post(
        f"/api/moderation/queue/{parent_id}/resolve",
        json={"action": "delete"},
        headers={"x-csrf-token": m_csrf},
    )
    assert first_del.status_code == 200
    second_del = mod_client.post(
        f"/api/moderation/queue/{parent_id}/resolve",
        json={"action": "delete"},
        headers={"x-csrf-token": m_csrf},
    )
    assert second_del.status_code == 409

    thread_items = stu_client.get(f"/api/notes/{note_id}/comments").json()["comments"]
    by_id = {c["id"]: c for c in thread_items}
    assert by_id[parent_id]["content"] == "[Deleted]"
    assert child_id in by_id

    # '[deleted]' author is never sent notifications when its reported comment is resolved
    repos = get_repositories()
    deleted_author_comment = repos.comments.create(
        note_id=note_id,
        user_id="[deleted]",
        content="Orphan anonymized reported comment",
        parent_id=None,
        status="published",
        moderation_reasons=[],
    )
    assert (
        rep_client.post(
            f"/api/comments/{deleted_author_comment['id']}/report",
            json={"reason": "Spam"},
            headers={"x-csrf-token": r_csrf},
        ).status_code
        == 200
    )
    assert (
        mod_client.post(
            f"/api/moderation/queue/{deleted_author_comment['id']}/resolve",
            json={"action": "approve"},
            headers={"x-csrf-token": m_csrf},
        ).status_code
        == 200
    )
    notif_items, _ = repos.notifications.list_for_user("[deleted]")
    assert notif_items == []

    logs = mod_client.get("/api/moderation/audit-log?limit=100").json()["logs"]
    approved_logs = [entry for entry in logs if entry["comment_id"] == parent_id and entry["action"] == "approved"]
    assert len(approved_logs) == 1
    author_notifs, _ = repos.notifications.list_for_user(s_user)
    author_status_notifs = [n for n in author_notifs if n.get("type") == "comment_status"]
    assert len(author_status_notifs) == 2





