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

    # Parent user must have zero reply notifications
    parent_notifs = [
        n for n in in_memory_store.notifications.get(parent_user_id, [])
        if n.get("type") == "reply"
    ]
    assert parent_notifs == []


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
