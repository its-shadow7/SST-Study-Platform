"""
Acceptance tests for the Antigravity Study Platform API.

Security contract enforced here:
- Mock tokens (mock:...) ONLY work when GOOGLE_CLIENT_ID is absent AND
  ALLOW_DEV_MOCK_LOGIN=True.  Tests that exercise mock login explicitly
  patch GOOGLE_CLIENT_ID to "" so the guard behaves as in local dev.
- Tests that verify mock-login is blocked in production patch
  GOOGLE_CLIENT_ID to a real-looking value and expect 401.
- CSRF tokens are now session-bound; tests echo the exact token returned
  by login/refresh.
- Bookmark note IDs are validated against the note manifest; the test
  uses a valid ID from data/notes-index.json.
"""

import pytest
from fastapi.testclient import TestClient
from api.core.config import settings
from api.core.security import decode_access_jwt

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _with_cookies(cookies, headers=None):
    merged = dict(headers or {})
    if cookies:
        merged["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    return merged


def _make_dev_client():
    """
    Return a TestClient whose app instance sees GOOGLE_CLIENT_ID == ""
    (local-dev mode), enabling mock-token login.
    We patch the settings object directly; FastAPI's module-level import
    means we must also reload auth so its in_dev_mode check picks up the
    change.
    """
    original_cid = settings.GOOGLE_CLIENT_ID
    settings.GOOGLE_CLIENT_ID = ""          # simulate: no real OAuth client configured
    from api.index import app              # already imported; just grab reference
    client = TestClient(app)
    # We'll reset after the call — callers must do so themselves or use the
    # fixture below.
    return client, original_cid


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=False)
def dev_mode(monkeypatch):
    """Patch settings so mock tokens are accepted (local-dev simulation)."""
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)


@pytest.fixture()
def dev_client(dev_mode):
    """TestClient operating in local-dev mode (mock login enabled)."""
    from api.index import app
    return TestClient(app)


@pytest.fixture()
def prod_client(monkeypatch):
    """TestClient with production environment simulation (mock login blocked)."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    from api.index import app
    return TestClient(app)


# ---------------------------------------------------------------------------
# Health check (no auth required)
# ---------------------------------------------------------------------------

def test_health_check(prod_client):
    response = prod_client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "sst-study-platform"


# ---------------------------------------------------------------------------
# Nonce endpoint
# ---------------------------------------------------------------------------

def test_nonce_endpoint_returns_nonce(dev_client):
    resp = dev_client.get("/api/auth/nonce")
    assert resp.status_code == 200
    data = resp.json()
    assert "nonce" in data
    assert len(data["nonce"]) >= 16


# ---------------------------------------------------------------------------
# Google login — dev mode (mock tokens)
# ---------------------------------------------------------------------------

def test_google_login_dev_mode(dev_client):
    payload = {"id_token": "mock:student@sst.scaler.com"}
    response = dev_client.post("/api/auth/google", json=payload)
    assert response.status_code == 200, response.json()

    data = response.json()
    assert "user" in data
    assert data["user"]["email"] == "student@sst.scaler.com"
    assert "csrf_token" in data

    # Check cookies
    assert "access_token" in response.cookies
    assert "refresh_token" in response.cookies

    access_token = response.cookies["access_token"]
    claims = decode_access_jwt(access_token)
    assert claims["role"] == "sst_student"
    assert claims["iss"] == settings.JWT_ISSUER
    assert claims["aud"] == settings.JWT_AUDIENCE
    assert claims["email"] == "student@sst.scaler.com"
    # kid must be present in the JWT header
    import jwt as pyjwt
    header = pyjwt.get_unverified_header(access_token)
    assert "kid" in header and header["kid"]


def test_google_login_disallowed_domain(dev_client):
    payload = {"id_token": "mock:hacker@gmail.com"}
    response = dev_client.post("/api/auth/google", json=payload)
    assert response.status_code == 403
    err = response.json()
    assert "error" in err
    assert err["error"] == "FORBIDDEN"
    assert "request_id" in err


def test_google_login_non_student_sst_email_rejected(dev_client):
    """Staff/faculty, generic @sst.scaler.com emails lacking roll numbers, or unauthorized special@ emails must be rejected with 403."""
    for bad_email in ["professor.smith@sst.scaler.com", "special@sst.scaler.com", "admin@sst.scaler.com", "special_reviewer@sst.scaler.com"]:
        payload = {"id_token": f"mock:{bad_email}"}
        response = dev_client.post("/api/auth/google", json=payload)
        assert response.status_code == 403
        err = response.json()
        assert err["error"] == "FORBIDDEN"


def test_google_login_special_account_allowed(dev_client):
    """Configured special admin account is allowed and receives full 16-term curriculum access."""
    payload = {"id_token": "mock:special-admin@example.invalid"}
    response = dev_client.post("/api/auth/google", json=payload)
    assert response.status_code == 200, response.json()

    data = response.json()
    user = data["user"]
    assert user["email"] == "special-admin@example.invalid"
    assert user["is_special"] is True
    assert isinstance(user.get("needs_profile_setup"), bool)
    assert user["max_allowed_term"] == 16
    assert "access_token" in response.cookies


def test_special_email_profile_setup_completion(dev_client):
    """Special user completes one-time onboarding by submitting user details via PATCH /api/users/me."""
    login_resp = dev_client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    assert login_resp.status_code == 200
    csrf_token = login_resp.json()["csrf_token"]
    cookies = login_resp.cookies

    # Submit profile setup details
    update_payload = {
        "display_name": "Prof. Alan Turing",
        "username": "alan_turing_special",
        "active_term": 5,
        "bio": "Visiting Faculty in Computation",
        "needs_profile_setup": False
    }
    patch_resp = dev_client.patch(
        "/api/users/me",
        json=update_payload,
        headers=_with_cookies(cookies, {"x-csrf-token": csrf_token}),
    )
    assert patch_resp.status_code == 200, patch_resp.json()
    updated = patch_resp.json()
    assert updated["display_name"] == "Prof. Alan Turing"
    assert updated["username"] == "alan_turing_special"
    assert updated["active_term"] == 5
    assert updated["bio"] == "Visiting Faculty in Computation"
    assert updated["needs_profile_setup"] is False

    # Verify subsequent GET /api/users/me retains the completed profile state
    me_resp = dev_client.get("/api/users/me", headers=_with_cookies(cookies))
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["display_name"] == "Prof. Alan Turing"
    assert me_data["needs_profile_setup"] is False


# ---------------------------------------------------------------------------
# Mock login blocked in production (GOOGLE_CLIENT_ID set)
# ---------------------------------------------------------------------------

def test_mock_login_blocked_in_production(prod_client, monkeypatch):
    """When running in production, mock tokens must be rejected with 401 Unauthorized."""
    async def _noop_rate_limit(*args, **kwargs):
        return None

    monkeypatch.setattr("api.routes.auth.check_rate_limit_async", _noop_rate_limit)
    payload = {"id_token": "mock:student@sst.scaler.com"}
    response = prod_client.post("/api/auth/google", json=payload)
    assert response.status_code == 401
    assert response.json()["error"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------
# Full authenticated flow: profile + bookmarks
# ---------------------------------------------------------------------------

def test_authenticated_user_profile_and_bookmarks(dev_client):
    # 1. Login
    login_resp = dev_client.post("/api/auth/google", json={"id_token": "mock:testuser@sst.scaler.com"})
    assert login_resp.status_code == 200, login_resp.json()
    csrf_token = login_resp.json()["csrf_token"]

    # Extract cookies
    cookies = login_resp.cookies

    # 2. GET /api/users/me
    me_resp = dev_client.get("/api/users/me", headers=_with_cookies(cookies))
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "testuser@sst.scaler.com"

    # 3. Add Bookmark — use a real note ID from the manifest
    bm_resp = dev_client.put(
        "/api/bookmarks/cn-lecture-01-introduction",
        headers=_with_cookies(cookies, {"x-csrf-token": csrf_token, "origin": "http://localhost:5173"}),
    )
    assert bm_resp.status_code in [200, 201], bm_resp.json()
    assert bm_resp.json()["status"] == "created"

    # 4. Idempotent duplicate bookmark
    bm_dup_resp = dev_client.put(
        "/api/bookmarks/cn-lecture-01-introduction",
        headers=_with_cookies(cookies, {"x-csrf-token": csrf_token, "origin": "http://localhost:5173"}),
    )
    assert bm_dup_resp.json()["status"] == "already_bookmarked"

    # 5. List bookmarks
    list_resp = dev_client.get("/api/bookmarks", headers=_with_cookies(cookies))
    assert list_resp.status_code == 200
    bms = list_resp.json()["bookmarks"]
    assert len(bms) == 1
    assert bms[0]["note_id"] == "cn-lecture-01-introduction"

    # 6. Delete Bookmark
    del_bm_resp = dev_client.delete(
        "/api/bookmarks/cn-lecture-01-introduction",
        headers=_with_cookies(cookies, {"x-csrf-token": csrf_token, "origin": "http://localhost:5173"}),
    )
    assert del_bm_resp.status_code == 204

    # 7. Verify bookmark is deleted
    list_after_resp = dev_client.get("/api/bookmarks", headers=_with_cookies(cookies))
    assert len(list_after_resp.json()["bookmarks"]) == 0


# ---------------------------------------------------------------------------
# Invalid note ID rejected by bookmark manifest validation
# ---------------------------------------------------------------------------

def test_bookmark_invalid_note_id_rejected(dev_client):
    login_resp = dev_client.post("/api/auth/google", json={"id_token": "mock:bm_test@sst.scaler.com"})
    assert login_resp.status_code == 200
    csrf_token = login_resp.json()["csrf_token"]
    cookies = login_resp.cookies

    resp = dev_client.put(
        "/api/bookmarks/totally-fake-note-xyz-999",
        headers=_with_cookies(cookies, {"x-csrf-token": csrf_token, "origin": "http://localhost:5173"}),
    )
    assert resp.status_code == 404
    assert resp.json()["error"] == "NOT_FOUND"


# ---------------------------------------------------------------------------
# Session refresh and logout
# ---------------------------------------------------------------------------

def test_session_refresh_and_logout(dev_client):
    # Login
    login_resp = dev_client.post("/api/auth/google", json={"id_token": "mock:student2@sst.scaler.com"})
    assert login_resp.status_code == 200, login_resp.json()
    csrf_token = login_resp.json()["csrf_token"]
    cookies = login_resp.cookies

    # Refresh — no CSRF check on this endpoint by design
    ref_resp = dev_client.post(
        "/api/auth/refresh",
        headers=_with_cookies(cookies, {"origin": "http://localhost:5173"}),
    )
    assert ref_resp.status_code == 200, ref_resp.json()
    assert "access_token" in ref_resp.cookies
    assert "refresh_token" in ref_resp.cookies
    new_cookies = ref_resp.cookies
    new_csrf = ref_resp.json()["csrf_token"]

    # Logout — must use the CSRF token issued by refresh
    logout_resp = dev_client.post(
        "/api/auth/logout",
        headers=_with_cookies(new_cookies, {"x-csrf-token": new_csrf, "origin": "http://localhost:5173"}),
    )
    assert logout_resp.status_code == 204
    # Logout must send cookie-expiry headers
    set_cookie = logout_resp.headers.get("set-cookie", "")
    assert "access_token=" in set_cookie
    assert "refresh_token=" in set_cookie

    # Old refresh token must now be invalid
    refreshed_after_logout = dev_client.post("/api/auth/refresh")
    assert refreshed_after_logout.status_code == 401


# ---------------------------------------------------------------------------
# CSRF — stale/unknown token must be rejected
# ---------------------------------------------------------------------------

def test_csrf_unknown_token_rejected(dev_client):
    login_resp = dev_client.post("/api/auth/google", json={"id_token": "mock:csrf_test@sst.scaler.com"})
    assert login_resp.status_code == 200
    cookies = login_resp.cookies

    resp = dev_client.put(
        "/api/bookmarks/cn-lecture-01-introduction",
        headers=_with_cookies(cookies, {"x-csrf-token": "aaabbbcccdddeeefffggghhh", "origin": "http://localhost:5173"}),
    )
    assert resp.status_code == 403
    assert resp.json()["error"] == "FORBIDDEN"


# ---------------------------------------------------------------------------
# Unauthenticated access to protected note routes
# ---------------------------------------------------------------------------

def test_unauthenticated_note_access_rejected():
    from api.index import app
    fresh_client = TestClient(app)
    idx_resp = fresh_client.get("/data/notes-index.json")
    assert idx_resp.status_code == 401
    assert idx_resp.json()["error"] == "UNAUTHORIZED"

    note_resp = fresh_client.get("/data/notes/cn-lecture-01-introduction.json")
    assert note_resp.status_code == 401
    assert note_resp.json()["error"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------
# Authenticated access to protected note routes
# ---------------------------------------------------------------------------

def test_authenticated_note_access_allowed(dev_client):
    # Sign in as approved SST student
    login_resp = dev_client.post("/api/auth/google", json={"id_token": "mock:verified@sst.scaler.com"})
    assert login_resp.status_code == 200, login_resp.json()
    cookies = login_resp.cookies

    # Access protected notes index
    idx_resp = dev_client.get("/data/notes-index.json", headers=_with_cookies(cookies))
    assert idx_resp.status_code == 200
    notes_list = idx_resp.json()
    assert isinstance(notes_list, list)
    assert len(notes_list) >= 1

    # Access protected individual note
    note_resp = dev_client.get("/data/notes/cn-lecture-01-introduction.json", headers=_with_cookies(cookies))
    assert note_resp.status_code == 200
    note_data = note_resp.json()
    assert note_data["note_id"] == "cn-lecture-01-introduction"
    assert note_data["subject_code"] == "CN"


# ---------------------------------------------------------------------------
# Domain lookalike / non-SST domains
# ---------------------------------------------------------------------------

def test_lookalike_and_non_sst_domains_rejected(dev_client):
    for bad_email in [
        "student@sst.scaler.com.attacker.com",
        "student@scaler.com",
        "student@gmail.com",
        "fake@sst.scaler.org"
    ]:
        resp = dev_client.post("/api/auth/google", json={"id_token": f"mock:{bad_email}"})
        assert resp.status_code == 403, f"Expected 403 for {bad_email}, got {resp.status_code}"
        assert resp.json()["error"] == "FORBIDDEN"


# ---------------------------------------------------------------------------
# Common API Error Format: Validation Errors (422)
# ---------------------------------------------------------------------------

def test_validation_error_format_422(dev_client):
    """Payloads failing Pydantic schema validation return standardized error response."""
    resp = dev_client.post("/api/auth/google", json={})
    assert resp.status_code == 422
    data = resp.json()
    assert data["error"] == "VALIDATION_ERROR"
    assert "request_id" in data
    assert "message" in data
    assert "details" in data
    assert isinstance(data["details"], list)


# ---------------------------------------------------------------------------
# Rate Limiting & Redis Fail-Closed (503) & Quota Exhaustion
# ---------------------------------------------------------------------------

def test_redis_fail_closed_503_behavior(prod_client, monkeypatch):
    """
    In production, if the Upstash Redis rate limiter is configured but unreachable,
    the endpoint must fail closed and return 503 SERVICE_UNAVAILABLE.
    """
    import httpx

    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://mock-redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "mock-token-secret")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    async def mock_post_failure(self, *args, **kwargs):
        raise httpx.ConnectError("Redis connection refused")

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_failure)

    resp = prod_client.get("/api/auth/nonce")
    assert resp.status_code == 503
    data = resp.json()
    assert data["error"] == "SERVICE_UNAVAILABLE"
    assert "request_id" in data
    assert "Rate limit service temporarily unavailable" in data["message"]


def test_redis_quota_exhaustion_503_behavior(prod_client, monkeypatch):
    """
    If Upstash returns 429 quota exhaustion, the service fails closed with 503.
    """
    from unittest.mock import MagicMock
    import httpx

    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://mock-redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "mock-token-secret")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.text = '{"error": "Daily request limit exceeded"}'

    async def mock_post_429(self, *args, **kwargs):
        return mock_resp

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_429)

    resp = prod_client.get("/api/auth/nonce")
    assert resp.status_code == 503
    data = resp.json()
    assert data["error"] == "SERVICE_UNAVAILABLE"
    assert "request_id" in data


def test_rate_limit_exceeded_429(dev_client, monkeypatch):
    """Exceeding the request threshold returns 429 TOO_MANY_REQUESTS."""
    from api.core.rate_limiter import _local_rate_limit_store
    _local_rate_limit_store.clear()

    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
    monkeypatch.setattr(settings, "RATE_LIMIT_NONCE_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_NONCE_WINDOW", 60)

    # 1st and 2nd should pass
    r1 = dev_client.get("/api/auth/nonce")
    assert r1.status_code == 200
    r2 = dev_client.get("/api/auth/nonce")
    assert r2.status_code == 200

    # 3rd should be rate-limited
    r3 = dev_client.get("/api/auth/nonce")
    assert r3.status_code == 429
    data = r3.json()
    assert data["error"] == "TOO_MANY_REQUESTS"
    assert "request_id" in data


def test_csrf_token_cross_user_rejection(dev_client):
    """
    Security check: A CSRF token issued to User A must be rejected with 403 Forbidden
    when attempted by User B on an authenticated state-changing endpoint.
    """
    # 1. Login User A (Alice) and get her CSRF token
    resp_a = dev_client.post("/api/auth/google", json={"id_token": "mock:alice.25bcs10001@sst.scaler.com"})
    assert resp_a.status_code == 200
    csrf_token_a = resp_a.json()["csrf_token"]

    # 2. Login User B (Bob) and get his session cookies and CSRF token
    resp_b = dev_client.post("/api/auth/google", json={"id_token": "mock:bob.25bcs10002@sst.scaler.com"})
    assert resp_b.status_code == 200
    cookies_b = resp_b.cookies
    csrf_token_b = resp_b.json()["csrf_token"]

    assert csrf_token_a != csrf_token_b

    # 3. User B attempts to perform a state-changing operation with User A's CSRF token
    attack_resp = dev_client.patch(
        "/api/users/me",
        json={"bio": "Unauthorized profile modification attempt"},
        headers=_with_cookies(cookies_b, {"x-csrf-token": csrf_token_a}),
    )
    assert attack_resp.status_code == 403
    err_body = attack_resp.json()
    assert "Forbidden" in err_body["message"]
    assert "CSRF" in err_body["message"]


def test_mock_login_blocked_in_preview_environment(dev_client, monkeypatch):
    """
    Security check: Even if ALLOW_DEV_MOCK_LOGIN is True, running inside Vercel Preview
    (VERCEL_ENV=preview) must strictly block mock authentication with 401 Unauthorized.
    """
    monkeypatch.setenv("VERCEL_ENV", "preview")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")

    payload = {"id_token": "mock:student@sst.scaler.com"}
    response = dev_client.post("/api/auth/google", json=payload)
    assert response.status_code == 401
    assert response.json()["error"] == "UNAUTHORIZED"


def test_rate_limiter_production_missing_upstash_fails_closed(prod_client, monkeypatch):
    """
    Reliability check: In production, if Upstash Redis credentials are unset or empty,
    rate-limited endpoints must fail closed with 503 instead of silent in-memory fallback.
    """
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")

    resp = prod_client.get("/api/auth/nonce")
    assert resp.status_code == 503
    data = resp.json()
    assert data["error"] == "SERVICE_UNAVAILABLE"


def test_real_google_oauth_requires_valid_single_use_nonce(dev_client, monkeypatch):
    """
    Non-mock Google OAuth logins must enforce a server-issued one-time nonce
    so ID tokens cannot be accepted without replay protection or replayed.
    """
    from google.oauth2 import id_token as google_id_token

    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "real-google-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", False)

    nonce_resp = dev_client.get("/api/auth/nonce")
    assert nonce_resp.status_code == 200
    issued_nonce = nonce_resp.json()["nonce"]

    def fake_verify(token_str, request_adapter, audience):
        assert token_str == "signed-google-jwt"
        assert audience == "real-google-client-id.apps.googleusercontent.com"
        return {
            "sub": "google_sub_nonce_test",
            "iss": "https://accounts.google.com",
            "email": "nonceuser.25bcs123@sst.scaler.com",
            "email_verified": True,
            "hd": "sst.scaler.com",
            "name": "Nonce User",
            "nonce": issued_nonce,
        }

    monkeypatch.setattr(google_id_token, "verify_oauth2_token", fake_verify)

    # 1. Missing nonce must be rejected with 401
    missing_nonce_resp = dev_client.post("/api/auth/google", json={"id_token": "signed-google-jwt"})
    assert missing_nonce_resp.status_code == 401
    assert "nonce" in missing_nonce_resp.json()["message"].lower()

    # 2. Mismatched nonce must be rejected with 401 without burning the issued nonce
    mismatch_resp = dev_client.post(
        "/api/auth/google",
        json={"id_token": "signed-google-jwt", "nonce": "wrong-nonce-value"},
    )
    assert mismatch_resp.status_code == 401
    assert "mismatch" in mismatch_resp.json()["message"].lower()

    # 3. Matching valid nonce succeeds on first use
    ok_resp = dev_client.post(
        "/api/auth/google",
        json={"id_token": "signed-google-jwt", "nonce": issued_nonce},
    )
    assert ok_resp.status_code == 200, ok_resp.text
    assert ok_resp.json()["user"]["email"] == "nonceuser.25bcs123@sst.scaler.com"

    # 4. Replaying the same token + consumed nonce fails with 401
    replay_resp = dev_client.post(
        "/api/auth/google",
        json={"id_token": "signed-google-jwt", "nonce": issued_nonce},
    )
    assert replay_resp.status_code == 401
    assert "used" in replay_resp.json()["message"].lower() or "expired" in replay_resp.json()["message"].lower()


def test_dev_mock_login_consumes_nonce_when_provided(dev_client):
    """When a nonce is provided to dev mock login, it is validated and single-use."""
    nonce_resp = dev_client.get("/api/auth/nonce")
    assert nonce_resp.status_code == 200
    nonce = nonce_resp.json()["nonce"]

    first = dev_client.post(
        "/api/auth/google",
        json={"id_token": "mock:student@sst.scaler.com", "nonce": nonce},
    )
    assert first.status_code == 200

    replay = dev_client.post(
        "/api/auth/google",
        json={"id_token": "mock:student@sst.scaler.com", "nonce": nonce},
    )
    assert replay.status_code == 401


def test_concurrent_refresh_rotation_is_atomic(dev_client):
    """
    Two simultaneous /api/auth/refresh calls with the same refresh cookie:
    - Exactly one atomically rotates and issues a new refresh_token cookie.
    - The concurrent in-flight caller succeeds via the short grace window without
      overwriting refresh_token or accidentally logging the user out.
    - The winner's rotated refresh token remains valid for subsequent requests.
    """
    from concurrent.futures import ThreadPoolExecutor
    from api.index import app

    login_resp = dev_client.post("/api/auth/google", json={"id_token": "mock:student.25bcs333@sst.scaler.com"})
    assert login_resp.status_code == 200
    initial_refresh = login_resp.cookies["refresh_token"]

    def _call_refresh():
        worker_client = TestClient(app)
        return worker_client.post(
            "/api/auth/refresh",
            headers={"Cookie": f"refresh_token={initial_refresh}", "origin": "http://localhost:5173"},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_call_refresh)
        f2 = pool.submit(_call_refresh)
        r1 = f1.result()
        r2 = f2.result()

    assert [r1.status_code, r2.status_code] == [200, 200], (
        f"Unexpected concurrent refresh statuses: {[r1.status_code, r2.status_code]}"
    )

    rotators = [r for r in (r1, r2) if r.cookies.get("refresh_token")]
    grace_callers = [r for r in (r1, r2) if not r.cookies.get("refresh_token")]
    assert len(rotators) == 1, "Exactly one concurrent refresh may rotate the refresh_token cookie"
    assert len(grace_callers) == 1, "Concurrent grace caller must not overwrite refresh_token cookie"
    assert "access_token" in grace_callers[0].cookies
    assert grace_callers[0].json().get("csrf_token")

    # Winner's rotated refresh token works cleanly
    follow_up = dev_client.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={rotators[0].cookies['refresh_token']}", "origin": "http://localhost:5173"},
    )
    assert follow_up.status_code == 200


def test_refresh_replay_after_grace_revokes_session_and_clears_cookies(dev_client):
    """Replaying a rotated refresh token outside the grace window revokes the whole session."""
    from datetime import datetime, timedelta, timezone
    from api.core.in_memory_store import in_memory_store
    from api.core.security import hash_token

    login_resp = dev_client.post("/api/auth/google", json={"id_token": "mock:student.25bcs334@sst.scaler.com"})
    assert login_resp.status_code == 200
    r0 = login_resp.cookies["refresh_token"]

    rot = dev_client.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={r0}", "origin": "http://localhost:5173"},
    )
    assert rot.status_code == 200
    r1 = rot.cookies["refresh_token"]
    assert r1 and r1 != r0

    # Expire the grace window for r0
    sess = in_memory_store.sessions[hash_token(r1)]
    sess["previous_token_expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)

    replay = dev_client.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={r0}", "origin": "http://localhost:5173"},
    )
    assert replay.status_code == 401
    set_cookie_hdr = " ".join(replay.headers.get_list("set-cookie"))
    assert "refresh_token=" in set_cookie_hdr
    assert "Max-Age=0" in set_cookie_hdr or "max-age=0" in set_cookie_hdr.lower()

    # The entire session family (including r1) is now revoked
    victim = dev_client.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={r1}", "origin": "http://localhost:5173"},
    )
    assert victim.status_code == 401


def test_expired_or_unknown_refresh_clears_cookies_explicitly(dev_client):
    """401/403 from /api/auth/refresh must actually emit Set-Cookie clearing headers."""
    resp = dev_client.post(
        "/api/auth/refresh",
        headers={"Cookie": "refresh_token=nonexistent_token_abc123", "origin": "http://localhost:5173"},
    )
    assert resp.status_code == 401
    set_cookie_hdr = " ".join(resp.headers.get_list("set-cookie")).lower()
    assert "access_token=" in set_cookie_hdr
    assert "refresh_token=" in set_cookie_hdr
    assert "max-age=0" in set_cookie_hdr


def test_missing_refresh_cookie_does_not_emit_cookie_clearing_headers(dev_client):
    """Missing refresh_token must return 401 without Set-Cookie deletion headers (prevents login race)."""
    resp = dev_client.post(
        "/api/auth/refresh",
        headers={"origin": "http://localhost:5173"},
    )
    assert resp.status_code == 401
    assert resp.headers.get("cache-control") == "no-store"
    assert resp.headers.get_list("set-cookie") == []


def test_concurrent_login_and_unauthenticated_refresh_preserve_login_cookies(dev_client):
    """In-flight missing-cookie /api/auth/refresh 401 must never clear cookies from a newer login."""
    from concurrent.futures import ThreadPoolExecutor
    from api.index import app

    def _do_login():
        c = TestClient(app)
        return c.post("/api/auth/google", json={"id_token": "mock:race.25bcs555@sst.scaler.com"})

    def _do_stale_refresh():
        c = TestClient(app)
        return c.post("/api/auth/refresh", headers={"origin": "http://localhost:5173"})

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_login = pool.submit(_do_login)
        f_refresh = pool.submit(_do_stale_refresh)
        login_res = f_login.result()
        refresh_res = f_refresh.result()

    assert login_res.status_code == 200
    assert login_res.cookies.get("access_token")
    assert login_res.cookies.get("refresh_token")
    assert refresh_res.status_code == 401
    assert refresh_res.headers.get_list("set-cookie") == []


def test_refresh_rate_limit_keyed_by_ip_not_cookie_prefix(dev_client, monkeypatch):
    """Varying refresh_token cookie prefixes must not bypass the refresh rate limiter."""
    captured = []

    async def _fake_rl(request, action, identifier, max_requests, window_seconds):
        captured.append((action, identifier))

    monkeypatch.setattr("api.routes.auth.check_rate_limit_async", _fake_rl)

    for prefix in ("aaaa1111bbbb2222xxxx", "zzzz9999yyyy8888wwww"):
        dev_client.post(
            "/api/auth/refresh",
            headers={"Cookie": f"refresh_token={prefix}", "origin": "http://localhost:5173"},
        )

    assert captured == [("refresh", "refresh_ip"), ("refresh", "refresh_ip")]


def test_delete_account_cleans_private_data_and_anonymizes_threads(dev_client):
    """
    Account deletion deletes private data (user, sessions, bookmarks,
    quizzes, notifications), scrubs vote/report/audit references, deletes leaf comments,
    and redacts/anonymizes comments anchored by peer replies.
    """
    import uuid
    from api.core.database import in_memory_store
    from api.index import app

    note_id = f"test-del-note-{uuid.uuid4().hex[:6]}"
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": note_id,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "TST",
        "topic_title": "Account Deletion Note",
        "summary": "Note for deletion test",
        "sections": [],
        "quiz": {
            "title": "Q",
            "description": "D",
            "estimated_minutes": 5,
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
        "last_updated": "2026-10-27T00:00:00Z",
    })

    client_a = TestClient(app)
    resp_a = client_a.post("/api/auth/google", json={"id_token": f"mock:alice.{uuid.uuid4().hex[:5]}.25bcs101@sst.scaler.com"})
    assert resp_a.status_code == 200
    csrf_a = resp_a.json()["csrf_token"]
    user_a = resp_a.json()["user"]
    id_a = user_a["user_id"]
    uname_a = user_a["username"]

    client_b = TestClient(app)
    resp_b = client_b.post("/api/auth/google", json={"id_token": f"mock:bob.{uuid.uuid4().hex[:5]}.25bcs102@sst.scaler.com"})
    assert resp_b.status_code == 200
    csrf_b = resp_b.json()["csrf_token"]

    try:
        # User A creates bookmark, quiz attempt, parent comment, and leaf comment
        assert client_a.put(f"/api/bookmarks/{note_id}", headers={"x-csrf-token": csrf_a}).status_code in (200, 201)
        assert client_a.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={"selected_answers": {"q1": ["a"]}, "checked_questions": {"q1": True}, "is_completed": True},
            headers={"x-csrf-token": csrf_a},
        ).status_code == 200

        parent_c = client_a.post(f"/api/notes/{note_id}/comments", json={"content": "Alice parent thread"}, headers={"x-csrf-token": csrf_a}).json()
        leaf_c = client_a.post(f"/api/notes/{note_id}/comments", json={"content": "Alice leaf comment"}, headers={"x-csrf-token": csrf_a}).json()

        # Bob replies to Alice's parent comment (creates notification for Alice and anchors parent)
        bob_reply = client_b.post(
            f"/api/notes/{note_id}/comments",
            json={"content": "Bob reply", "parent_id": parent_c["id"]},
            headers={"x-csrf-token": csrf_b},
        ).json()
        bob_root = client_b.post(f"/api/notes/{note_id}/comments", json={"content": "Bob standalone comment"}, headers={"x-csrf-token": csrf_b}).json()

        # Alice votes and reports Bob's standalone comment
        assert client_a.post(f"/api/comments/{bob_root['id']}/vote", json={"action": "upvote"}, headers={"x-csrf-token": csrf_a}).status_code == 200
        assert client_a.post(f"/api/comments/{bob_root['id']}/report", json={"reason": "Off-topic"}, headers={"x-csrf-token": csrf_a}).status_code == 200

        # Seed audit log referencing Alice as moderator and her leaf comment
        in_memory_store.add_audit_log(
            action="approved",
            comment_id=leaf_c["id"],
            moderator_id=id_a,
            moderator_name=user_a["display_name"],
            moderator_role="moderator",
            note_id=note_id,
            comment_content=leaf_c["content"],
            reason="Test log",
        )

        # Delete Account
        del_resp = client_a.delete("/api/users/me", headers={"x-csrf-token": csrf_a})
        assert del_resp.status_code == 204

        # Private user data & profile removed
        assert client_a.get("/api/users/me").status_code == 401
        assert client_b.get(f"/api/users/{uname_a}/profile").status_code == 404
        assert not any(k.startswith(f"{id_a}:") for k in in_memory_store.bookmarks)
        assert not any(k.startswith(f"{id_a}:") for k in in_memory_store.quiz_attempts)
        assert not any(n.get("user_id") == id_a for n in in_memory_store.notifications.values())

        # Leaf comment hard-deleted; parent anonymized/redacted while preserving Bob's reply
        comments = client_b.get(f"/api/notes/{note_id}/comments").json()["comments"]
        by_id = {c["id"]: c for c in comments}
        assert leaf_c["id"] not in by_id
        assert bob_reply["id"] in by_id
        assert parent_c["id"] in by_id
        assert by_id[parent_c["id"]]["content"] == "[Deleted]"
        assert by_id[parent_c["id"]]["user_id"] == "[deleted]"
        assert by_id[parent_c["id"]]["username"] is None

        # Public comments response omits private voter/reporter arrays while Bob's score reflects scrubbing
        assert "upvoted_by" not in by_id[bob_root["id"]]
        assert "reported_by" not in by_id[bob_root["id"]]
        stored_bob = in_memory_store.comments[bob_root["id"]]
        assert id_a not in stored_bob["upvoted_by"]
        assert id_a not in stored_bob["reported_by"]

        # Audit log identity & snippet scrubbed
        matching_logs = [log for log in in_memory_store.audit_logs if log.get("comment_id") == leaf_c["id"]]
        assert matching_logs
        assert matching_logs[0]["moderator_id"] == "[deleted]"
        assert matching_logs[0]["moderator_name"] == "Deleted User"
        assert matching_logs[0]["comment_content"] == "[Deleted]"
    finally:
        in_memory_store.delete_note(note_id)
        for cid in [cid for cid, c in list(in_memory_store.comments.items()) if c.get("note_id") == note_id]:
            del in_memory_store.comments[cid]
        in_memory_store.audit_logs = [log for log in in_memory_store.audit_logs if log.get("note_id") != note_id]


def test_public_profile_filters_recent_comments_by_viewer_permissions(dev_mode):
    """
    Public profile recent_comments must be filtered by the requesting viewer's
    academic term and draft visibility permissions, not the profile owner's permissions.
    """
    import uuid
    from api.index import app
    from api.core.database import in_memory_store

    t1_pub = "test-prof-t1-pub"
    t5_pub = "test-prof-t5-pub"
    t1_draft = "test-prof-t1-draft"
    in_memory_store.save_note({
        "note_id": t1_pub,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Public T1",
        "summary": "Accessible to all years",
        "sections": [],
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })
    in_memory_store.save_note({
        "note_id": t5_pub,
        "term": "Term 5",
        "term_number": 5,
        "subject_code": "ML",
        "topic_title": "Public T5",
        "summary": "Restricted to Year 2+",
        "sections": [],
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })
    in_memory_store.save_note({
        "note_id": t1_draft,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Draft T1",
        "summary": "Unpublished draft note",
        "sections": [],
        "approval_status": "draft",
        "last_updated": "2026-10-27T00:00:00Z",
    })

    owner_client = TestClient(app)
    owner_login = owner_client.post("/api/auth/google", json={"id_token": f"mock:owner.{uuid.uuid4().hex[:5]}.25bcs901@sst.scaler.com"})
    assert owner_login.status_code == 200
    owner_user = owner_login.json()["user"]
    owner_id = owner_user["user_id"]
    owner_uname = owner_user["username"]
    owner_csrf = owner_login.json()["csrf_token"]

    y1_client = TestClient(app)
    assert y1_client.post("/api/auth/google", json={"id_token": f"mock:y1.{uuid.uuid4().hex[:5]}.26bcs902@sst.scaler.com"}).status_code == 200

    y2_client = TestClient(app)
    assert y2_client.post("/api/auth/google", json={"id_token": f"mock:y2.{uuid.uuid4().hex[:5]}.25bcs903@sst.scaler.com"}).status_code == 200

    admin_client = TestClient(app)
    assert admin_client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"}).status_code == 200

    created_cids = []
    try:
        # Owner posts 2 Term 1 comments first, then 5 newer Term 5 comments (tests post-filter slicing)
        for idx in range(2):
            r = owner_client.post(
                f"/api/notes/{t1_pub}/comments",
                json={"content": f"Term 1 visible comment {idx}"},
                headers={"x-csrf-token": owner_csrf},
            )
            assert r.status_code == 201
            in_memory_store.comments[r.json()["id"]]["created_at"] = f"2026-10-01T00:00:0{idx}+00:00"
            created_cids.append(r.json()["id"])

        for idx in range(5):
            r = owner_client.post(
                f"/api/notes/{t5_pub}/comments",
                json={"content": f"Term 5 restricted comment {idx}"},
                headers={"x-csrf-token": owner_csrf},
            )
            assert r.status_code == 201
            in_memory_store.comments[r.json()["id"]]["created_at"] = f"2026-10-02T00:00:0{idx}+00:00"
            created_cids.append(r.json()["id"])

        # Simulate published comments on an unpublished draft note & nonexistent note,
        # plus a quarantined comment on a published note (none should count in global totals).
        c_draft = in_memory_store.add_comment(t1_draft, owner_id, "Draft secret discussion")
        c_draft["created_at"] = "2026-10-03T00:00:01+00:00"
        c_draft["score"] = 25
        c_missing = in_memory_store.add_comment("deleted-note-999", owner_id, "Orphan note discussion")
        c_missing["created_at"] = "2026-10-03T00:00:02+00:00"
        c_missing["score"] = 25
        c_quarantined = in_memory_store.add_comment(t1_pub, owner_id, "Quarantined comment", status="quarantined")
        c_quarantined["created_at"] = "2026-10-03T00:00:03+00:00"
        c_quarantined["score"] = 50
        created_cids.extend([c_draft["id"], c_missing["id"], c_quarantined["id"]])

        # Boost upvotes on published Term 5 comment to reach Helpful Contributor (>= 10) globally
        in_memory_store.comments[created_cids[2]]["score"] = 12

        # 1. Year 1 viewer sees ONLY Term 1 published comments (never Term 5, draft, quarantined, or orphan),
        #    while global total_comments (2 + 5 = 7), total_upvotes (12), and badges stay invariant.
        y1_prof = y1_client.get(f"/api/users/{owner_uname}/profile")
        assert y1_prof.status_code == 200
        y1_body = y1_prof.json()
        assert y1_body["total_comments"] == 7
        assert y1_body["total_upvotes"] == 12
        assert "⭐ Helpful Contributor" in y1_body["badges"]
        y1_recent = y1_body["recent_comments"]
        assert len(y1_recent) == 2
        assert all(rc["note_id"] == t1_pub for rc in y1_recent)
        assert "Term 5 restricted" not in y1_prof.text
        assert "Draft secret" not in y1_prof.text
        assert "Orphan note" not in y1_prof.text
        assert "Quarantined comment" not in y1_prof.text

        # 2. Year 2 viewer sees identical global stats/badges and Term 5 recent comments (never draft/quarantined/orphan)
        y2_prof = y2_client.get(f"/api/users/{owner_uname}/profile")
        assert y2_prof.status_code == 200
        y2_body = y2_prof.json()
        assert y2_body["total_comments"] == 7
        assert y2_body["total_upvotes"] == 12
        assert y2_body["badges"] == y1_body["badges"]
        y2_recent = y2_body["recent_comments"]
        assert len(y2_recent) == 5
        assert {rc["note_id"] for rc in y2_recent}.issubset({t1_pub, t5_pub})
        assert "Draft secret" not in y2_prof.text
        assert "Orphan note" not in y2_prof.text
        assert "Quarantined comment" not in y2_prof.text

        # 3. Moderator/admin sees identical global totals (excluding drafts/quarantined/deleted)
        admin_prof = admin_client.get(f"/api/users/{owner_uname}/profile")
        assert admin_prof.status_code == 200
        admin_body = admin_prof.json()
        assert admin_body["total_comments"] == 7
        assert admin_body["total_upvotes"] == 12
        assert admin_body["badges"] == y1_body["badges"]
        admin_note_ids = {rc["note_id"] for rc in admin_body["recent_comments"]}
        assert t1_draft in admin_note_ids
        assert "deleted-note-999" not in admin_note_ids
        assert "Quarantined comment" not in admin_prof.text
    finally:
        for nid in (t1_pub, t5_pub, t1_draft):
            in_memory_store.delete_note(nid)
        for cid in created_cids:
            in_memory_store.comments.pop(cid, None)


def test_auth_async_rate_limiter_invoked_once_and_propagates_429_and_503(dev_client, monkeypatch):
    """
    Phase 1 regression: auth endpoints call check_rate_limit_async directly without
    swallowing exceptions or retrying rejected requests.
    """
    from fastapi import HTTPException
    from api.core import rate_limiter
    import api.routes.auth as auth_routes

    assert not hasattr(auth_routes, "check_rate_limit")

    # 1. Verify allowed requests increment rate limit counter exactly once (not twice)
    rate_limiter._local_rate_limit_store.clear()
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
    monkeypatch.setattr(settings, "RATE_LIMIT_NONCE_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_NONCE_WINDOW", 60)

    call_count = 0
    real_check = rate_limiter.check_rate_limit_async

    async def counting_check(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return await real_check(*args, **kwargs)

    monkeypatch.setattr(auth_routes, "check_rate_limit_async", counting_check)

    assert dev_client.get("/api/auth/nonce").status_code == 200
    assert dev_client.get("/api/auth/nonce").status_code == 200
    assert call_count == 2

    # 3rd request hits 429 and is NOT retried
    blocked = dev_client.get("/api/auth/nonce")
    assert blocked.status_code == 429
    assert blocked.json()["error"] == "TOO_MANY_REQUESTS"
    assert call_count == 3

    # 2. Verify explicit 429 from async limiter propagates unchanged with 1 call
    async def raise_429(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        raise HTTPException(status_code=429, detail="Too many requests for test.")

    monkeypatch.setattr(auth_routes, "check_rate_limit_async", raise_429)
    call_count = 0
    r429 = dev_client.post("/api/auth/refresh", headers={"Cookie": "refresh_token=tok_123"})
    assert r429.status_code == 429
    assert r429.json()["error"] == "TOO_MANY_REQUESTS"
    assert call_count == 1

    # 3. Verify explicit 503 from async limiter propagates unchanged with 1 call
    async def raise_503(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        raise HTTPException(status_code=503, detail="Rate limit service temporarily unavailable.")

    monkeypatch.setattr(auth_routes, "check_rate_limit_async", raise_503)
    call_count = 0
    r503 = dev_client.post("/api/auth/google", json={"id_token": "real-google-token"})
    assert r503.status_code == 503
    assert r503.json()["error"] == "SERVICE_UNAVAILABLE"
    assert call_count == 1


def test_csrf_missing_subject_and_logout_with_expired_access_token(dev_client):
    """
    Phase 3 regression:
    - Authenticated mutations / logout cannot bypass CSRF subject checks when subject is missing.
    - Cross-user CSRF on logout is rejected with 403.
    - Valid logout with an expired/missing access_token but valid refresh_token + CSRF token succeeds.
    """
    from api.index import app

    client_a = TestClient(app)
    resp_a = client_a.post("/api/auth/google", json={"id_token": "mock:logout_a.25bcs101@sst.scaler.com"})
    assert resp_a.status_code == 200
    csrf_a = resp_a.json()["csrf_token"]
    refresh_a = resp_a.cookies["refresh_token"]

    client_b = TestClient(app)
    resp_b = client_b.post("/api/auth/google", json={"id_token": "mock:logout_b.25bcs102@sst.scaler.com"})
    assert resp_b.status_code == 200
    csrf_b = resp_b.json()["csrf_token"]

    # 1. Unauthenticated logout with valid CSRF token but no cookies -> 403
    anon_client = TestClient(app)
    anon_logout = anon_client.post("/api/auth/logout", headers={"x-csrf-token": csrf_a})
    assert anon_logout.status_code == 403

    # 2. Cross-user CSRF on logout -> 403
    cross_client = TestClient(app)
    cross_client.cookies.set("refresh_token", refresh_a)
    cross_logout = cross_client.post("/api/auth/logout", headers={"x-csrf-token": csrf_b})
    assert cross_logout.status_code == 403

    # 3. Valid logout when 15-min access_token cookie is absent/expired but refresh_token is active -> 204
    refresh_only_client = TestClient(app)
    refresh_only_client.cookies.set("refresh_token", refresh_a)
    ok_logout = refresh_only_client.post("/api/auth/logout", headers={"x-csrf-token": csrf_a})
    assert ok_logout.status_code == 204
    assert refresh_only_client.post("/api/auth/refresh").status_code == 401


def test_avatar_url_validation_and_legacy_fallback(dev_client, monkeypatch):
    """
    Phase 3 regression:
    - Accepts valid https:// avatar URLs.
    - Accepts None and empty string to clear avatar_url.
    - Rejects javascript:, data:, file:, http:, embedded credentials, and malformed URLs with 422.
    - Strips unsafe external OAuth pictures before storing and degrades legacy invalid DB values safely.
    """
    from google.oauth2 import id_token as google_id_token
    from api.core.database import in_memory_store
    from api.index import app

    client = TestClient(app)
    login_resp = client.post("/api/auth/google", json={"id_token": "mock:avatar_user.25bcs103@sst.scaler.com"})
    assert login_resp.status_code == 200
    csrf = login_resp.json()["csrf_token"]
    uname = login_resp.json()["user"]["username"]
    uid = login_resp.json()["user"]["user_id"]

    # 1. Valid HTTPS URL accepted
    ok_resp = client.patch(
        "/api/users/me",
        json={"avatar_url": "https://cdn.example.com/avatars/student.png"},
        headers={"x-csrf-token": csrf},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["avatar_url"] == "https://cdn.example.com/avatars/student.png"

    # 2. Empty string clears avatar_url even when sent alone
    clear_empty = client.patch(
        "/api/users/me",
        json={"avatar_url": ""},
        headers={"x-csrf-token": csrf},
    )
    assert clear_empty.status_code == 200
    assert clear_empty.json()["avatar_url"] is None

    # Set again, then clear with null
    assert client.patch(
        "/api/users/me",
        json={"avatar_url": "https://cdn.example.com/avatars/student2.png"},
        headers={"x-csrf-token": csrf},
    ).status_code == 200
    clear_null = client.patch(
        "/api/users/me",
        json={"avatar_url": None},
        headers={"x-csrf-token": csrf},
    )
    assert clear_null.status_code == 200
    assert clear_null.json()["avatar_url"] is None

    # 3. Dangerous / non-HTTPS / credentialed / malformed URLs rejected with 422
    for bad_url in (
        "javascript:alert(1)",
        "data:image/svg+xml,<svg onload=alert(1)>",
        "file:///etc/passwd",
        "http://cdn.example.com/avatar.png",
        "https://user:pass@cdn.example.com/avatar.png",
        "https://localhost",
        "not-a-valid-url",
    ):
        bad_resp = client.patch(
            "/api/users/me",
            json={"avatar_url": bad_url},
            headers={"x-csrf-token": csrf},
        )
        assert bad_resp.status_code == 422, f"Expected 422 for {bad_url!r}, got {bad_resp.status_code}"

    # 4. Legacy invalid value stored directly in persistence renders safely as None
    in_memory_store.users[uid]["avatar_url"] = "javascript:alert(1)"
    me_resp = client.get("/api/users/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["avatar_url"] is None
    pub_resp = client.get(f"/api/users/{uname}/profile")
    assert pub_resp.status_code == 200
    assert pub_resp.json()["avatar_url"] is None

    # 5. Unsafe external Google OAuth picture is stripped before saving
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "real-google-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", False)
    nonce = client.get("/api/auth/nonce").json()["nonce"]

    def fake_verify(token_str, request_adapter, audience):
        return {
            "sub": "google_sub_bad_pic",
            "iss": "https://accounts.google.com",
            "email": "badpic.25bcs104@sst.scaler.com",
            "email_verified": True,
            "hd": "sst.scaler.com",
            "name": "Bad Pic Student",
            "picture": "http://insecure.example.com/pic.png",
            "nonce": nonce,
        }

    monkeypatch.setattr(google_id_token, "verify_oauth2_token", fake_verify)
    oauth_resp = client.post("/api/auth/google", json={"id_token": "signed-tok", "nonce": nonce})
    assert oauth_resp.status_code == 200
    assert oauth_resp.json()["user"]["avatar_url"] is None


def test_profile_update_rate_limit_and_username_conflict(dev_client, monkeypatch):
    """PATCH /api/users/me returns 409 on duplicate username and 429 when exceeding rate limit."""
    from api.core.rate_limiter import _local_rate_limit_store
    from api.index import app

    _local_rate_limit_store.clear()

    client_a = TestClient(app)
    resp_a = client_a.post("/api/auth/google", json={"id_token": "mock:prof_a.25bcs301@sst.scaler.com"})
    assert resp_a.status_code == 200
    csrf_a = resp_a.json()["csrf_token"]

    client_b = TestClient(app)
    resp_b = client_b.post("/api/auth/google", json={"id_token": "mock:prof_b.25bcs302@sst.scaler.com"})
    assert resp_b.status_code == 200
    csrf_b = resp_b.json()["csrf_token"]

    taken_name = "taken_handle_409"
    assert client_a.patch("/api/users/me", json={"username": taken_name}, headers={"x-csrf-token": csrf_a}).status_code == 200
    conflict = client_b.patch("/api/users/me", json={"username": taken_name}, headers={"x-csrf-token": csrf_b})
    assert conflict.status_code == 409
    assert conflict.json()["error"] == "CONFLICT"

    _local_rate_limit_store.clear()
    monkeypatch.setattr(settings, "RATE_LIMIT_PROFILE_UPDATE_MAX", 2)
    assert client_a.patch("/api/users/me", json={"display_name": "Alpha One"}, headers={"x-csrf-token": csrf_a}).status_code == 200
    assert client_a.patch("/api/users/me", json={"display_name": "Alpha Two"}, headers={"x-csrf-token": csrf_a}).status_code == 200
    limited = client_a.patch("/api/users/me", json={"display_name": "Alpha Three"}, headers={"x-csrf-token": csrf_a})
    assert limited.status_code == 429


def test_login_rate_limiting_separates_ip_flood_and_verified_sub(dev_client, monkeypatch):
    """
    Invalid login tokens are rate-limited by IP (not arbitrary id_token prefixes),
    and valid logins are additionally rate-limited by verified Google sub across IPs.
    """
    from google.oauth2 import id_token as google_id_token
    from api.core.rate_limiter import _local_rate_limit_store

    _local_rate_limit_store.clear()
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "real-cid.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", False)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_WINDOW", 60)

    def _reject_token(*args, **kwargs):
        raise ValueError("Invalid token signature")

    monkeypatch.setattr(google_id_token, "verify_oauth2_token", _reject_token)

    # 1. Invalid tokens from same IP with different token prefixes share IP budget and hit 429 on 3rd
    for idx in range(2):
        r = dev_client.post(
            "/api/auth/google",
            json={"id_token": f"bad-prefix-{idx}-token"},
            headers={"x-vercel-forwarded-for": "198.51.100.10"},
        )
        assert r.status_code == 401
    blocked_ip = dev_client.post(
        "/api/auth/google",
        json={"id_token": "completely-different-prefix-token"},
        headers={"x-vercel-forwarded-for": "198.51.100.10"},
    )
    assert blocked_ip.status_code == 429

    # 2. Valid tokens for the same verified sub from rotating IPs hit verified-user limiter on 3rd
    _local_rate_limit_store.clear()
    nonces = [dev_client.get("/api/auth/nonce").json()["nonce"] for _ in range(3)]

    def _accept_token(token_str, adapter, audience):
        idx = int(token_str.rsplit("-", 1)[-1])
        return {
            "sub": "verified_stable_google_sub",
            "iss": "https://accounts.google.com",
            "email": "ratelimit.25bcs888@sst.scaler.com",
            "email_verified": True,
            "hd": "sst.scaler.com",
            "name": "Rate Limit Student",
            "nonce": nonces[idx],
        }

    monkeypatch.setattr(google_id_token, "verify_oauth2_token", _accept_token)

    for idx, ip in enumerate(("203.0.113.1", "203.0.113.2")):
        ok = dev_client.post(
            "/api/auth/google",
            json={"id_token": f"valid-jwt-prefix-{idx}-{idx}", "nonce": nonces[idx]},
            headers={"x-vercel-forwarded-for": ip},
        )
        assert ok.status_code == 200

    blocked_sub = dev_client.post(
        "/api/auth/google",
        json={"id_token": "valid-jwt-prefix-new-2", "nonce": nonces[2]},
        headers={"x-vercel-forwarded-for": "203.0.113.3"},
    )
    assert blocked_sub.status_code == 429


def test_spoofed_vercel_forwarded_for_ignored_outside_vercel(dev_client, monkeypatch):
    """Outside Vercel (`VERCEL` unset), spoofed x-vercel-forwarded-for headers do not bypass IP limits."""
    from google.oauth2 import id_token as google_id_token
    from api.core.rate_limiter import _local_rate_limit_store

    _local_rate_limit_store.clear()
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "real-cid.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", False)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_MAX", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_WINDOW", 60)
    monkeypatch.setattr(
        google_id_token,
        "verify_oauth2_token",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("bad token")),
    )

    for idx, fake_ip in enumerate(("198.51.100.1", "198.51.100.2")):
        res = dev_client.post(
            "/api/auth/google",
            json={"id_token": f"bad-{idx}"},
            headers={"x-vercel-forwarded-for": fake_ip},
        )
        assert res.status_code == 401

    blocked = dev_client.post(
        "/api/auth/google",
        json={"id_token": "bad-3"},
        headers={"x-vercel-forwarded-for": "198.51.100.3"},
    )
    assert blocked.status_code == 429






