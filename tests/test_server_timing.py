from dataclasses import replace
import json
import logging
import re
import threading
import time
from fastapi.testclient import TestClient

from api.core.config import settings
from api.core.database import ensure_in_memory_seeded, in_memory_store
from api.core.security import create_access_jwt
from api.index import app
from api.repositories import get_repositories

_SERVER_TIMING_RE = re.compile(r"([a-zA-Z_]+);dur=([0-9]+\.[0-9]+)")
_EXPECTED_METRIC_KEYS = ("db_user", "db_note", "db_wait", "auth_work", "ser", "app", "total")


def _parse_server_timing(header_value: str) -> dict[str, float]:
    return {name: float(val) for name, val in _SERVER_TIMING_RE.findall(header_value or "")}


def _login_student_headers(
    client: TestClient,
    email: str = "timing.25bcs10001@sst.scaler.com",
) -> dict[str, str]:
    nonce = client.get("/api/auth/nonce").json()["nonce"]
    res = client.post(
        "/api/auth/google",
        json={"id_token": f"mock:{email}", "nonce": nonce},
    )
    assert res.status_code == 200, res.text
    token = res.cookies.get("access_token")
    assert token
    return {"Authorization": f"Bearer {token}", "Cookie": f"access_token={token}"}


def _seed_timing_student(email: str = "timing.25bcs10001@sst.scaler.com") -> tuple[str, dict[str, str]]:
    in_memory_store.users.clear()
    in_memory_store.sub_to_id.clear()
    in_memory_store.username_to_id.clear()
    ensure_in_memory_seeded(in_memory_store)
    sub = f"timing_sub_{int(time.time() * 1000)}"
    in_memory_store.upsert_user(sub, email, "Timing Test User")
    jwt_token = create_access_jwt(sub=sub, email=email, role="student")
    return sub, {"Authorization": f"Bearer {jwt_token}"}


def test_dev_server_timing_enabled_with_granular_metrics_and_safe_logs(caplog, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ENABLE_SERVER_TIMING", None)
    monkeypatch.setattr(settings, "SERVER_TIMING_DEBUG_TOKEN", "")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)

    in_memory_store.users.clear()
    in_memory_store.sub_to_id.clear()
    in_memory_store.username_to_id.clear()
    ensure_in_memory_seeded(in_memory_store)
    secret_email = "timing.25bcs10001@sst.scaler.com"

    with TestClient(app) as client:
        headers = _login_student_headers(client, email=secret_email)
        jwt_token = headers["Authorization"].split(" ", 1)[1]

        caplog.clear()
        with caplog.at_level(logging.INFO, logger="api.main"):
            for path in (
                "/api/notes/cn-t5-l02",
                "/api/notes/cn-t5-l02/comments?sort=top",
                "/api/notes/cn-t5-l02/quiz/attempt",
            ):
                resp = client.get(path, headers={**headers, "X-Request-ID": "req-timing-dev-01"})
                assert resp.status_code == 200
                assert resp.headers.get("X-Request-ID") == "req-timing-dev-01"

                st_header = resp.headers.get("Server-Timing")
                assert st_header
                metrics = _parse_server_timing(st_header)
                assert set(metrics.keys()) == set(_EXPECTED_METRIC_KEYS), st_header
                assert "auth" not in metrics
                assert "db" not in metrics
                for key in _EXPECTED_METRIC_KEYS:
                    assert metrics[key] >= 0.0

        http_logs = []
        for rec in caplog.records:
            if rec.name == "api.main" and '"http_request"' in rec.getMessage():
                raw_msg = rec.getMessage()
                assert jwt_token not in raw_msg
                assert secret_email not in raw_msg
                assert "access_token=" not in raw_msg
                http_logs.append(json.loads(raw_msg))

        logged_paths = {entry["path"] for entry in http_logs}
        assert "/api/notes/cn-t5-l02" in logged_paths
        assert "/api/notes/cn-t5-l02/comments" in logged_paths
        assert "/api/notes/cn-t5-l02/quiz/attempt" in logged_paths
        for entry in http_logs:
            assert entry["request_id"] == "req-timing-dev-01"
            assert set(entry["timings"].keys()) == set(_EXPECTED_METRIC_KEYS)


def test_production_server_timing_exposure_controls_and_secret_safety(caplog, monkeypatch):
    secret_email = "prod.timing.25bcs10002@sst.scaler.com"
    _, auth_headers = _seed_timing_student(email=secret_email)
    real_repos = get_repositories()
    app.dependency_overrides[get_repositories] = lambda: real_repos

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "ENABLE_SERVER_TIMING", None)
    monkeypatch.setattr(settings, "SERVER_TIMING_DEBUG_TOKEN", "")

    secret_token = "s3cr3t-bench-debug-token-998877"
    wrong_token = "wrong-debug-token-112233"

    try:
        client = TestClient(app)

        # 1. Production disables Server-Timing by default while preserving X-Request-ID & internal logs
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="api.main"):
            normal_resp = client.get(
                "/api/notes/cn-t5-l02",
                headers={**auth_headers, "X-Request-ID": "prod-req-001"},
            )
            assert normal_resp.status_code == 200
            assert normal_resp.headers.get("X-Request-ID") == "prod-req-001"
            assert "Server-Timing" not in normal_resp.headers

            # 2. Empty / unconfigured debug token never authorizes X-Debug-Timing
            unconfigured_resp = client.get(
                "/api/notes/cn-t5-l02",
                headers={**auth_headers, "X-Debug-Timing": "anything"},
            )
            assert unconfigured_resp.status_code == 200
            assert "Server-Timing" not in unconfigured_resp.headers
            assert unconfigured_resp.headers.get("X-Request-ID")

            monkeypatch.setattr(settings, "SERVER_TIMING_DEBUG_TOKEN", "   ")
            whitespace_resp = client.get(
                "/api/notes/cn-t5-l02",
                headers={**auth_headers, "X-Debug-Timing": "   "},
            )
            assert whitespace_resp.status_code == 200
            assert "Server-Timing" not in whitespace_resp.headers

            # 3. Configured debug token: valid header exposes ONLY for that request
            monkeypatch.setattr(settings, "SERVER_TIMING_DEBUG_TOKEN", secret_token)
            monkeypatch.setattr(settings, "ENABLE_SERVER_TIMING", False)

            debug_resp = client.get(
                "/api/notes/cn-t5-l02",
                headers={
                    **auth_headers,
                    "X-Debug-Timing": secret_token,
                    "X-Request-ID": "prod-req-debug-002",
                },
            )
            assert debug_resp.status_code == 200
            assert debug_resp.headers.get("X-Request-ID") == "prod-req-debug-002"
            assert "Server-Timing" in debug_resp.headers
            debug_metrics = _parse_server_timing(debug_resp.headers["Server-Timing"])
            assert set(debug_metrics.keys()) == set(_EXPECTED_METRIC_KEYS)

            # Immediately subsequent normal request must NOT receive Server-Timing
            follow_up_resp = client.get("/api/notes/cn-t5-l02", headers=auth_headers)
            assert follow_up_resp.status_code == 200
            assert "Server-Timing" not in follow_up_resp.headers

            # Wrong debug token does NOT expose Server-Timing
            wrong_resp = client.get(
                "/api/notes/cn-t5-l02",
                headers={**auth_headers, "X-Debug-Timing": wrong_token},
            )
            assert wrong_resp.status_code == 200
            assert "Server-Timing" not in wrong_resp.headers

            # Debug exposure is independent of user role claims (admin still denied without secret token)
            admin_sub = f"timing_admin_{int(time.time() * 1000)}"
            in_memory_store.upsert_user(
                admin_sub, "timing.admin@sst.scaler.com", "Timing Admin", is_special=True
            )
            admin_jwt = create_access_jwt(
                sub=admin_sub, email="timing.admin@sst.scaler.com", role="admin"
            )
            admin_resp = client.get(
                "/api/notes/cn-t5-l02",
                headers={"Authorization": f"Bearer {admin_jwt}"},
            )
            assert admin_resp.status_code == 200
            assert "Server-Timing" not in admin_resp.headers

            # Also ensure error responses never leak or echo the token
            unauth_err = client.get(
                "/api/notes/cn-t5-l02",
                headers={"X-Debug-Timing": wrong_token},
            )
            assert unauth_err.status_code == 401
            assert "Server-Timing" not in unauth_err.headers
            assert secret_token not in unauth_err.text
            assert wrong_token not in unauth_err.text

            # 5. Explicit global opt-in ENABLE_SERVER_TIMING=True exposes on normal responses
            monkeypatch.setattr(settings, "ENABLE_SERVER_TIMING", True)
            opt_in_resp = client.get("/api/notes/cn-t5-l02", headers=auth_headers)
            assert opt_in_resp.status_code == 200
            assert "Server-Timing" in opt_in_resp.headers

        # Verify internal timing logs were emitted for production requests without leaking secrets
        http_logs = []
        for rec in caplog.records:
            msg = rec.getMessage()
            assert secret_token not in msg
            assert wrong_token not in msg
            assert secret_email not in msg
            if rec.name == "api.main" and '"http_request"' in msg:
                http_logs.append(json.loads(msg))

        assert len(http_logs) >= 6
        for entry in http_logs:
            assert entry["request_id"]
            assert set(entry["timings"].keys()) == set(_EXPECTED_METRIC_KEYS)
    finally:
        app.dependency_overrides.pop(get_repositories, None)


def test_concurrent_user_and_note_timings_are_independent_and_not_summed(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ENABLE_SERVER_TIMING", None)

    _, auth_headers = _seed_timing_student(email="concurrent.25bcs10003@sst.scaler.com")
    real_repos = get_repositories()
    barrier = threading.Barrier(2, timeout=2.0)

    class TimedUsersRepo:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def get_by_sub(self, google_sub: str):
            barrier.wait()
            time.sleep(0.06)
            return self._inner.get_by_sub(google_sub)

    class TimedNotesRepo:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def get_by_id(self, note_id: str):
            barrier.wait()
            time.sleep(0.09)
            return self._inner.get_by_id(note_id)

        def get_access_meta(self, note_id: str):
            barrier.wait()
            time.sleep(0.09)
            return self._inner.get_access_meta(note_id)

    timed_bundle = replace(
        real_repos,
        users=TimedUsersRepo(real_repos.users),
        notes=TimedNotesRepo(real_repos.notes),
    )
    app.dependency_overrides[get_repositories] = lambda: timed_bundle

    try:
        client = TestClient(app)

        # Full note lookup (get_by_id)
        resp_note = client.get("/api/notes/cn-t5-l02", headers=auth_headers)
        assert resp_note.status_code == 200
        m_note = _parse_server_timing(resp_note.headers["Server-Timing"])
        assert m_note["db_user"] >= 45.0
        assert m_note["db_note"] >= 70.0
        assert m_note["db_wait"] >= 70.0
        assert m_note["db_wait"] < (m_note["db_user"] + m_note["db_note"] - 20.0)
        assert m_note["auth_work"] < 30.0
        assert abs((m_note["auth_work"] + m_note["db_wait"] + m_note["ser"] + m_note["app"]) - m_note["total"]) <= 0.1

        # Metadata-only concurrent lookup (get_access_meta via comments)
        barrier.reset()
        resp_comm = client.get("/api/notes/cn-t5-l02/comments?sort=top", headers=auth_headers)
        assert resp_comm.status_code == 200
        m_comm = _parse_server_timing(resp_comm.headers["Server-Timing"])
        assert m_comm["db_user"] >= 45.0
        assert m_comm["db_note"] >= 70.0
        assert m_comm["db_wait"] >= 70.0
        assert m_comm["db_wait"] < (m_comm["db_user"] + m_comm["db_note"] - 20.0)
        assert m_comm["auth_work"] < 30.0
        assert abs((m_comm["auth_work"] + m_comm["db_wait"] + m_comm["ser"] + m_comm["app"]) - m_comm["total"]) <= 0.1
    finally:
        app.dependency_overrides.pop(get_repositories, None)


def test_get_current_student_sequential_path_does_not_double_count_db(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ENABLE_SERVER_TIMING", None)

    _, auth_headers = _seed_timing_student(email="seq.25bcs10004@sst.scaler.com")
    real_repos = get_repositories()

    class SlowUsersRepo:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def get_by_sub(self, google_sub: str):
            time.sleep(0.06)
            return self._inner.get_by_sub(google_sub)

    slow_bundle = replace(real_repos, users=SlowUsersRepo(real_repos.users))
    app.dependency_overrides[get_repositories] = lambda: slow_bundle
    monkeypatch.setattr("api.core.dependencies.get_repositories", lambda: slow_bundle)

    try:
        client = TestClient(app)
        resp = client.get("/api/notes", headers=auth_headers)
        assert resp.status_code == 200
        metrics = _parse_server_timing(resp.headers["Server-Timing"])
        assert metrics["db_user"] >= 45.0
        assert metrics["db_note"] == 0.0
        assert metrics["db_wait"] >= 45.0
        assert abs(metrics["db_wait"] - metrics["db_user"]) < 5.0
        assert metrics["auth_work"] < 30.0
        assert abs((metrics["auth_work"] + metrics["db_wait"] + metrics["ser"] + metrics["app"]) - metrics["total"]) <= 0.1
    finally:
        app.dependency_overrides.pop(get_repositories, None)
