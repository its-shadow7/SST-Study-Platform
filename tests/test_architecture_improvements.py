"""Unit and integration tests for modular architecture improvements."""
import asyncio
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient

from api.core.config import Settings, settings
from api.core.database import get_db_or_fail
from api.core.moderation_providers import (
    CompositeModerationPipeline,
    SpamHeuristicProvider,
)
from api.core.security import create_access_jwt, extract_batch_info
from api.index import app, lifespan
from api.schemas.note import NoteDocument


def test_curriculum_config_endpoint():
    client = TestClient(app)
    resp = client.get("/api/curriculum/config")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_terms"] == settings.TOTAL_TERMS
    assert data["terms_per_year"] == settings.TERMS_PER_YEAR
    assert data["academic_start_month"] == settings.ACADEMIC_START_MONTH
    assert data["allowed_domain"]


def test_extract_batch_info_respects_dynamic_settings(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_ALLOWED_HD", "example.edu")
    monkeypatch.setattr(settings, "TOTAL_TERMS", 12)
    monkeypatch.setattr(settings, "TERMS_PER_YEAR", 3)
    monkeypatch.setattr(settings, "ACADEMIC_START_MONTH", 7)

    ref = datetime(2026, 8, 1, tzinfo=timezone.utc)
    # Batch 25 in Aug 2026 -> Year 2 -> min(12, 2 * 3) = 6
    info = extract_batch_info("alex.25cs001@example.edu", ref_date=ref)
    assert info is not None
    assert info["batch_year"] == 2025
    assert info["year_of_study"] == 2
    assert info["max_allowed_term"] == 6
    assert len(info["allowed_terms"]) == 6

    # Old hardcoded domain should no longer match when GOOGLE_ALLOWED_HD changed
    assert extract_batch_info("alex.25cs001@sst.scaler.com", ref_date=ref) is None


def test_note_document_normalizes_legacy_and_canonical_quiz():
    legacy_note = NoteDocument(
        note_id="test-legacy-quiz-norm",
        term="Term 3",
        subject_code="CS",
        topic_title="Legacy Quiz Normalization",
        summary="Validates schema normalization",
        last_updated="2026-10-01T00:00:00Z",
        quiz=[
            {
                "question_id": "q1",
                "question": "What is 2+2?",
                "options": [{"id": "A", "text": "4"}],
                "correct_answer": ["A"],
                "multi_select": False,
            }
        ],
    )
    assert legacy_note.term_number == 3
    assert legacy_note.quiz is not None
    assert legacy_note.quiz.questions[0].id == "q1"
    assert legacy_note.quiz.questions[0].correctOptionIds == ["A"]
    assert legacy_note.quiz.questions[0].type == "single_choice"


def test_pluggable_moderation_pipeline_deduplicates_reasons():
    class CustomKeywordProvider:
        name = "custom_keyword"

        async def evaluate(self, text: str):
            return ["spam/promotional", "custom/policy"] if "bannedword" in text else []

    pipeline = CompositeModerationPipeline(
        [SpamHeuristicProvider(), CustomKeywordProvider()]
    )
    reasons = asyncio.run(pipeline.evaluate("free crypto bannedword"))
    assert reasons == ["spam/promotional", "custom/policy"]


def test_settings_production_invariant_validation():
    import base64
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    from scripts.generate_keys import generate_keys

    def _encode_pair(priv_obj):
        priv_pem = priv_obj.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        pub_pem = priv_obj.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        return base64.b64encode(priv_pem).decode("ascii"), base64.b64encode(pub_pem).decode("ascii")

    dev_cfg = Settings(ENVIRONMENT="development", APP_ORIGIN="http://localhost:5173")
    assert dev_cfg.validate_production_invariants() == []

    prod_cfg = Settings(
        ENVIRONMENT="production",
        JWT_PRIVATE_KEY_B64="priv",
        JWT_PUBLIC_KEY_B64="pub",
        MONGODB_URI="   ",
        ALLOW_DEV_MOCK_LOGIN=True,
        COOKIE_SECURE=False,
        APP_ORIGIN="http://localhost:5173",
    )
    missing = prod_cfg.validate_production_invariants()
    assert any("JWT_PRIVATE_KEY_B64/JWT_PUBLIC_KEY_B64" in m for m in missing)
    assert "MONGODB_URI" in missing
    assert "GOOGLE_CLIENT_ID" in missing
    assert any("COOKIE_SECURE" in m for m in missing)
    assert any("ALLOW_DEV_MOCK_LOGIN" in m for m in missing)
    assert any("APP_ORIGIN" in m for m in missing)

    priv_1, pub_1 = generate_keys()
    _priv_2, pub_2 = generate_keys()

    base_valid = dict(
        ENVIRONMENT="production",
        JWT_PRIVATE_KEY_B64=priv_1,
        JWT_PUBLIC_KEY_B64=pub_1,
        MONGODB_URI="mongodb+srv://user:pass@cluster.mongodb.net/db",
        UPSTASH_REDIS_REST_URL="https://redis.upstash.io",
        UPSTASH_REDIS_REST_TOKEN="token",
        GOOGLE_CLIENT_ID="client-id.apps.googleusercontent.com",
        COOKIE_SECURE=True,
        ALLOW_DEV_MOCK_LOGIN=False,
        APP_ORIGIN="https://study.sst.dev",
    )

    # Valid 2048-bit key + HTTPS origin passes
    assert Settings(**base_valid).validate_production_invariants() == []

    # Valid larger (3072-bit) RSA key passes
    priv_3072, pub_3072 = _encode_pair(rsa.generate_private_key(public_exponent=65537, key_size=3072))
    assert Settings(**{**base_valid, "JWT_PRIVATE_KEY_B64": priv_3072, "JWT_PUBLIC_KEY_B64": pub_3072}).validate_production_invariants() == []

    # 1024-bit RSA key is rejected
    priv_1024, pub_1024 = _encode_pair(rsa.generate_private_key(public_exponent=65537, key_size=1024))
    err_1024 = Settings(**{**base_valid, "JWT_PRIVATE_KEY_B64": priv_1024, "JWT_PUBLIC_KEY_B64": pub_1024}).validate_production_invariants()
    assert any("at least 2048 bits" in e for e in err_1024)

    # Mismatched public/private keys are rejected
    err_mismatch = Settings(**{**base_valid, "JWT_PUBLIC_KEY_B64": pub_2}).validate_production_invariants()
    assert any("do not match" in e for e in err_mismatch)

    # Invalid PEM is rejected
    bad_pem = base64.b64encode(b"not-a-pem").decode("ascii")
    err_pem = Settings(**{**base_valid, "JWT_PRIVATE_KEY_B64": bad_pem, "JWT_PUBLIC_KEY_B64": bad_pem}).validate_production_invariants()
    assert any("invalid PEM" in e for e in err_pem)

    # Non-RSA (EC) keys are rejected
    priv_ec, pub_ec = _encode_pair(ec.generate_private_key(ec.SECP256R1()))
    err_ec = Settings(**{**base_valid, "JWT_PRIVATE_KEY_B64": priv_ec, "JWT_PUBLIC_KEY_B64": pub_ec}).validate_production_invariants()
    assert any("keys must be RSA" in e for e in err_ec)

    # Production APP_ORIGIN must be HTTPS and non-malformed
    for bad_origin in ("http://study.sst.dev", "http://localhost:5173", "https://localhost", "https://", "not-a-url", ""):
        origin_errs = Settings(**{**base_valid, "APP_ORIGIN": bad_origin}).validate_production_invariants()
        assert any("APP_ORIGIN" in e for e in origin_errs), f"Expected APP_ORIGIN failure for {bad_origin!r}"


def test_production_lifespan_fails_closed_on_invalid_config(monkeypatch):
    """Production ASGI startup must abort instead of logging and continuing with incomplete config."""
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    async def _enter_lifespan():
        async with lifespan(app):
            pass

    with pytest.raises(RuntimeError, match="production configuration"):
        asyncio.run(_enter_lifespan())


def test_production_get_db_or_fail_never_falls_back_to_memory(monkeypatch):
    """
    Production persistence must fail closed (503) when MONGODB_URI is empty or disconnected,
    never silently switching to in_memory_store.
    """
    from fastapi import HTTPException

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "MONGODB_URI", "")

    with pytest.raises(HTTPException) as exc_info:
        get_db_or_fail()
    assert exc_info.value.status_code == 503

    token = create_access_jwt(sub="prod_check_sub", email="student.25bcs100@sst.scaler.com")
    client = TestClient(app)
    resp = client.get("/api/notes", cookies={"access_token": token})
    assert resp.status_code == 503
    assert resp.json()["error"] == "SERVICE_UNAVAILABLE"


def test_upstash_rate_limiter_uses_atomic_lua_eval(monkeypatch):
    """Distributed rate limiter executes an atomic Redis Lua EVAL script instead of a non-atomic pipeline."""
    from unittest.mock import MagicMock
    import httpx
    from api.core.rate_limiter import check_upstash_rate_limit_async

    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://mock-redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "mock-token")

    captured = []
    results = [1, 0]

    async def mock_post(self, url, **kwargs):
        captured.append((url, kwargs.get("json")))
        resp = MagicMock()
        resp.status_code = 200
        val = results.pop(0)
        resp.json.return_value = {"result": val}
        return resp

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)

    assert asyncio.run(check_upstash_rate_limit_async("rate_limit:test:1", max_requests=5, window_seconds=60)) is True
    assert asyncio.run(check_upstash_rate_limit_async("rate_limit:test:1", max_requests=5, window_seconds=60)) is False

    url, payload = captured[0]
    assert url == "https://mock-redis.upstash.io/"
    assert isinstance(payload, list) and payload[0] == "EVAL"
    lua_script = payload[1]
    assert "ZREMRANGEBYSCORE" in lua_script
    assert "ZCARD" in lua_script
    assert "ZADD" in lua_script
    assert lua_script.index("ZCARD") < lua_script.index("ZADD")


def test_single_authoritative_nonce_store_prevents_split_brain_and_replay(monkeypatch):
    """
    When Upstash is configured, nonces live solely in Upstash (no secondary MongoDB/memory
    copy that could accept replays on Redis failure); when MongoDB is authoritative,
    nonces live solely in MongoDB.
    """
    from fastapi import HTTPException
    from api.core import security
    from api.core.collections import Collections

    security._nonce_store.clear()
    mongo_docs = {}

    class _FakeNonceCol:
        def update_one(self, query, update, upsert=False):
            nonce = query["nonce"]
            mongo_docs[nonce] = dict(update["$set"])

        def find_one_and_delete(self, query):
            return mongo_docs.pop(query["nonce"], None)

    fake_db = {Collections.NONCES: _FakeNonceCol()}
    monkeypatch.setattr(security, "_get_nonce_mongo_db", lambda: fake_db)

    # 1. Upstash authoritative: SET writes only to Redis, DEL consumes once, failure raises 503
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://mock-redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "mock-token")
    redis_map = {}

    def fake_upstash(cmd):
        op = cmd[0]
        if op == "SET":
            redis_map[cmd[1]] = cmd[2]
            return "OK"
        if op == "DEL":
            return 1 if redis_map.pop(cmd[1], None) is not None else 0
        return None

    monkeypatch.setattr(security, "upstash_exec", fake_upstash)
    nonce = security.generate_login_nonce()
    assert nonce not in security._nonce_store
    assert nonce not in mongo_docs
    assert security.consume_login_nonce(nonce) is True
    assert security.consume_login_nonce(nonce) is False

    # Transient Upstash failure must fail closed (503) rather than reading Mongo/memory
    monkeypatch.setattr(security, "upstash_exec", lambda cmd: None)
    with pytest.raises(HTTPException) as exc_info:
        security.consume_login_nonce(nonce)
    assert exc_info.value.status_code == 503

    # 2. MongoDB authoritative (Upstash unconfigured): writes only to MongoDB, single-use
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
    monkeypatch.setattr(settings, "MONGODB_URI", "mongodb://fake-host/db")
    mongo_nonce = security.generate_login_nonce()
    assert mongo_nonce not in security._nonce_store
    assert mongo_nonce in mongo_docs
    assert security.consume_login_nonce(mongo_nonce) is True
    assert security.consume_login_nonce(mongo_nonce) is False


def test_readiness_probe_and_request_id_propagation(monkeypatch):
    """
    /api/health/ready verifies configured/production dependencies (returning 503 when
    degraded and 200 when healthy), and X-Request-ID propagates cleanly across responses
    and error payloads.
    """
    from unittest.mock import MagicMock
    import httpx

    client = TestClient(app)

    # 1. Request ID propagation on normal & error responses
    ok = client.get("/api/health", headers={"X-Request-ID": "trace-abc-123"})
    assert ok.status_code == 200
    assert ok.headers.get("X-Request-ID") == "trace-abc-123"

    unauth = client.get("/api/notes", headers={"X-Request-ID": "trace-err-456"})
    assert unauth.status_code == 401
    assert unauth.headers.get("X-Request-ID") == "trace-err-456"
    assert unauth.json()["request_id"] == "trace-err-456"

    # 2. Local dev in-memory readiness returns 200
    ready_dev = client.get("/api/health/ready")
    assert ready_dev.status_code == 200
    assert ready_dev.json()["status"] == "ready"
    assert ready_dev.json()["checks"] == {"mongodb": "in_memory", "redis": "in_memory"}

    # 3. Production with missing DB/Redis returns 503 degraded
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
    degraded = client.get("/api/health/ready")
    assert degraded.status_code == 503
    assert degraded.json()["status"] == "degraded"
    assert degraded.json()["checks"] == {"mongodb": "unavailable", "redis": "unconfigured"}

    # 4. Production with healthy MongoDB ping and Upstash PING returns 200 ready
    fake_db = MagicMock()
    fake_db.command.return_value = {"ok": 1}
    monkeypatch.setattr("api.index.get_mongo_db", lambda: fake_db)
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://mock-redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "mock-token")

    async def fake_post(self, url, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"result": "PONG"}
        return resp

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    ready_prod = client.get("/api/health/ready")
    assert ready_prod.status_code == 200
    assert ready_prod.json()["status"] == "ready"
    assert ready_prod.json()["checks"] == {"mongodb": "ok", "redis": "ok"}
