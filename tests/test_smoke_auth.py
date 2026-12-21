"""
Regression tests for Phase 4:
- Short-lived read-only smoke token endpoint (POST /api/auth/smoke-token).
- Read-only smoke principal can GET /api/notes, /api/notes/{id}, and comments,
  but receives 403 on all mutations and moderator/admin routes.
- scripts/smoke_prod.py fails closed when --require-auth is set without credentials.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from api.core.config import settings
from api.index import app

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_smoke_token_endpoint_and_readonly_enforcement(monkeypatch):
    client = TestClient(app)

    # 1. Fails closed when SMOKE_CLIENT_SECRET is unset or too short
    monkeypatch.setattr(settings, "SMOKE_CLIENT_SECRET", "short")
    res_unconf = client.post("/api/auth/smoke-token", headers={"X-Smoke-Secret": "short"})
    assert res_unconf.status_code == 403

    # 2. Rejects invalid/missing secret with 401
    secret = "smoke_test_secret_at_least_32_characters_long_12345"
    monkeypatch.setattr(settings, "SMOKE_CLIENT_SECRET", secret)
    assert client.post("/api/auth/smoke-token").status_code == 401
    assert client.post("/api/auth/smoke-token", headers={"X-Smoke-Secret": "wrong"}).status_code == 401

    # 3. Issues 120s read-only JWT on valid secret
    tok_res = client.post("/api/auth/smoke-token", headers={"X-Smoke-Secret": secret})
    assert tok_res.status_code == 200
    tok_body = tok_res.json()
    assert tok_body["scope"] == "read_only_smoke"
    assert tok_body["expires_in"] == 120
    token = tok_body["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 4. Read-only GET checks succeed
    notes_res = client.get("/api/notes", headers=headers)
    assert notes_res.status_code == 200
    notes = notes_res.json()
    assert isinstance(notes, list) and len(notes) > 0

    note_detail = client.get("/api/notes/cn-t5-l02", headers=headers)
    assert note_detail.status_code == 200
    assert note_detail.json()["note_id"] == "cn-t5-l02"

    comments_res = client.get("/api/notes/cn-t5-l02/comments?sort=top&limit=5", headers=headers)
    assert comments_res.status_code == 200
    c_body = comments_res.json()
    assert "comments" in c_body and "has_more" in c_body and "next_cursor" in c_body

    # 5. Mutations, personal GET routes, and moderator endpoints are strictly forbidden (403)
    assert client.post("/api/notes/cn-t5-l02/comments", json={"content": "blocked"}, headers=headers).status_code == 403
    assert client.post("/api/annotations", json={}, headers=headers).status_code == 403
    assert client.patch("/api/users/me", json={"display_name": "hacked"}, headers=headers).status_code == 403
    assert client.delete("/api/users/me", headers=headers).status_code == 403
    assert client.get("/api/moderation/queue", headers=headers).status_code == 403
    for forbidden_get in (
        "/api/users/me",
        "/api/users/me/quiz-stats",
        "/api/users/someuser/profile",
        "/api/bookmarks",
        "/api/notifications",
        "/api/annotations",
        "/api/notes/cn-t5-l02/annotations",
        "/api/notes/cn-t5-l02/quiz/attempt",
        "/api/annotation-collections",
    ):
        assert client.get(forbidden_get, headers=headers).status_code == 403, forbidden_get


def test_smoke_prod_helpers_precedence_case_insensitivity_and_leak_detection(monkeypatch):
    from scripts import smoke_prod

    # 1. Case-insensitive SMOKE_REQUIRE_AUTH parsing
    assert smoke_prod.should_require_auth(False, "TRUE") is True
    assert smoke_prod.should_require_auth(False, "True") is True
    assert smoke_prod.should_require_auth(False, "YES") is True
    assert smoke_prod.should_require_auth(False, "false") is False
    assert smoke_prod.should_require_auth(True, "false") is True

    # 2. SMOKE_CLIENT_SECRET takes precedence over stale SMOKE_BEARER_TOKEN
    monkeypatch.setattr(
        smoke_prod,
        "_http_post_json",
        lambda url, headers=None, timeout=15.0: (200, {"access_token": "fresh_service_jwt"}, 12.0, True),
    )
    tok, ex_ok, _ms, _detail = smoke_prod.resolve_smoke_bearer_token(
        "https://example.invalid",
        "secret_at_least_32_characters_long_1234",
        "stale_old_bearer_token",
    )
    assert tok == "fresh_service_jwt"
    assert ex_ok is True

    # 3. 503 readiness body diagnostics are preserved
    ok_r, detail_r = smoke_prod.validate_readiness_payload(
        503,
        {
            "status": "degraded",
            "checks": {"mongodb": "ok", "redis": "unavailable", "catalogue": "ok"},
        },
        is_json=True,
    )
    assert ok_r is False
    assert "mongodb=ok" in detail_r and "redis=unavailable" in detail_r and "catalogue=ok" in detail_r

    # 4. Note payload rejects empty legacy sections and quiz answer-key leaks
    ok_empty, detail_empty = smoke_prod.validate_note_payload(
        200,
        {"note_id": "n1", "content_format": "legacy_json", "sections": []},
        "n1",
    )
    assert ok_empty is False and "empty_sections" in detail_empty

    ok_leak, detail_leak = smoke_prod.validate_note_payload(
        200,
        {
            "note_id": "n1",
            "content_format": "legacy_json",
            "sections": [{"section_id": "s1"}],
            "quiz": {"questions": [{"id": "q1", "correctOptionIds": ["a"]}]},
        },
        "n1",
    )
    assert ok_leak is False and "correctOptionIds" in detail_leak

    # 5. Comment payload detects private field leaks and reports checked count
    ok_c, detail_c = smoke_prod.validate_comments_payload(
        200,
        {
            "comments": [{"id": "c1", "reported_by": ["u1"]}],
            "has_more": False,
            "next_cursor": None,
        },
    )
    assert ok_c is False and "reported_by" in detail_c and "checked_comments=1" in detail_c


def test_smoke_prod_require_auth_fails_closed_without_credentials():
    res = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "smoke_prod.py"), "--require-auth"],
        cwd=str(REPO_ROOT),
        env={"SMOKE_BASE_URL": "http://127.0.0.1:9", "PYTHONIOENCODING": "utf-8", "PATH": ""},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert res.returncode != 0
