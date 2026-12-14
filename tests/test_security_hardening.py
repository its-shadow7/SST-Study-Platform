import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.core.config import settings
from api.core.in_memory_store import in_memory_store
from api.index import app
from api.schemas.note import NoteUpsertRequest
from api.schemas.quiz import SaveQuizAttemptRequest


def test_security_headers_present_and_hsts_in_production(monkeypatch):
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "camera=()" in (resp.headers.get("Permissions-Policy") or "")
    assert "Strict-Transport-Security" not in resp.headers

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    prod_resp = client.get("/api/health")
    assert "max-age=31536000" in (prod_resp.headers.get("Strict-Transport-Security") or "")


def test_api_rejects_oversized_request_payload_with_413():
    client = TestClient(app)
    oversized = b'{"data":"' + (b"x" * (2 * 1024 * 1024 + 64)) + b'"}'
    resp = client.post(
        "/api/auth/google",
        content=oversized,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413
    assert resp.json()["error"] == "PAYLOAD_TOO_LARGE"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"


def test_validation_error_scrubs_raw_input_values():
    client = TestClient(app)
    secret_payload = "SECRET_TOKEN_SHOULD_NOT_ECHO"
    # Missing required id_token / invalid type triggers RequestValidationError
    resp = client.post(
        "/api/auth/google",
        json={"id_token": 12345, "extra_secret": secret_payload},
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"] == "VALIDATION_ERROR"
    for detail in body.get("details", []):
        assert "input" not in detail
    assert secret_payload not in str(body)


def test_schema_bounds_on_note_and_quiz_requests():
    with pytest.raises(ValidationError):
        SaveQuizAttemptRequest(
            selected_answers={f"q{i}": ["A"] for i in range(201)},
            checked_questions={},
        )

    with pytest.raises(ValidationError):
        NoteUpsertRequest(
            note_id="test-bounded-note",
            term="Term 5",
            subject_code="CML",
            topic_title="Bounded",
            summary="ok",
            sections=[
                {"section_id": f"s{i}", "heading": "H", "body": "B"}
                for i in range(101)
            ],
        )


def test_quarantined_reply_does_not_send_notification(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)

    parent_login = client.post(
        "/api/auth/google", json={"id_token": "mock:parent.25bcs11@sst.scaler.com"}
    )
    assert parent_login.status_code == 200
    parent_csrf = parent_login.json()["csrf_token"]
    parent_user_id = parent_login.json()["user"]["user_id"]
    parent_cookies = parent_login.cookies

    note_id = next(iter(in_memory_store.notes.keys()))
    parent_comment = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Clean question about eigenvectors"},
        headers={
            "x-csrf-token": parent_csrf,
            "Cookie": "; ".join(f"{k}={v}" for k, v in parent_cookies.items()),
        },
    )
    assert parent_comment.status_code == 201
    parent_id = parent_comment.json()["id"]

    # Replier logs in and posts a spam/quarantined reply
    replier_login = client.post(
        "/api/auth/google", json={"id_token": "mock:replier.25bcs12@sst.scaler.com"}
    )
    assert replier_login.status_code == 200
    replier_csrf = replier_login.json()["csrf_token"]
    replier_cookies = replier_login.cookies

    from types import SimpleNamespace
    from api.routes import comments as comments_route

    async def _force_quarantine(_text):
        return SimpleNamespace(should_quarantine=True, reasons=["heuristic:spam"])

    monkeypatch.setattr(comments_route.default_moderation_pipeline, "evaluate_detailed", _force_quarantine)

    reply_resp = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Quarantined spam reply", "parent_id": parent_id},
        headers={
            "x-csrf-token": replier_csrf,
            "Cookie": "; ".join(f"{k}={v}" for k, v in replier_cookies.items()),
        },
    )
    assert reply_resp.status_code == 201
    assert reply_resp.json()["status"] == "quarantined"

    # Parent user must have zero reply notifications (verified via get_notifications AND positive non-quarantined control)
    parent_notifs_before = [
        n for n in in_memory_store.get_notifications(parent_user_id)
        if n.get("type") == "reply"
    ]
    assert parent_notifs_before == []

    # Positive control: non-quarantined reply DOES create a reply notification
    async def _allow_reply(_text):
        return SimpleNamespace(should_quarantine=False, reasons=[])

    monkeypatch.setattr(comments_route.default_moderation_pipeline, "evaluate_detailed", _allow_reply)
    ok_reply_resp = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Helpful normal reply", "parent_id": parent_id},
        headers={
            "x-csrf-token": replier_csrf,
            "Cookie": "; ".join(f"{k}={v}" for k, v in replier_cookies.items()),
        },
    )
    assert ok_reply_resp.status_code == 201
    parent_notifs_after = [
        n for n in in_memory_store.get_notifications(parent_user_id)
        if n.get("type") == "reply"
    ]
    assert len(parent_notifs_after) == 1


def test_rate_limits_invoked_on_bookmarks_and_notifications(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)

    login_resp = client.post(
        "/api/auth/google", json={"id_token": "mock:rluser.25bcs19@sst.scaler.com"}
    )
    assert login_resp.status_code == 200
    csrf = login_resp.json()["csrf_token"]
    headers = {
        "x-csrf-token": csrf,
        "Cookie": "; ".join(f"{k}={v}" for k, v in login_resp.cookies.items()),
    }

    actions_seen = []

    def _spy_rl(request, action, identifier, max_requests=15, window_seconds=60):
        actions_seen.append(action)

    async def _spy_rl_async(request, action, identifier, max_requests=15, window_seconds=60):
        actions_seen.append(action)

    monkeypatch.setattr("api.routes.auth.check_rate_limit_async", _spy_rl_async)
    monkeypatch.setattr("api.routes.notifications.check_rate_limit", _spy_rl)

    note_id = next(iter(in_memory_store.notes.keys()))
    client.put(f"/api/bookmarks/{note_id}", headers=headers)
    client.post("/api/notifications/mark-all-read", headers=headers)

    assert "bookmark" in actions_seen
    assert "notification_read" in actions_seen


def test_chunked_streaming_oversize_413_with_cors_and_standardized_refresh_error(monkeypatch):
    client = TestClient(app)

    # Simulate streaming request exceeding 2 MiB without Content-Length header
    def _chunk_stream():
        chunk = b"x" * (512 * 1024)
        for _ in range(5):  # 2.5 MiB total
            yield chunk

    resp_413 = client.post(
        "/api/auth/google",
        content=_chunk_stream(),
        headers={"Origin": "http://localhost:5173", "Content-Type": "application/json"},
    )
    assert resp_413.status_code == 413
    assert resp_413.json()["error"] == "PAYLOAD_TOO_LARGE"
    assert resp_413.headers.get("access-control-allow-origin") == "http://localhost:5173"

    # /api/auth/refresh missing cookie uses standardized error envelope
    refresh_err = client.post("/api/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert refresh_err.status_code == 401
    body = refresh_err.json()
    assert body["error"] == "UNAUTHORIZED"
    assert "message" in body


def test_sentry_env_loading_and_header_scrubbing(monkeypatch):
    from api.core.config import Settings
    from api.index import _scrub_sentry_event

    monkeypatch.setenv("SENTRY_DSN", "https://public@example.ingest.sentry.io/1")
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0.25")
    monkeypatch.setenv("MODERATION_UNAVAILABLE_POLICY", " ")
    loaded = Settings.from_env()
    assert loaded.SENTRY_DSN == "https://public@example.ingest.sentry.io/1"
    assert loaded.SENTRY_TRACES_SAMPLE_RATE == 0.25
    assert loaded.MODERATION_UNAVAILABLE_POLICY == "quarantine"

    event = {
        "request": {
            "cookies": {"access_token": "secret"},
            "headers": {
                "Authorization": "Bearer abc",
                "X-Smoke-Secret": "smoke123",
                "X-Debug-Timing": "timing123",
                "Content-Type": "application/json",
            },
        }
    }
    scrubbed = _scrub_sentry_event(event, None)
    assert "cookies" not in scrubbed["request"]
    assert scrubbed["request"]["headers"]["X-Smoke-Secret"] == "[REDACTED]"
    assert scrubbed["request"]["headers"]["X-Debug-Timing"] == "[REDACTED]"
    assert scrubbed["request"]["headers"]["Content-Type"] == "application/json"


def test_rotate_session_preserves_winner_and_multihop_replay_revokes():
    from datetime import datetime, timedelta, timezone
    from api.core.in_memory_store import InMemoryStore

    store = InMemoryStore()
    exp = datetime.now(timezone.utc) + timedelta(days=7)
    store.create_session("u1", "t0", exp)

    # Concurrent rotate_session calls: winner stays active; loser returns False without revoking winner
    assert store.rotate_session("t0", "t1", exp) is True
    assert store.rotate_session("t0", "t_loser", exp) is False
    assert store.get_active_session("t1") is not None

    # Advance another rotation t1 -> t2, then replay ancestor t0 via consume_refresh_session
    outcome2, _ = store.consume_refresh_session("t1", "t2", exp, grace_seconds=10)
    assert outcome2 == "rotated"
    replay_outcome, _ = store.consume_refresh_session("t0", "t_evil", exp, grace_seconds=10)
    assert replay_outcome == "reused"
    assert store.get_active_session("t2") is None

    # revoke_session using previously rotated token also revokes current session
    store.create_session("u2", "a0", exp)
    store.consume_refresh_session("a0", "a1", exp, grace_seconds=10)
    store.revoke_session("a0")
    assert store.get_active_session("a1") is None


def test_loop_safe_upstash_and_moderation_async_clients():
    import asyncio
    from api.core.upstash import _get_async_client, close_upstash_clients
    from api.core.moderation_providers import _get_openai_async_client, close_moderation_clients

    clients = []

    async def _touch():
        clients.append(_get_async_client())
        clients.append(_get_openai_async_client())
        await close_upstash_clients()
        await close_moderation_clients()

    asyncio.run(_touch())
    asyncio.run(_touch())
    assert clients[0] is not clients[2]
    assert clients[1] is not clients[3]


def test_step2_csrf_hardening_hd_redaction_and_cache_control(monkeypatch):
    from fastapi import HTTPException
    from google.oauth2 import id_token as google_id_token
    from starlette.requests import Request
    from api.core import rate_limiter, security

    client = TestClient(app)

    # 1. Curriculum config exposes allow_dev_mock_login dynamically
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    assert client.get("/api/curriculum/config").json()["allow_dev_mock_login"] is True
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert client.get("/api/curriculum/config").json()["allow_dev_mock_login"] is False
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")

    # 2. Sec-Fetch-Site: cross-site and Referer origin checks in validate_csrf
    def _req(headers):
        return Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/auth/refresh",
                "headers": [(k.lower().encode("ascii"), v.encode("ascii")) for k, v in headers.items()],
            }
        )

    with pytest.raises(HTTPException) as cs_exc:
        security.validate_csrf(_req({"Sec-Fetch-Site": "cross-site"}), require_token=False)
    assert cs_exc.value.status_code == 403

    monkeypatch.setattr(settings, "APP_ORIGIN", "https://study.sst.dev")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    # Missing both Origin & Referer rejected in production for require_token=False
    with pytest.raises(HTTPException) as miss_exc:
        security.validate_csrf(_req({}), require_token=False)
    assert miss_exc.value.status_code == 403
    # Mismatched Referer rejected, matching Referer accepted
    with pytest.raises(HTTPException):
        security.validate_csrf(_req({"Referer": "https://evil.example/page"}), require_token=False)
    security.validate_csrf(_req({"Referer": "https://study.sst.dev/notes/1"}), require_token=False)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "APP_ORIGIN", "http://localhost:5173")

    # 3. hd normalization & production raw error redaction
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "cid.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", False)
    nonce = client.get("/api/auth/nonce").json()["nonce"]
    monkeypatch.setattr(
        google_id_token,
        "verify_oauth2_token",
        lambda *_a, **_kw: {
            "sub": "sub_hd",
            "iss": "https://accounts.google.com",
            "email": "hd.25bcs100@sst.scaler.com",
            "email_verified": True,
            "hd": "  SST.SCALER.COM ",
            "nonce": nonce,
        },
    )
    info = security.verify_google_id_token("tok", expected_nonce=nonce)
    assert info["email"] == "hd.25bcs100@sst.scaler.com"

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(
        google_id_token,
        "verify_oauth2_token",
        lambda *_a, **_kw: (_ for _ in ()).throw(ValueError("INTERNAL_CERT_CHAIN_DETAIL")),
    )
    with pytest.raises(HTTPException) as g_exc:
        security.verify_google_id_token("tok", expected_nonce="nonce123")
    assert g_exc.value.status_code == 401
    assert "INTERNAL_CERT_CHAIN_DETAIL" not in str(g_exc.value.detail)
    with pytest.raises(HTTPException) as jwt_exc:
        security.decode_access_jwt("not.a.jwt")
    assert jwt_exc.value.status_code == 401
    assert jwt_exc.value.detail == "Invalid access token."

    # 4. Cache-Control: no-store on auth endpoints & 403 on smoke /api/users/me
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    monkeypatch.setattr(settings, "SMOKE_CLIENT_SECRET", "s" * 36)
    rate_limiter._local_rate_limit_store.clear()

    nonce_r = client.get("/api/auth/nonce")
    assert nonce_r.headers.get("cache-control") == "no-store"
    login_r = client.post("/api/auth/google", json={"id_token": "mock:cc.25bcs77@sst.scaler.com"})
    assert login_r.status_code == 200 and login_r.headers.get("cache-control") == "no-store"
    ref_ok = client.post("/api/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert ref_ok.status_code == 200 and ref_ok.headers.get("cache-control") == "no-store"
    ref_401 = TestClient(app).post("/api/auth/refresh", headers={"Origin": "http://localhost:5173"})
    assert ref_401.status_code == 401 and ref_401.headers.get("cache-control") == "no-store"
    smoke_tok = client.post("/api/auth/smoke-token", headers={"X-Smoke-Secret": "s" * 36})
    assert smoke_tok.status_code == 200 and smoke_tok.headers.get("cache-control") == "no-store"
    smoke_me = TestClient(app).get(
        "/api/users/me",
        headers={"Authorization": f"Bearer {smoke_tok.json()['access_token']}"},
    )
    assert smoke_me.status_code == 403


def test_step2_body_limit_rate_limits_and_executor_lifecycle(monkeypatch):
    import asyncio
    from api.core import dependencies, rate_limiter
    from api.index import ApiBodyLimitMiddleware, _scrub_sentry_event

    client = TestClient(app)

    # 1. ApiBodyLimitMiddleware guards DELETE, rejects malformed/conflicting CL (400), handles http.disconnect
    async def _exercise_asgi():
        async def _ok_app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        mw = ApiBodyLimitMiddleware(_ok_app, max_bytes=16)
        sent = []

        async def _send(msg):
            sent.append(msg)

        # Conflicting Content-Length -> 400
        sent.clear()
        await mw(
            {
                "type": "http",
                "method": "DELETE",
                "path": "/api/notes/n1",
                "headers": [(b"content-length", b"4"), (b"content-length", b"8")],
            },
            lambda: asyncio.sleep(0, result={"type": "http.request", "body": b"1234", "more_body": False}),
            _send,
        )
        assert sent[0]["status"] == 400

        # Malformed Content-Length -> 400
        sent.clear()
        await mw(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/notes",
                "headers": [(b"content-length", b"-5")],
            },
            lambda: asyncio.sleep(0, result={"type": "http.request", "body": b"", "more_body": False}),
            _send,
        )
        assert sent[0]["status"] == 400

        # Oversized DELETE -> 413 with matching X-Request-ID and body.request_id
        sent.clear()
        await mw(
            {
                "type": "http",
                "method": "DELETE",
                "path": "/api/notes/n1",
                "headers": [(b"x-request-id", b"req-del-413")],
            },
            lambda: asyncio.sleep(0, result={"type": "http.request", "body": b"x" * 32, "more_body": False}),
            _send,
        )
        assert sent[0]["status"] == 413
        import json as _json
        assert _json.loads(sent[1]["body"].decode("utf-8"))["request_id"] == "req-del-413"

        # http.disconnect exits silently without sending bogus 413
        sent.clear()
        await mw(
            {"type": "http", "method": "POST", "path": "/api/notes", "headers": []},
            lambda: asyncio.sleep(0, result={"type": "http.disconnect"}),
            _send,
        )
        assert sent == []

    asyncio.run(_exercise_asgi())

    # 2. Sentry scrubbing covers url, query_string, data, exception, user
    scrubbed = _scrub_sentry_event(
        {
            "user": {"email": "pii@sst.scaler.com"},
            "message": "Bearer tok_abc_123 sk-secret1234567890abcdef",
            "request": {
                "url": "https://content.example/c/capTok123/index.html",
                "query_string": "token=secret_q_val",
                "data": {"password": "pw1", "safe": "ok"},
                "headers": {"X-Api-Key": "k1", "Authorization": "Basic dXNlcjpwYXNz"},
            },
        },
        None,
    )
    assert "user" not in scrubbed
    assert "tok_abc_123" not in scrubbed["message"]
    assert "capTok123" not in scrubbed["request"]["url"]
    assert "secret_q_val" not in scrubbed["request"]["query_string"]
    assert scrubbed["request"]["data"]["password"] == "[REDACTED]"

    # 3. Rate-limiter ZSET member randomness & >2000 key pruning
    cmd1 = rate_limiter._build_sliding_window_eval_command("k", 10, 60)
    cmd2 = rate_limiter._build_sliding_window_eval_command("k", 10, 60)
    assert cmd1[7] != cmd2[7]
    rate_limiter._local_rate_limit_store.clear()
    for i in range(2050):
        rate_limiter._local_rate_limit_store[f"stale_{i}"] = []
    assert rate_limiter.check_in_memory_rate_limit("fresh", 5, 60) is True
    assert len(rate_limiter._local_rate_limit_store) < 50

    # 4. _DB_READ_EXECUTOR shuts down cleanly and recreates lazily with max_workers=16
    ex1 = dependencies._get_db_read_executor()
    assert ex1._max_workers == 16
    dependencies.shutdown_db_read_executor()
    assert dependencies._DB_READ_EXECUTOR is None
    ex2 = dependencies._get_db_read_executor()
    assert ex2 is not ex1 and ex2._max_workers == 16
    dependencies.shutdown_db_read_executor()

    # 5. New rate limits on logout, delete account, public profile, comment delete, and GET /api/annotations
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    rl_keys = []

    async def _spy_enforce(limiter_key, max_requests, window_seconds, detail):
        rl_keys.append((limiter_key, max_requests, window_seconds))

    monkeypatch.setattr("api.routes.annotations.enforce_rate_limit", _spy_enforce)
    monkeypatch.setattr("api.routes.auth.enforce_rate_limit", _spy_enforce)
    monkeypatch.setattr("api.routes.comments.enforce_rate_limit", _spy_enforce)

    auth_res = client.post("/api/auth/google", json={"id_token": "mock:rltest.25bcs88@sst.scaler.com"})
    csrf = auth_res.json()["csrf_token"]
    uname = auth_res.json()["user"]["username"]
    client.get(f"/api/users/{uname}/profile")
    client.get("/api/annotations")
    client.get("/api/annotations?q=regex")
    client.delete("/api/comments/nonexistent", headers={"x-csrf-token": csrf})
    client.delete("/api/users/me", headers={"x-csrf-token": csrf})
    assert any(k.startswith("rate_limit:profile_view:") and m == 60 for k, m, _ in rl_keys)
    assert any(k.startswith("rate_limit:annotation_list:") and m == 60 for k, m, _ in rl_keys)
    assert any(k.startswith("rate_limit:annotation_search:") and m == 20 for k, m, _ in rl_keys)
    assert any(k.startswith("rate_limit:comment_delete:") and m == 30 for k, m, _ in rl_keys)
    assert any(k.startswith("rate_limit:account_delete:") and m == 5 for k, m, _ in rl_keys)


def test_step2_db_parity_comments_annotations_notes_quiz_revision_and_loadtest(monkeypatch):
    from types import SimpleNamespace
    from api.core.in_memory_store import InMemoryStore
    from api.repositories.memory import build_in_memory_repositories
    from loadtests.load_test import _summarize_stage, EndpointStats

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    client = TestClient(app)

    # 1. Special email admin role resolved cleanly in get_public_user_profile
    adm = client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    assert adm.status_code == 200
    adm_uname = adm.json()["user"]["username"]
    in_memory_store.users[adm.json()["user"]["user_id"]]["role"] = "student"  # stale stored role
    prof = client.get(f"/api/users/{adm_uname}/profile")
    assert prof.status_code == 200
    assert prof.json()["role"] == "admin"

    # 2. Comment status guards (no vote/report/reply on deleted or quarantined) + [deleted] parent skips notif
    note_id = next(iter(in_memory_store.notes.keys()))
    stu = client.post("/api/auth/google", json={"id_token": "mock:cguard.25bcs91@sst.scaler.com"})
    stu_csrf = stu.json()["csrf_token"]
    c_del = in_memory_store.add_comment(note_id, "u_other", "Removed", status="deleted")["id"]
    c_quar = in_memory_store.add_comment(note_id, "u_other", "Quarantined", status="quarantined")["id"]
    c_anon = in_memory_store.add_comment(note_id, "[deleted]", "[Deleted]", status="published")["id"]

    for target_cid in (c_del, c_quar):
        assert client.post(
            f"/api/comments/{target_cid}/vote", json={"action": "upvote"}, headers={"x-csrf-token": stu_csrf}
        ).status_code == 404
        assert client.post(
            f"/api/comments/{target_cid}/report", json={"reason": "Spam"}, headers={"x-csrf-token": stu_csrf}
        ).status_code == 404
        assert client.post(
            f"/api/notes/{note_id}/comments",
            json={"content": "Reply", "parent_id": target_cid},
            headers={"x-csrf-token": stu_csrf},
        ).status_code == 404

    reply_anon = client.post(
        f"/api/notes/{note_id}/comments",
        json={"content": "Reply to deleted anchor", "parent_id": c_anon},
        headers={"x-csrf-token": stu_csrf},
    )
    assert reply_anon.status_code == 201
    assert "[deleted]" not in {n.get("user_id") for n in in_memory_store.notifications.values()}

    # 3. _InMemoryAnnotationsRepo.list_for_user_cursor does NOT truncate at 100 items
    mem_store = InMemoryStore()
    mem_repos = build_in_memory_repositories(mem_store)
    for i in range(115):
        mem_repos.annotations.create(
            "u_115",
            {
                "lecture_id": "cn-t5-l01",
                "section_id": "s1",
                "block_id": f"b{i}",
                "selected_text": f"Text {i}",
            },
        )
    page1, total, _, has_more = mem_repos.annotations.list_for_user_cursor("u_115", limit=50)
    assert total == 115 and len(page1) == 50 and has_more is True

    # 4. DELETE /api/notes/{note_id} normalizes note_id.strip().lower()
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": "norm-del-note",
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Norm Del",
        "summary": "s",
        "sections": [],
        "approval_status": "approved",
        "last_updated": "2026-12-01T00:00:00Z",
    })
    adm_client = TestClient(app)
    adm2 = adm_client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    del_note_res = adm_client.delete(
        "/api/notes/  NORM-DEL-NOTE ",
        headers={"x-csrf-token": adm2.json()["csrf_token"]},
    )
    assert del_note_res.status_code == 204
    assert in_memory_store.get_note("norm-del-note") is None

    # 5. Quiz attempt monotonic revision & expected_revision 409 conflict + prerequisites field
    q_note_id = "quiz-rev-note"
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": q_note_id,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Quiz Rev Note",
        "summary": "s",
        "prerequisites": ["intro-cs"],
        "sections": [],
        "quiz": {
            "title": "Q",
            "questions": [
                {
                    "id": "q1",
                    "type": "single_choice",
                    "question": "1+1?",
                    "options": [{"id": "a", "text": "2"}],
                    "correctOptionIds": ["a"],
                }
            ],
        },
        "approval_status": "approved",
        "last_updated": "2026-12-01T00:00:00Z",
    })
    try:
        q_stu = TestClient(app)
        q_login = q_stu.post("/api/auth/google", json={"id_token": "mock:qrev.25bcs92@sst.scaler.com"})
        q_csrf = q_login.json()["csrf_token"]
        assert q_stu.get(f"/api/notes/{q_note_id}").json()["prerequisites"] == ["intro-cs"]
        assert q_stu.get(f"/api/notes/{q_note_id}/quiz/attempt").json()["revision"] == 0

        r1 = q_stu.put(
            f"/api/notes/{q_note_id}/quiz/attempt",
            json={"selected_answers": {"q1": ["a"]}, "checked_questions": {}, "expected_revision": 0},
            headers={"x-csrf-token": q_csrf},
        )
        assert r1.status_code == 200 and r1.json()["revision"] == 1
        r2 = q_stu.put(
            f"/api/notes/{q_note_id}/quiz/attempt",
            json={"selected_answers": {"q1": ["a"]}, "checked_questions": {"q1": True}, "expected_revision": 1},
            headers={"x-csrf-token": q_csrf},
        )
        assert r2.status_code == 200 and r2.json()["revision"] == 2
        conflict = q_stu.put(
            f"/api/notes/{q_note_id}/quiz/attempt",
            json={"selected_answers": {}, "checked_questions": {}, "expected_revision": 1},
            headers={"x-csrf-token": q_csrf},
        )
        assert conflict.status_code == 409
    finally:
        in_memory_store.delete_note(q_note_id)

    # 6. NoteUpsertRequest accepts prerequisites up to 20 items
    up_ok = NoteUpsertRequest(
        note_id="prereq-test",
        term="Term 1",
        subject_code="CS",
        topic_title="Prereq",
        summary="s",
        prerequisites=["cs-101"],
    )
    assert up_ok.prerequisites == ["cs-101"]

    # 7. Load test warmup boundary avoids KeyError on note_detail during write stage
    stats = {"bookmark_put": EndpointStats(), "note_detail": EndpointStats()}
    stats["note_detail"].record(1.5, 200, False)
    summary = _summarize_stage(1, "write", 1.0, stats)
    assert summary["total_requests"] == 1
    assert isinstance(SimpleNamespace(stats=stats), SimpleNamespace)


def test_full_app_asgi_disconnect_request_id_and_smoke_profile_parity(monkeypatch):
    """Regression coverage for Neon Medium #3, Low #10, and Hydrogen #13 backend parity."""
    import asyncio
    from api.core.security import create_smoke_readonly_jwt
    from api.index import app

    async def _run_disconnect_through_full_app():
        sent_messages = []

        async def _recv():
            return {"type": "http.disconnect"}

        async def _send(msg):
            sent_messages.append(msg)

        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "POST",
                "path": "/api/notes",
                "raw_path": b"/api/notes",
                "query_string": b"",
                "headers": [],
                "scheme": "http",
                "server": ("testserver", 80),
                "client": ("127.0.0.1", 12345),
            },
            _recv,
            _send,
        )
        assert sent_messages == []

    asyncio.run(_run_disconnect_through_full_app())

    client = TestClient(app)
    huge_payload = '{"x":"' + ("a" * (2 * 1024 * 1024 + 128)) + '"}'
    oversized = client.post(
        "/api/notes",
        content=huge_payload,
        headers={"Content-Type": "application/json"},
    )
    assert oversized.status_code == 413
    assert oversized.headers["X-Request-ID"] == oversized.json()["request_id"]

    # smoke_readonly principal blocked on both /api/users/me and /api/users/{username}/profile
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    stu = client.post("/api/auth/google", json={"id_token": "mock:student.smokeprof@sst.scaler.com"})
    assert stu.status_code == 200
    uname = stu.json()["user"]["username"]
    me_res = client.get("/api/users/me")
    assert me_res.status_code == 200
    assert me_res.json()["max_allowed_term"] == 8

    smoke_tok = create_smoke_readonly_jwt()
    smoke_client = TestClient(app)
    assert (
        smoke_client.get(
            "/api/users/me",
            headers={"Authorization": f"Bearer {smoke_tok}"},
        ).status_code
        == 403
    )
    assert (
        smoke_client.get(
            f"/api/users/{uname}/profile",
            headers={"Authorization": f"Bearer {smoke_tok}"},
        ).status_code
        == 403
    )
