import json
import logging
import re
from fastapi.testclient import TestClient

from api.core.database import ensure_in_memory_seeded, in_memory_store
from api.index import app

_SERVER_TIMING_RE = re.compile(r"([a-zA-Z_]+);dur=([0-9]+\.[0-9]+)")


def _parse_server_timing(header_value: str) -> dict[str, float]:
    return {name: float(val) for name, val in _SERVER_TIMING_RE.findall(header_value or "")}


def _login_student_headers(client: TestClient, email: str = "timing.25bcs10001@sst.scaler.com") -> dict[str, str]:
    nonce = client.get("/api/auth/nonce").json()["nonce"]
    res = client.post(
        "/api/auth/google",
        json={"id_token": f"mock:{email}", "nonce": nonce},
    )
    assert res.status_code == 200, res.text
    token = res.cookies.get("access_token")
    assert token
    return {"Authorization": f"Bearer {token}", "Cookie": f"access_token={token}"}


def test_server_timing_headers_and_safe_logs(caplog):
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
                "/api/notes/cn-t5-l02/scratchpad",
            ):
                resp = client.get(path, headers=headers)
                assert resp.status_code == 200
                req_id = resp.headers.get("X-Request-ID")
                st_header = resp.headers.get("Server-Timing")
                assert req_id
                assert st_header

                metrics = _parse_server_timing(st_header)
                for expected_key in ("auth", "db", "ser", "app", "total"):
                    assert expected_key in metrics, f"Missing {expected_key} in {st_header}"
                    assert metrics[expected_key] >= 0.0

        http_logs = []
        for rec in caplog.records:
            if rec.name == "api.main" and '"http_request"' in rec.getMessage():
                http_logs.append(json.loads(rec.getMessage()))
                raw_msg = rec.getMessage()
                assert jwt_token not in raw_msg
                assert secret_email not in raw_msg
                assert "access_token=" not in raw_msg

        logged_paths = {entry["path"] for entry in http_logs}
        assert "/api/notes/cn-t5-l02" in logged_paths
        assert "/api/notes/cn-t5-l02/comments" in logged_paths
        assert "/api/notes/cn-t5-l02/scratchpad" in logged_paths
        for entry in http_logs:
            assert entry["request_id"]
            assert isinstance(entry["timings"], dict)
            assert "total" in entry["timings"]
