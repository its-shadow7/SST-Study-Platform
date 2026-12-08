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
        LECTURE_STORAGE_BACKEND="worker_assets",
        CONTENT_ORIGIN="https://sst-lecture-content.example.workers.dev",
        CONTENT_CAPABILITY_SECRET="a" * 64,
    )

    # Valid 2048-bit key + HTTPS origin + worker_assets (no S3 vars) passes
    assert Settings(**base_valid).validate_production_invariants() == []

    # Production rejects local lecture backend, short capability secret, and same-origin content
    assert any("LECTURE_STORAGE_BACKEND" in e for e in Settings(**{**base_valid, "LECTURE_STORAGE_BACKEND": "local"}).validate_production_invariants())
    assert any("CONTENT_CAPABILITY_SECRET" in e for e in Settings(**{**base_valid, "CONTENT_CAPABILITY_SECRET": "short"}).validate_production_invariants())
    assert any("CONTENT_ORIGIN" in e for e in Settings(**{**base_valid, "CONTENT_ORIGIN": "https://study.sst.dev"}).validate_production_invariants())
    assert any("LECTURE_S3_*" in e for e in Settings(**{**base_valid, "LECTURE_STORAGE_BACKEND": "s3"}).validate_production_invariants())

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
    resp = client.get("/api/notes", headers={"Cookie": f"access_token={token}"})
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
    assert ready_dev.json()["checks"] == {
        "mongodb": "in_memory",
        "redis": "in_memory",
        "catalogue": "ok",
    }

    # 3. Production with missing DB/Redis returns 503 degraded
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
    degraded = client.get("/api/health/ready")
    assert degraded.status_code == 503
    assert degraded.json()["status"] == "degraded"
    assert degraded.json()["checks"] == {
        "mongodb": "unavailable",
        "redis": "unconfigured",
        "catalogue": "unavailable",
    }

    # 4. Production with healthy MongoDB ping and Upstash PING returns 200 ready
    fake_db = MagicMock()
    fake_db.command.return_value = {"ok": 1}
    fake_db.__getitem__.return_value.find_one.return_value = {"_id": "note1"}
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
    assert ready_prod.json()["checks"] == {
        "mongodb": "ok",
        "redis": "ok",
        "catalogue": "ok",
    }


def test_slow_sync_dependency_does_not_block_async_event_loop(monkeypatch):
    """
    Phase 2 regression: synchronous dependencies and routes (e.g. get_current_student,
    list_notes) run in the worker threadpool so a slow synchronous DB lookup never
    blocks unrelated asynchronous requests on the event loop.
    """
    import inspect
    import threading
    import httpx
    from api.core.dependencies import get_current_student, require_moderator
    from api.core.in_memory_store import InMemoryStore
    from api.core.seeder import seed_in_memory_notes
    from api.index import readiness_check
    from api.repositories import RepositoryBundle, get_repositories
    from api.repositories.memory import build_in_memory_repositories
    from api.routes.auth import get_me, login_google, refresh_session
    from api.routes.comments import create_comment
    from api.routes.notes import list_notes

    assert not inspect.iscoroutinefunction(get_current_student)
    assert not inspect.iscoroutinefunction(require_moderator)
    assert not inspect.iscoroutinefunction(list_notes)
    assert not inspect.iscoroutinefunction(get_me)
    assert inspect.iscoroutinefunction(login_google)
    assert inspect.iscoroutinefunction(refresh_session)
    assert inspect.iscoroutinefunction(create_comment)
    assert inspect.iscoroutinefunction(readiness_check)

    store = InMemoryStore()
    seed_in_memory_notes(store)
    store.upsert_user(
        google_sub="conc_loop_sub",
        email="loop.25bcs100@sst.scaler.com",
        display_name="Loop Tester",
    )
    real_bundle = build_in_memory_repositories(store)

    entered_db = threading.Event()
    release_db = threading.Event()

    class _SlowUsersWrapper:
        def __init__(self, inner):
            self._inner = inner

        def get_by_sub(self, google_sub: str):
            entered_db.set()
            assert release_db.wait(timeout=2.0), "Event loop was blocked; async task could not release slow sync worker"
            return self._inner.get_by_sub(google_sub)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    slow_bundle = RepositoryBundle(
        users=_SlowUsersWrapper(real_bundle.users),
        bookmarks=real_bundle.bookmarks,
        notes=real_bundle.notes,
        comments=real_bundle.comments,
        notifications=real_bundle.notifications,
        quizzes=real_bundle.quizzes,
        annotations=real_bundle.annotations,
    )

    token = create_access_jwt(sub="conc_loop_sub", email="loop.25bcs100@sst.scaler.com")
    monkeypatch.setattr("api.core.dependencies.get_repositories", lambda: slow_bundle)
    app.dependency_overrides[get_repositories] = lambda: slow_bundle
    try:
        async def _exercise():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                cookies={"access_token": token},
            ) as async_client:
                slow_task = asyncio.create_task(async_client.get("/api/notes"))
                for _ in range(200):
                    if entered_db.is_set():
                        break
                    await asyncio.sleep(0.005)
                assert entered_db.is_set()

                # While get_current_student is actively blocked in the threadpool,
                # unrelated async endpoints must still execute immediately on the event loop.
                health_resp, cfg_resp = await asyncio.gather(
                    async_client.get("/api/health"),
                    async_client.get("/api/curriculum/config"),
                )
                assert health_resp.status_code == 200
                assert cfg_resp.status_code == 200

                release_db.set()
                slow_resp = await slow_task
                assert slow_resp.status_code == 200
                assert len(slow_resp.json()) >= 1

        asyncio.run(_exercise())
    finally:
        release_db.set()
        app.dependency_overrides.pop(get_repositories, None)


def test_single_authoritative_csrf_store_and_subject_binding(monkeypatch):
    """
    Phase 3 regression: CSRF tokens use one authoritative backend (Upstash -> MongoDB -> dev memory),
    fail closed with 503 when the selected backend is unavailable, and never skip subject binding.
    """
    from fastapi import HTTPException
    from starlette.requests import Request
    from api.core import security
    from api.core.collections import Collections

    security._csrf_store.clear()
    mongo_docs = {}

    class _FakeCsrfCol:
        def update_one(self, query, update, upsert=False):
            mongo_docs[query["token"]] = dict(update["$set"])

        def find_one(self, query):
            return mongo_docs.get(query["token"])

        def delete_one(self, query):
            mongo_docs.pop(query["token"], None)

    fake_db = {Collections.CSRF_TOKENS: _FakeCsrfCol()}
    monkeypatch.setattr(security, "_get_csrf_mongo_db", lambda: fake_db)

    def _make_req(csrf_tok: str) -> Request:
        return Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/bookmarks/x",
                "headers": [(b"x-csrf-token", csrf_tok.encode("ascii"))],
            }
        )

    # 1. Upstash authoritative: no memory/mongo mirror; fail-closed 503 on outage
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://mock-redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "mock-token")
    redis_map = {}

    def fake_upstash_sync(cmd, timeout=3.0):
        op = cmd[0]
        if op == "SET":
            redis_map[cmd[1]] = cmd[2]
            return "OK"
        if op == "GET":
            return redis_map.get(cmd[1])
        if op == "DEL":
            return 1 if redis_map.pop(cmd[1], None) is not None else 0
        return None

    monkeypatch.setattr(security, "post_upstash_command_sync", fake_upstash_sync)
    tok = security.generate_csrf_token(sub="sub_alice")
    assert tok not in security._csrf_store
    assert tok not in mongo_docs
    assert redis_map.get(f"csrf:{tok}") == "sub_alice"

    security.validate_csrf(_make_req(tok), expected_sub="sub_alice")

    # Missing or mismatched caller subject must fail with 403
    with pytest.raises(HTTPException) as exc_none:
        security.validate_csrf(_make_req(tok), expected_sub=None)
    assert exc_none.value.status_code == 403

    with pytest.raises(HTTPException) as exc_empty:
        security.validate_csrf(_make_req(tok), expected_sub="")
    assert exc_empty.value.status_code == 403

    with pytest.raises(HTTPException) as exc_bob:
        security.validate_csrf(_make_req(tok), expected_sub="sub_bob")
    assert exc_bob.value.status_code == 403

    # Transient Upstash failure raises 503 without falling back to MongoDB or memory
    def failing_upstash(*args, **kwargs):
        raise HTTPException(status_code=503, detail="Outage")

    monkeypatch.setattr(security, "post_upstash_command_sync", failing_upstash)
    with pytest.raises(HTTPException) as exc_503:
        security.validate_csrf(_make_req(tok), expected_sub="sub_alice")
    assert exc_503.value.status_code == 503

    # 2. MongoDB authoritative (Upstash unconfigured)
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
    monkeypatch.setattr(settings, "MONGODB_URI", "mongodb://fake-host/db")
    mongo_tok = security.generate_csrf_token(sub="sub_mongo")
    assert mongo_tok not in security._csrf_store
    assert mongo_tok in mongo_docs
    security.validate_csrf(_make_req(mongo_tok), expected_sub="sub_mongo")
    security.invalidate_csrf_token(mongo_tok)
    assert mongo_tok not in mongo_docs

    # 3. Production with no Upstash and no MongoDB fails closed with 503
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(security, "_get_csrf_mongo_db", lambda: None)
    with pytest.raises(HTTPException) as prod_exc:
        security.generate_csrf_token(sub="sub_prod")
    assert prod_exc.value.status_code == 503


def test_cors_origin_policy_production_vs_development(monkeypatch):
    """
    Phase 3 regression: production CORS allows strictly the configured APP_ORIGIN
    (rejecting localhost and wildcards), while development additionally allows local dev origins.
    """
    from api.index import get_cors_allowed_origins

    client = TestClient(app)

    # 1. Production mode: strictly https://study.sst.dev
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "APP_ORIGIN", "https://study.sst.dev/")
    prod_origins = get_cors_allowed_origins()
    assert prod_origins == ["https://study.sst.dev"]
    assert "*" not in prod_origins

    ok_preflight = client.options(
        "/api/health",
        headers={
            "Origin": "https://study.sst.dev",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert ok_preflight.status_code == 200
    assert ok_preflight.headers.get("access-control-allow-origin") == "https://study.sst.dev"
    assert ok_preflight.headers.get("access-control-allow-credentials") == "true"

    for disallowed in ("http://localhost:5173", "http://127.0.0.1:5173", "https://evil.example"):
        bad_pre = client.options(
            "/api/health",
            headers={
                "Origin": disallowed,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert bad_pre.status_code == 400
        assert "access-control-allow-origin" not in bad_pre.headers

        bad_get = client.get("/api/health", headers={"Origin": disallowed})
        assert bad_get.status_code == 200
        assert "access-control-allow-origin" not in bad_get.headers

    # 2. Development mode: allows configured APP_ORIGIN + localhost origins
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "APP_ORIGIN", "http://localhost:5173")
    dev_origins = get_cors_allowed_origins()
    assert "http://localhost:5173" in dev_origins
    assert "http://127.0.0.1:5173" in dev_origins
    assert "http://localhost:3000" in dev_origins

    dev_pre = client.options(
        "/api/health",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert dev_pre.status_code == 200
    assert dev_pre.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    assert dev_pre.headers.get("access-control-allow-credentials") == "true"

    evil_dev = client.options(
        "/api/health",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert evil_dev.status_code == 400


def test_production_startup_skips_runtime_seeding_and_index_ddl(monkeypatch):
    """
    Phase 5.11: In production, neither get_mongo_db() nor ASGI lifespan(app) performs
    runtime index DDL or fixture catalogue scanning/seeding.
    """
    import pymongo
    from api.core import database, seeder
    from api.index import lifespan
    from scripts.generate_keys import generate_keys

    priv_b64, pub_b64 = generate_keys()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "JWT_PRIVATE_KEY_B64", priv_b64)
    monkeypatch.setattr(settings, "JWT_PUBLIC_KEY_B64", pub_b64)
    monkeypatch.setattr(settings, "MONGODB_URI", "mongodb+srv://user:pass@cluster.example.invalid/db")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "token")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", False)
    monkeypatch.setattr(settings, "APP_ORIGIN", "https://study.sst.dev")
    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "worker_assets")
    monkeypatch.setattr(settings, "CONTENT_ORIGIN", "https://sst-lecture-content.example.workers.dev")
    monkeypatch.setattr(settings, "CONTENT_CAPABILITY_SECRET", "a" * 64)

    calls = {"indexes": 0, "seed_initial": 0, "seed_mongo": 0}

    def fail_indexes(_db):
        calls["indexes"] += 1
        raise AssertionError("ensure_mongo_indexes must not run during production runtime/startup")

    def fail_seed_initial(*_args, **_kwargs):
        calls["seed_initial"] += 1
        raise AssertionError("seed_initial_notes must not run during production startup")

    def fail_seed_mongo(*_args, **_kwargs):
        calls["seed_mongo"] += 1
        raise AssertionError("seed_mongo_notes must not run during production startup")

    monkeypatch.setattr(database, "ensure_mongo_indexes", fail_indexes)
    monkeypatch.setattr(database, "_ensure_mongo_indexes", fail_indexes)
    monkeypatch.setattr(seeder, "seed_initial_notes", fail_seed_initial)
    monkeypatch.setattr(seeder, "seed_mongo_notes", fail_seed_mongo)
    monkeypatch.setattr("api.index.ensure_mongo_indexes", fail_indexes)
    monkeypatch.setattr("api.index.seed_initial_notes", fail_seed_initial)

    class _FakeDB(dict):
        def __init__(self, name):
            super().__init__(_fake_db=name)
            self.ping_calls = 0

        def command(self, cmd):
            if cmd == "ping":
                self.ping_calls += 1
                return {"ok": 1}
            raise ValueError(cmd)

    fake_db_instance = _FakeDB(settings.MONGODB_DB_NAME)

    class _FakeClient:
        closed = False

        def __init__(self, *args, **kwargs):
            self._dbs = {}

        def __getitem__(self, name):
            return fake_db_instance

        def close(self):
            _FakeClient.closed = True

    monkeypatch.setattr(database, "_mongo_client", None)
    monkeypatch.setattr(database, "_mongo_db", None)
    monkeypatch.setattr(pymongo, "MongoClient", _FakeClient)

    db = database.get_mongo_db()
    assert db == {"_fake_db": settings.MONGODB_DB_NAME}

    async def _run():
        async with lifespan(app):
            assert fake_db_instance.ping_calls == 1

    asyncio.run(_run())
    assert calls == {"indexes": 0, "seed_initial": 0, "seed_mongo": 0}
    assert _FakeClient.closed is True


def test_production_startup_aborts_when_mongo_ping_fails(monkeypatch):
    """Production lifespan must execute MongoDB ping and fail closed when unreachable."""
    from api.core import database
    from api.index import lifespan
    from scripts.generate_keys import generate_keys

    priv_b64, pub_b64 = generate_keys()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "JWT_PRIVATE_KEY_B64", priv_b64)
    monkeypatch.setattr(settings, "JWT_PUBLIC_KEY_B64", pub_b64)
    monkeypatch.setattr(settings, "MONGODB_URI", "mongodb+srv://user:pass@cluster.example.invalid/db")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "token")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", False)
    monkeypatch.setattr(settings, "APP_ORIGIN", "https://study.sst.dev")
    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "worker_assets")
    monkeypatch.setattr(settings, "CONTENT_ORIGIN", "https://sst-lecture-content.example.workers.dev")
    monkeypatch.setattr(settings, "CONTENT_CAPABILITY_SECRET", "a" * 64)

    class _FailingDB:
        def command(self, _cmd):
            raise RuntimeError("ServerSelectionTimeoutError: connection refused")

    monkeypatch.setattr(database, "get_mongo_db", lambda: _FailingDB())

    async def _run():
        async with lifespan(app):
            pass

    with pytest.raises(RuntimeError, match="MongoDB connectivity ping failed"):
        asyncio.run(_run())



