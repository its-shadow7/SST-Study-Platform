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
