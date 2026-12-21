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


def test_disabled_account_blocked_on_login_and_role_profile_validation_guards(monkeypatch):
    """Regression coverage for disabled account reactivation, note_id validation, active_term cap, and live special role."""
    from unittest.mock import MagicMock
    from api.core.config import Settings
    from api.repositories.mongo.users import _MongoUsersRepo

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    monkeypatch.setattr(settings, "SPECIAL_EMAILS", "live-admin@example.invalid")
    client = TestClient(app)

    # 1. Disabled account cannot reactivate via POST /api/auth/google (403)
    stu_email = "disabled.25bcs701@sst.scaler.com"
    login_ok = client.post("/api/auth/google", json={"id_token": f"mock:{stu_email}"})
    assert login_ok.status_code == 200
    uid = login_ok.json()["user"]["user_id"]
    csrf = login_ok.json()["csrf_token"]
    in_memory_store.users[uid]["status"] = "disabled"

    login_blocked = TestClient(app).post("/api/auth/google", json={"id_token": f"mock:{stu_email}"})
    assert login_blocked.status_code == 403
    assert in_memory_store.users[uid]["status"] == "disabled"

    # Re-enable briefly to verify active_term cap on PATCH /api/users/me
    in_memory_store.users[uid]["status"] = "active"
    max_term = login_ok.json()["user"]["max_allowed_term"]
    assert max_term < settings.TOTAL_TERMS
    term_bad = client.patch(
        "/api/users/me",
        json={"active_term": settings.TOTAL_TERMS},
        headers={"x-csrf-token": csrf},
    )
    assert term_bad.status_code == 400

    # 2. Sec-Fetch-Site: cross-site blocked on POST /api/auth/google
    cs_login = TestClient(app).post(
        "/api/auth/google",
        json={"id_token": "mock:cs.25bcs702@sst.scaler.com"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert cs_login.status_code == 403

    # 3. PUT /api/notes/bad.id returns 422 without persisting corrupt note
    adm_client = TestClient(app)
    adm_res = adm_client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    if adm_res.status_code == 403:
        monkeypatch.setattr(settings, "SPECIAL_EMAILS", "special-admin@example.invalid")
        adm_res = adm_client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    assert adm_res.status_code == 200
    adm_csrf = adm_res.json()["csrf_token"]
    bad_put = adm_client.put(
        "/api/notes/bad.id_here",
        json={
            "note_id": "valid-body-id",
            "term": "Term 1",
            "subject_code": "CS",
            "topic_title": "Bad Path ID",
            "summary": "Should reject",
        },
        headers={"x-csrf-token": adm_csrf},
    )
    assert bad_put.status_code == 422
    assert in_memory_store.get_note("bad.id_here") is None

    # 4. Removing email from SPECIAL_EMAILS drops admin badge even if stale is_special=True remains in DB
    adm_uid = adm_res.json()["user"]["user_id"]
    adm_uname = adm_res.json()["user"]["username"]
    in_memory_store.users[adm_uid]["role"] = "student"
    in_memory_store.users[adm_uid]["is_special"] = True
    monkeypatch.setattr(settings, "SPECIAL_EMAILS", "")
    prof_after = client.get(f"/api/users/{adm_uname}/profile")
    assert prof_after.status_code == 200
    assert prof_after.json()["role"] == "student"

    # 5. Mongo upsert_on_login persists role="admin" on insert for special emails and blocks disabled users
    fake_col = MagicMock()
    fake_col.find_one.side_effect = [
        None,  # lookup by google_sub_id
        None,  # _unique_username availability check
        {"_id": "u_adm", "google_sub_id": "s_adm", "email": "a@x.com", "role": "admin", "status": "active"},
    ]
    fake_db = MagicMock()
    fake_db.__getitem__.return_value = fake_col
    m_repo = _MongoUsersRepo(fake_db)
    inserted = m_repo.upsert_on_login("s_adm", "a@x.com", "Admin", None, {}, is_special=True)
    assert inserted["role"] == "admin"
    assert fake_col.update_one.call_args[0][1]["$setOnInsert"]["role"] == "admin"

    fake_col.find_one.side_effect = [{"_id": "u_dis", "status": "disabled"}]
    with pytest.raises(PermissionError):
        m_repo.upsert_on_login("s_dis", "d@x.com", "Dis", None, {}, is_special=False)

    # 6. Production config rejects path in APP_ORIGIN, equal normalized :443 origins, and weak smoke/timing secrets
    bad_cfg = Settings(
        ENVIRONMENT="production",
        APP_ORIGIN="https://app.example/login",
        CONTENT_ORIGIN="https://app.example:443",
        SMOKE_CLIENT_SECRET="short",
        SERVER_TIMING_DEBUG_TOKEN="tiny",
        UPSTASH_REDIS_REST_URL="http://insecure.upstash.io",
        UPSTASH_REDIS_REST_TOKEN="tok",
        OPENAI_MODERATION_ENABLED=True,
        OPENAI_API_KEY="",
    )
    errs = " | ".join(bad_cfg.validate_production_invariants())
    assert "APP_ORIGIN" in errs
    assert "UPSTASH_REDIS_REST_URL" in errs
    assert "OPENAI_API_KEY" in errs
    assert "SMOKE_CLIENT_SECRET" in errs
    assert "SERVER_TIMING_DEBUG_TOKEN" in errs


def test_transaction_fallback_strict_csrf_epoch_and_sentry_invariant(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    from fastapi import HTTPException
    from pymongo.errors import ConfigurationError, OperationFailure
    from starlette.requests import Request
    from api.core import security
    from api.core.config import Settings
    from api.repositories.mongo.annotations import _MongoAnnotationsRepo
    from api.repositories.mongo.common import is_transactions_unsupported_error
    from api.repositories.mongo.community import _MongoCommentsRepo
    from api.repositories.mongo.users import _MongoUsersRepo

    # 1. is_transactions_unsupported_error accepts ONLY explicit unsupported errors
    assert is_transactions_unsupported_error(
        ConfigurationError("Sessions are not supported by this MongoDB deployment")
    ) is True
    assert is_transactions_unsupported_error(
        OperationFailure("Transaction numbers are only allowed on a replica set member or mongos", code=20)
    ) is True
    assert is_transactions_unsupported_error(ConfigurationError("no sessions")) is False
    assert is_transactions_unsupported_error(
        OperationFailure("Transaction 42 aborted (WriteConflict)", code=112)
    ) is False
    assert is_transactions_unsupported_error(
        OperationFailure("TransactionExceededLifetimeLimitSeconds", code=290)
    ) is False
    assert is_transactions_unsupported_error(OperationFailure("generic atlas error", code=263)) is False

    # All multi-document / check-then-write paths fail closed on standalone code=20
    # AND re-raise WriteConflict / TransactionExceededLifetimeLimitSeconds unmodified.
    standalone_err = OperationFailure(
        "Transaction numbers are only allowed on a replica set member or mongos", code=20
    )
    sess_cm = MagicMock()
    sess_cm.__enter__.return_value.with_transaction.side_effect = standalone_err
    standalone_db = MagicMock()
    standalone_db.client.start_session.return_value = sess_cm
    standalone_col = MagicMock()
    standalone_db.__getitem__.return_value = standalone_col

    with pytest.raises(RuntimeError, match="replica set"):
        _MongoUsersRepo(standalone_db).consume_refresh_session(
            "h0", "h1", datetime.now(timezone.utc) + timedelta(days=1)
        )
    with pytest.raises(RuntimeError, match="replica set"):
        _MongoCommentsRepo(standalone_db).delete("c1", "u1")
    with pytest.raises(RuntimeError, match="replica set"):
        _MongoCommentsRepo(standalone_db).resolve_moderation("c1", "delete")
    with pytest.raises(RuntimeError, match="replica set"):
        _MongoAnnotationsRepo(standalone_db)._run_in_transaction(lambda _s: None)
    standalone_col.find_one_and_update.assert_not_called()
    standalone_col.delete_one.assert_not_called()

    # resolve_moderation("approve") is single-doc atomic CAS and never starts a session
    approve_col = MagicMock()
    approve_col.find_one_and_update.return_value = {"_id": "c1", "status": "published"}
    approve_db = MagicMock()
    approve_db.__getitem__.return_value = approve_col
    approved = _MongoCommentsRepo(approve_db).resolve_moderation("c1", "approve")
    assert approved is not None and approved["status"] == "published"
    approve_db.client.start_session.assert_not_called()

    # Re-raises WriteConflict / expiration instead of swallowing or falling back
    for bad_exc in (
        OperationFailure("Transaction 42 aborted (WriteConflict)", code=112),
        OperationFailure("TransactionExceededLifetimeLimitSeconds", code=290),
    ):
        err_cm = MagicMock()
        err_cm.__enter__.return_value.with_transaction.side_effect = bad_exc
        fake_db = MagicMock()
        fake_db.client.start_session.return_value = err_cm

        with pytest.raises(OperationFailure):
            _MongoCommentsRepo(fake_db).resolve_moderation("c1", "delete")
        with pytest.raises(OperationFailure):
            _MongoCommentsRepo(fake_db).delete("c1", "u1")
        with pytest.raises(OperationFailure):
            _MongoUsersRepo(fake_db).consume_refresh_session(
                "h0", "h1", datetime.now(timezone.utc) + timedelta(days=1)
            )

    # 2. Upstash CSRF epoch encoding avoids collision on subs ending in `:<digits>`
    redis_kv = {}

    def _fake_upstash(cmd):
        op = cmd[0]
        if op == "GET":
            return redis_kv.get(cmd[1])
        if op == "SET":
            redis_kv[cmd[1]] = cmd[2]
            return "OK"
        if op == "INCR":
            val = int(redis_kv.get(cmd[1], "0")) + 1
            redis_kv[cmd[1]] = str(val)
            return val
        if op == "EXPIRE":
            return 1
        return None

    monkeypatch.setattr(security, "_resolve_csrf_backend", lambda: "upstash")
    monkeypatch.setattr(security, "is_upstash_configured", lambda: True)
    monkeypatch.setattr(security, "_get_csrf_mongo_db", lambda: None)
    monkeypatch.setattr(security, "_csrf_upstash_cmd", _fake_upstash)

    colon_sub = "dev:12345"
    other_sub = "other_user"
    tok_old = security.generate_csrf_token(colon_sub)
    tok_other = security.generate_csrf_token(other_sub)
    assert redis_kv[f"csrf:{tok_old}"] == "dev:12345"

    def _csrf_req(tok: str) -> Request:
        return Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/bookmarks/n1",
                "headers": [(b"x-csrf-token", tok.encode("ascii"))],
            }
        )

    security.validate_csrf(_csrf_req(tok_old), expected_sub=colon_sub)
    security.revoke_all_csrf_tokens_for_sub(colon_sub)
    with pytest.raises(HTTPException) as rev_exc:
        security.validate_csrf(_csrf_req(tok_old), expected_sub=colon_sub)
    assert rev_exc.value.status_code == 403
    # Unrelated user unaffected
    security.validate_csrf(_csrf_req(tok_other), expected_sub=other_sub)
    # Newly minted token after epoch bump uses e1|dev:12345 and passes
    tok_new = security.generate_csrf_token(colon_sub)
    assert redis_kv[f"csrf:{tok_new}"] == "e1|dev:12345"
    security.validate_csrf(_csrf_req(tok_new), expected_sub=colon_sub)

    # 3. Production fails closed if SENTRY_DSN is set without sentry-sdk installed
    sentry_cfg = Settings(
        ENVIRONMENT="production",
        SENTRY_DSN="https://public@example.ingest.sentry.io/1",
    )
    sentry_errs = " | ".join(sentry_cfg.validate_production_invariants())
    assert "sentry-sdk" in sentry_errs
    no_sentry_cfg = Settings(ENVIRONMENT="production", SENTRY_DSN="")
    assert "SENTRY_DSN" not in " | ".join(no_sentry_cfg.validate_production_invariants())


def _make_labeled_op_failure(message: str, code: int, label: str):
    from pymongo.errors import OperationFailure

    return OperationFailure(
        message,
        code=code,
        details={"errmsg": message, "code": code, "errorLabels": [label]},
    )


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        # Genuine unsupported standalone / deployment errors
        (
            __import__("pymongo.errors", fromlist=["OperationFailure"]).OperationFailure(
                "Transaction numbers are only allowed on a replica set member or mongos", code=20
            ),
            True,
        ),
        (
            __import__("pymongo.errors", fromlist=["OperationFailure"]).OperationFailure(
                "Transactions are not supported on this storage engine", code=20
            ),
            True,
        ),
        (
            __import__("pymongo.errors", fromlist=["ConfigurationError"]).ConfigurationError(
                "Sessions are not supported by this MongoDB deployment"
            ),
            True,
        ),
        (
            __import__("pymongo.errors", fromlist=["ConfigurationError"]).ConfigurationError(
                "Transactions are not supported by this deployment"
            ),
            True,
        ),
        # Generic ConfigurationError must NEVER be classified as unsupported transactions
        (
            __import__("pymongo.errors", fromlist=["ConfigurationError"]).ConfigurationError(
                "Invalid connection option"
            ),
            False,
        ),
        (
            __import__("pymongo.errors", fromlist=["ConfigurationError"]).ConfigurationError(
                "Passwords are not supported by MONGODB-X509"
            ),
            False,
        ),
        (
            __import__("pymongo.errors", fromlist=["ConfigurationError"]).ConfigurationError(
                "no sessions"
            ),
            False,
        ),
        # Unrelated code-20 IllegalOperation errors must NEVER match
        (
            __import__("pymongo.errors", fromlist=["OperationFailure"]).OperationFailure(
                "Cannot create collection in admin", code=20
            ),
            False,
        ),
        (
            __import__("pymongo.errors", fromlist=["OperationFailure"]).OperationFailure(
                "IllegalOperation: invalid cursor", code=20
            ),
            False,
        ),
        # Error labels override even code-20 matches
        (
            _make_labeled_op_failure(
                "Transaction numbers are only allowed on a replica set member",
                20,
                "TransientTransactionError",
            ),
            False,
        ),
        (
            _make_labeled_op_failure(
                "Transaction numbers are only allowed on a replica set member",
                20,
                "UnknownTransactionCommitResult",
            ),
            False,
        ),
        # WriteConflict (112) and transaction expiration (290)
        (
            __import__("pymongo.errors", fromlist=["OperationFailure"]).OperationFailure(
                "WriteConflict", code=112
            ),
            False,
        ),
        (
            _make_labeled_op_failure("WriteConflict", 112, "TransientTransactionError"),
            False,
        ),
        (
            __import__("pymongo.errors", fromlist=["OperationFailure"]).OperationFailure(
                "TransactionExceededLifetimeLimitSeconds", code=290
            ),
            False,
        ),
        # Network and server-selection failures
        (
            __import__("pymongo.errors", fromlist=["AutoReconnect"]).AutoReconnect("connection reset"),
            False,
        ),
        (
            __import__("pymongo.errors", fromlist=["ServerSelectionTimeoutError"]).ServerSelectionTimeoutError(
                "timed out"
            ),
            False,
        ),
        (
            __import__("pymongo.errors", fromlist=["NetworkTimeout"]).NetworkTimeout("socket timeout"),
            False,
        ),
        # DuplicateKeyError (WriteError subclass)
        (
            __import__("pymongo.errors", fromlist=["DuplicateKeyError"]).DuplicateKeyError(
                "E11000 duplicate key error", code=11000
            ),
            False,
        ),
        # Ambiguous / auth / unrelated code-263 / unknown exceptions
        (
            __import__("pymongo.errors", fromlist=["OperationFailure"]).OperationFailure(
                "OperationNotSupportedInTransaction", code=263
            ),
            False,
        ),
        (
            __import__("pymongo.errors", fromlist=["OperationFailure"]).OperationFailure(
                "Unauthorized", code=13
            ),
            False,
        ),
        (RuntimeError("boom"), False),
        (ValueError("bad input"), False),
    ],
)
def test_is_transactions_unsupported_error_matrix(exc, expected):
    from unittest.mock import MagicMock
    from api.repositories.mongo.common import is_transactions_unsupported_error
    from scripts.sync_annotation_quotas import sync_annotation_quotas

    assert is_transactions_unsupported_error(exc) is expected

    # Verify sync_annotation_quotas raises RuntimeError ONLY when expected is True
    sess_cm = MagicMock()
    sess_cm.__enter__.return_value.with_transaction.side_effect = exc
    fake_db = MagicMock()
    fake_db.client.start_session.return_value = sess_cm
    annotations_col = MagicMock()
    annotations_col.aggregate.side_effect = [
        [{"_id": "u1", "count": 1}],
        [],
    ]
    collections_col = MagicMock()
    collections_col.aggregate.return_value = []
    quotas_col = MagicMock()
    quotas_col.find.return_value = []

    def _col(name):
        if name == "annotations":
            return annotations_col
        if name == "annotation_collections":
            return collections_col
        return quotas_col

    fake_db.__getitem__.side_effect = _col

    if expected:
        with pytest.raises(RuntimeError, match="replica set"):
            sync_annotation_quotas(fake_db, confirm=True)
    else:
        with pytest.raises(exc.__class__):
            sync_annotation_quotas(fake_db, confirm=True)


def test_mongo_repos_without_start_session_fail_closed_in_production(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock
    from api.core.config import settings
    from api.repositories.mongo.community import _MongoCommentsRepo
    from api.repositories.mongo.users import _MongoUsersRepo

    class _NoClientDB:
        def __init__(self):
            self.cols = {}

        def __getitem__(self, name):
            if name not in self.cols:
                self.cols[name] = MagicMock()
            return self.cols[name]

    db = _NoClientDB()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="production"):
        _MongoUsersRepo(db).consume_refresh_session(
            "h0", "h1", datetime.now(timezone.utc) + timedelta(days=1)
        )
    with pytest.raises(RuntimeError, match="production"):
        _MongoCommentsRepo(db).delete("c1", "u1")
    with pytest.raises(RuntimeError, match="production"):
        _MongoCommentsRepo(db).resolve_moderation("c1", "delete")
    for col in db.cols.values():
        col.find_one.assert_not_called()
        col.find_one_and_update.assert_not_called()
        col.delete_one.assert_not_called()


def test_set_role_demotion_revokes_sessions_and_csrf(monkeypatch):
    from api.core.collections import Collections
    from scripts import set_role

    class _MiniCol:
        def __init__(self, docs):
            self.docs = list(docs)

        def find_one(self, query):
            for doc in self.docs:
                if "$or" in query:
                    if any(
                        all(doc.get(k) == v for k, v in sub.items())
                        for sub in query["$or"]
                    ):
                        return doc
                elif all(doc.get(k) == v for k, v in query.items()):
                    return doc
            return None

        def update_one(self, query, update):
            doc = self.find_one(query)
            if doc is not None:
                doc.update(update.get("$set", {}))
                for k, v in update.get("$inc", {}).items():
                    doc[k] = int(doc.get(k) or 0) + v

        def insert_one(self, doc):
            self.docs.append(doc)

        def delete_many(self, query):
            self.docs = [
                d for d in self.docs if not all(d.get(k) == v for k, v in query.items())
            ]

    revoked_subs = []
    monkeypatch.setattr(
        set_role,
        "revoke_all_csrf_tokens_for_sub",
        lambda sub, best_effort=True: revoked_subs.append((sub, best_effort)),
    )

    cols = {
        Collections.USERS: _MiniCol(
            [
                {
                    "_id": "u_mod",
                    "email": "mod.25bcs100@sst.scaler.com",
                    "username": "mod_one",
                    "role": "moderator",
                    "status": "active",
                    "google_sub_id": "sub_mod",
                },
                {
                    "_id": "u_other",
                    "email": "other.25bcs101@sst.scaler.com",
                    "username": "other_one",
                    "role": "student",
                    "status": "active",
                    "google_sub_id": "sub_other",
                },
            ]
        ),
        Collections.SESSIONS: _MiniCol(
            [
                {"_id": "s1", "user_id": "u_mod"},
                {"_id": "s2", "user_id": "u_other"},
            ]
        ),
        Collections.REFRESH_TOKEN_HISTORY: _MiniCol(
            [
                {"_id": "h1", "user_id": "u_mod"},
                {"_id": "h2", "user_id": "u_other"},
            ]
        ),
        Collections.CSRF_TOKENS: _MiniCol(
            [
                {"token": "t1", "sub": "sub_mod"},
                {"token": "t2", "sub": "sub_other"},
            ]
        ),
        Collections.MODERATION_LOGS: _MiniCol([]),
    }

    res = set_role.apply_role_change(cols, "mod_one", "student")
    assert res["old_role"] == "moderator"
    assert res["new_role"] == "student"
    assert res["sessions_revoked"] is True
    assert res["token_version_incremented"] is True
    assert cols[Collections.USERS].find_one({"_id": "u_mod"})["role"] == "student"
    assert cols[Collections.USERS].find_one({"_id": "u_mod"})["token_version"] == 1
    assert [d["user_id"] for d in cols[Collections.SESSIONS].docs] == ["u_other"]
    assert [d["user_id"] for d in cols[Collections.REFRESH_TOKEN_HISTORY].docs] == ["u_other"]
    assert [d["sub"] for d in cols[Collections.CSRF_TOKENS].docs] == ["sub_other"]
    assert revoked_subs == [("sub_mod", True)]
    assert len(cols[Collections.MODERATION_LOGS].docs) == 1

    # Promotion must NOT increment token_version or revoke sessions
    promo = set_role.apply_role_change(cols, "other_one", "moderator")
    assert promo["sessions_revoked"] is False
    assert promo["token_version_incremented"] is False
    assert cols[Collections.USERS].find_one({"_id": "u_other"}).get("token_version", 0) == 0
    assert [d["user_id"] for d in cols[Collections.SESSIONS].docs] == ["u_other"]


def test_admin_demotion_immediately_revokes_access_jwt_refresh_and_csrf(monkeypatch):
    from api.core.security import hash_token, revoke_all_csrf_tokens_for_sub

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)

    client_a = TestClient(app)
    login_a = client_a.post(
        "/api/auth/google", json={"id_token": "mock:demote_a.25bcs701@sst.scaler.com"}
    )
    assert login_a.status_code == 200
    uid_a = login_a.json()["user"]["user_id"]
    in_memory_store.users[uid_a]["role"] = "admin"
    sub_a = in_memory_store.users[uid_a]["google_sub_id"]
    ref_a = client_a.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={login_a.cookies['refresh_token']}"},
    )
    assert ref_a.status_code == 200
    tok_a = ref_a.cookies["access_token"]
    refresh_a = ref_a.cookies["refresh_token"]
    csrf_a = ref_a.json()["csrf_token"]

    client_b = TestClient(app)
    login_b = client_b.post(
        "/api/auth/google", json={"id_token": "mock:demote_b.25bcs702@sst.scaler.com"}
    )
    assert login_b.status_code == 200
    uid_b = login_b.json()["user"]["user_id"]
    in_memory_store.users[uid_b]["role"] = "admin"
    ref_b = client_b.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={login_b.cookies['refresh_token']}"},
    )
    assert ref_b.status_code == 200
    tok_b = ref_b.cookies["access_token"]
    refresh_b = ref_b.cookies["refresh_token"]

    note_payload = {
        "note_id": "demote-guard-note-1",
        "term": "Term 5",
        "subject_code": "CML",
        "topic_title": "Demotion Guard",
        "summary": "Check immediate revocation",
        "sections": [{"section_id": "s1", "heading": "H", "body": "B"}],
    }

    # Both admins initially succeed
    assert (
        client_a.get(
            "/api/moderation/queue",
            headers={"Authorization": f"Bearer {tok_a}"},
        ).status_code
        == 200
    )
    assert (
        client_a.post(
            "/api/notes",
            json=note_payload,
            headers={"Authorization": f"Bearer {tok_a}", "x-csrf-token": csrf_a},
        ).status_code
        in (200, 201)
    )

    # Defense-in-depth: role change alone (without token_version bump) immediately returns 403
    in_memory_store.users[uid_a]["role"] = "student"
    assert (
        client_a.get(
            "/api/moderation/queue",
            headers={"Authorization": f"Bearer {tok_a}"},
        ).status_code
        == 403
    )
    assert (
        client_a.post(
            "/api/notes",
            json=note_payload,
            headers={"Authorization": f"Bearer {tok_a}", "x-csrf-token": csrf_a},
        ).status_code
        == 403
    )

    # Full demotion (mirroring scripts/set_role.py): bump token_version + revoke session & CSRF
    in_memory_store.users[uid_a]["token_version"] = (
        int(in_memory_store.users[uid_a].get("token_version") or 0) + 1
    )
    in_memory_store.revoke_session(hash_token(refresh_a))
    revoke_all_csrf_tokens_for_sub(sub_a, best_effort=True)

    # Old access JWT is immediately rejected (401) across privileged and standard endpoints
    for method, path, kwargs in (
        ("GET", "/api/moderation/queue", {}),
        ("POST", "/api/notes", {"json": note_payload, "headers": {"Authorization": f"Bearer {tok_a}", "x-csrf-token": csrf_a}}),
        ("GET", "/api/users/me", {}),
    ):
        hdrs = kwargs.pop("headers", {"Authorization": f"Bearer {tok_a}"})
        resp = client_a.request(method, path, headers=hdrs, **kwargs)
        assert resp.status_code == 401, (method, path, resp.status_code)

    # Old refresh token cannot recover former permissions
    assert (
        client_a.post(
            "/api/auth/refresh",
            headers={"Cookie": f"refresh_token={refresh_a}"},
        ).status_code
        == 401
    )

    # Re-login issues a fresh tv=1 student token; former admin role is NOT regained
    relogin_a = client_a.post(
        "/api/auth/google", json={"id_token": "mock:demote_a.25bcs701@sst.scaler.com"}
    )
    assert relogin_a.status_code == 200
    assert relogin_a.json()["user"]["role"] == "student"
    fresh_tok_a = relogin_a.cookies["access_token"]
    me_a = client_a.get("/api/users/me", headers={"Authorization": f"Bearer {fresh_tok_a}"})
    assert me_a.status_code == 200 and me_a.json()["role"] == "student"
    assert (
        client_a.get(
            "/api/moderation/queue",
            headers={"Authorization": f"Bearer {fresh_tok_a}"},
        ).status_code
        == 403
    )

    # Promoting back to moderator takes effect immediately without requiring re-login
    in_memory_store.users[uid_a]["role"] = "moderator"
    assert (
        client_a.get(
            "/api/moderation/queue",
            headers={"Authorization": f"Bearer {fresh_tok_a}"},
        ).status_code
        == 200
    )

    # Unrelated Admin B remains completely unaffected
    assert (
        client_b.get(
            "/api/moderation/queue",
            headers={"Authorization": f"Bearer {tok_b}"},
        ).status_code
        == 200
    )
    assert (
        client_b.post(
            "/api/auth/refresh",
            headers={"Cookie": f"refresh_token={refresh_b}"},
        ).status_code
        == 200
    )


def test_github_workflow_separation_and_pinning():
    import re
    from pathlib import Path

    wf_dir = Path(__file__).resolve().parent.parent / ".github" / "workflows"
    wf_texts = {p.name: p.read_text(encoding="utf-8") for p in sorted(wf_dir.glob("*.yml"))}
    assert {
        "ci.yml",
        "lecture-release.yml",
        "production-smoke.yml",
        "recover-pending-deletions.yml",
        "scheduled-backup.yml",
        "staging-smoke.yml",
    }.issubset(wf_texts.keys())

    sha_re = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
    uses_re = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?([^\s#'\"]+)")
    job_hdr_re = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
    timeout_re = re.compile(r"^    timeout-minutes:\s*([1-9][0-9]*)\s*$")
    env_re = re.compile(r"^    environment:\s*['\"]?([A-Za-z0-9_-]+)['\"]?\s*$")

    for name, text in wf_texts.items():
        # Least-privilege permissions and concurrency group at top level
        assert re.search(r"(?m)^permissions:\s*\n  contents:\s*read\s*$", text), name
        assert re.search(r"(?m)^concurrency:\s*$", text), name

        # Every action reference must be pinned to a full 40-hex commit SHA
        for line in text.splitlines():
            m_uses = uses_re.match(line)
            if m_uses:
                assert sha_re.match(m_uses.group(1)), (name, m_uses.group(1))

        # Parse top-level `jobs:` blocks to confirm timeout-minutes and environment on each job
        jobs_section = text.split("\njobs:\n", 1)[1]
        jobs: dict[str, dict[str, str]] = {}
        current_job: str | None = None
        for line in jobs_section.splitlines():
            m_job = job_hdr_re.match(line)
            if m_job:
                current_job = m_job.group(1)
                jobs[current_job] = {}
                continue
            if current_job is None:
                continue
            m_to = timeout_re.match(line)
            if m_to:
                jobs[current_job]["timeout-minutes"] = m_to.group(1)
            m_env = env_re.match(line)
            if m_env:
                jobs[current_job]["environment"] = m_env.group(1)

        assert jobs, name
        for job_name, meta in jobs.items():
            assert "timeout-minutes" in meta and int(meta["timeout-minutes"]) > 0, (name, job_name)

        if name == "lecture-release.yml":
            assert jobs["release-lecture"].get("environment") == "production-release"
        elif name in ("production-smoke.yml", "recover-pending-deletions.yml", "scheduled-backup.yml"):
            for job_name, meta in jobs.items():
                assert meta.get("environment") == "production", (name, job_name)
        elif name == "staging-smoke.yml":
            assert jobs["staging-smoke"].get("environment") == "staging"
            on_block = text.split("\non:\n", 1)[1].split("\npermissions:\n", 1)[0]
            triggers = re.findall(r"(?m)^  ([a-z_]+):", on_block)
            assert triggers == ["workflow_dispatch"], triggers
            inputs_block = on_block.split("    inputs:\n", 1)[1]
            input_names = re.findall(r"(?m)^      ([A-Za-z0-9_-]+):", inputs_block)
            assert not any("url" in k.lower() for k in input_names), input_names


def test_mongo_comment_report_query_and_author_lookup_extra_project():
    from unittest.mock import MagicMock
    from bson import ObjectId
    from api.repositories.mongo.common import _author_lookup_stages
    from api.repositories.mongo.community import _MongoCommentsRepo

    # 1. _author_lookup_stages preserves extra_project fields like _parent_total_count
    stages = _author_lookup_stages(extra_project={"_parent_total_count": 1})
    assert stages[-1]["$project"]["_parent_total_count"] == 1
    default_stages = _author_lookup_stages()
    assert "_parent_total_count" not in default_stages[-1]["$project"]

    # 2. report() preserves _id_query's $or alongside _visible_status_filter's $or via $and
    oid = ObjectId()
    col = MagicMock()
    col.find_one_and_update.return_value = {
        "_id": oid,
        "status": "reported",
        "reported_by": ["rep_1"],
        "report_history": [],
    }
    db = MagicMock()
    db.__getitem__.return_value = col
    repo = _MongoCommentsRepo(db)
    repo.report(str(oid), "rep_1", "Spam", threshold=5, window_hours=2)

    step1_filter = col.find_one_and_update.call_args_list[0].args[0]
    assert "$and" in step1_filter
    clauses = step1_filter["$and"]
    assert any("$or" in c and {"_id": oid} in c["$or"] for c in clauses)
    assert any(c == {"reported_by": {"$ne": "rep_1"}} for c in clauses)
    assert any("$or" in c and {"status": {"$in": ["published", "reported"]}} in c["$or"] for c in clauses)


def test_all_privileged_account_and_note_routes_enforce_token_version_and_profile_guard(monkeypatch):
    from unittest.mock import MagicMock
    from api.repositories.mongo.users import _MongoUsersRepo

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)

    client = TestClient(app)
    login = client.post(
        "/api/auth/google",
        json={"id_token": "mock:allroutes.25bcs801@sst.scaler.com"},
    )
    assert login.status_code == 200
    uid = login.json()["user"]["user_id"]
    in_memory_store.users[uid]["role"] = "admin"
    ref = client.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={login.cookies['refresh_token']}"},
    )
    assert ref.status_code == 200
    old_tok = ref.cookies["access_token"]
    old_csrf = ref.json()["csrf_token"]
    note_id = next(iter(in_memory_store.notes.keys()))

    # Demote and bump token_version (mirroring scripts/set_role.py)
    in_memory_store.users[uid]["role"] = "student"
    in_memory_store.users[uid]["token_version"] = (
        int(in_memory_store.users[uid].get("token_version") or 0) + 1
    )

    note_body = {
        "note_id": note_id,
        "term": "Term 5",
        "subject_code": "CML",
        "topic_title": "Revoked",
        "summary": "Should be rejected",
        "sections": [{"section_id": "s1", "heading": "H", "body": "B"}],
    }
    headers = {"Authorization": f"Bearer {old_tok}", "x-csrf-token": old_csrf}
    cases = [
        # All 7 privileged staff routes
        ("POST", "/api/notes", {"json": note_body}),
        ("PUT", f"/api/notes/{note_id}", {"json": note_body}),
        ("DELETE", f"/api/notes/{note_id}", {}),
        ("POST", f"/api/notes/{note_id}/versions/1/rollback", {}),
        ("GET", "/api/moderation/queue", {}),
        ("POST", "/api/moderation/queue/c1/resolve", {"json": {"action": "approve"}}),
        ("GET", "/api/moderation/audit-log", {}),
        # Account-management routes
        ("GET", "/api/users/me", {}),
        ("PATCH", "/api/users/me", {"json": {"display_name": "Should Fail"}}),
        ("DELETE", "/api/users/me", {}),
        # Concurrent note+user routes (authenticate_and_require_note_access)
        ("GET", f"/api/notes/{note_id}", {}),
        ("POST", f"/api/notes/{note_id}/content-session", {}),
    ]
    for method, path, kwargs in cases:
        resp = client.request(method, path, headers=headers, **kwargs)
        assert resp.status_code == 401, (method, path, resp.status_code, resp.text)

    # Defense-in-depth: _MongoUsersRepo.update_profile strips protected fields
    fake_col = MagicMock()
    fake_col.find_one.side_effect = [
        {"_id": "u1", "role": "student", "token_version": 2, "status": "active"},
        {"_id": "u1", "role": "student", "token_version": 2, "status": "active", "display_name": "Safe"},
    ]
    fake_db = MagicMock()
    fake_db.__getitem__.return_value = fake_col
    _MongoUsersRepo(fake_db).update_profile(
        "u1",
        {
            "display_name": "Safe",
            "role": "admin",
            "token_version": 0,
            "status": "active",
            "is_special": True,
            "google_sub_id": "hijack",
            "email": "hijack@sst.scaler.com",
        },
    )
    set_doc = fake_col.update_one.call_args.args[1]["$set"]
    assert set_doc["display_name"] == "Safe"
    for forbidden in ("_id", "role", "token_version", "status", "is_special", "google_sub_id", "email"):
        assert forbidden not in set_doc
