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
    dev_cfg = Settings(ENVIRONMENT="development")
    assert dev_cfg.validate_production_invariants() == []

    prod_cfg = Settings(
        ENVIRONMENT="production",
        MONGODB_URI="   ",
        ALLOW_DEV_MOCK_LOGIN=True,
        COOKIE_SECURE=False,
        APP_ORIGIN="http://localhost:5173",
    )
    missing = prod_cfg.validate_production_invariants()
    assert "MONGODB_URI" in missing
    assert "GOOGLE_CLIENT_ID" in missing
    assert any("COOKIE_SECURE" in m for m in missing)
    assert any("ALLOW_DEV_MOCK_LOGIN" in m for m in missing)
    assert any("APP_ORIGIN" in m for m in missing)

    valid_prod = Settings(
        ENVIRONMENT="production",
        JWT_PRIVATE_KEY_B64="priv",
        JWT_PUBLIC_KEY_B64="pub",
        MONGODB_URI="mongodb+srv://user:pass@cluster.mongodb.net/db",
        UPSTASH_REDIS_REST_URL="https://redis.upstash.io",
        UPSTASH_REDIS_REST_TOKEN="token",
        GOOGLE_CLIENT_ID="client-id.apps.googleusercontent.com",
        COOKIE_SECURE=True,
        ALLOW_DEV_MOCK_LOGIN=False,
        APP_ORIGIN="https://study.sst.dev",
    )
    assert valid_prod.validate_production_invariants() == []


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
