import json
import logging
import uuid
import httpx
import pytest
from fastapi.testclient import TestClient

from api.core.config import settings
from api.core.database import ensure_in_memory_seeded, in_memory_store
from api.core.moderation_providers import (
    CompositeModerationPipeline,
    OpenAIModerationProvider,
    SpamHeuristicProvider,
    reset_moderation_observability,
)
from api.index import app


@pytest.fixture(autouse=True)
def reset_mod_state(monkeypatch):
    reset_moderation_observability()
    monkeypatch.setattr(settings, "OPENAI_MODERATION_ENABLED", None)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "MODERATION_UNAVAILABLE_POLICY", "quarantine")


@pytest.mark.anyio
async def test_moderation_intentionally_disabled_uses_heuristics_only():
    pipeline = CompositeModerationPipeline([SpamHeuristicProvider(), OpenAIModerationProvider()])

    clean = await pipeline.evaluate_detailed("Helpful lecture explanation on Dijkstra's algorithm.")
    assert clean.status == "disabled"
    assert clean.should_quarantine is False
    assert clean.reasons == []
    assert clean.provider_results[1].status == "disabled"

    spam = await pipeline.evaluate_detailed("Claim free crypto airdrop now!")
    assert spam.status == "disabled"
    assert spam.should_quarantine is True
    assert "spam/promotional" in spam.reasons


@pytest.mark.anyio
async def test_moderation_enabled_without_key_is_unavailable():
    settings.OPENAI_MODERATION_ENABLED = True
    settings.OPENAI_API_KEY = ""
    pipeline = CompositeModerationPipeline([SpamHeuristicProvider(), OpenAIModerationProvider()])

    res = await pipeline.evaluate_detailed("Normal question about BFS queue complexity.")
    assert res.status == "unavailable"
    assert res.should_quarantine is True
    assert "moderation/provider_unavailable" in res.reasons
    assert res.provider_results[1].error_code == "missing_api_key"


@pytest.mark.anyio
async def test_moderation_checked_clean_and_flagged(monkeypatch):
    settings.OPENAI_API_KEY = "sk-test-secret"
    pipeline = CompositeModerationPipeline([SpamHeuristicProvider(), OpenAIModerationProvider()])

    class CleanResp:
        status_code = 200

        def json(self):
            return {"results": [{"flagged": False, "categories": {"hate": False}}]}

    async def post_clean(self, *args, **kwargs):
        return CleanResp()

    monkeypatch.setattr(httpx.AsyncClient, "post", post_clean)
    clean = await pipeline.evaluate_detailed("Well-written summary.")
    assert clean.status == "checked"
    assert clean.should_quarantine is False
    assert clean.reasons == []

    class FlaggedResp:
        status_code = 200

        def json(self):
            return {"results": [{"flagged": True, "categories": {"harassment": True, "hate": False}}]}

    async def post_flagged(self, *args, **kwargs):
        return FlaggedResp()

    monkeypatch.setattr(httpx.AsyncClient, "post", post_flagged)
    flagged = await pipeline.evaluate_detailed("Toxic content")
    assert flagged.status == "checked"
    assert flagged.should_quarantine is True
    assert flagged.reasons == ["harassment"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "exc_or_resp,expected_code",
    [
        ("http_503", "http_503"),
        ("timeout", "timeout"),
        ("connect_error", "connection_error"),
        ("bad_json", "malformed_response"),
        ("missing_results", "malformed_response"),
    ],
)
async def test_moderation_provider_outages_never_treated_as_clean_checked(
    monkeypatch, caplog, exc_or_resp, expected_code
):
    settings.OPENAI_API_KEY = "sk-secret-do-not-log"
    pipeline = CompositeModerationPipeline([SpamHeuristicProvider(), OpenAIModerationProvider()])

    async def failing_post(self, *args, **kwargs):
        if exc_or_resp == "http_503":
            class R503:
                status_code = 503
                text = "upstream error"
            return R503()
        if exc_or_resp == "timeout":
            raise httpx.ReadTimeout("timed out")
        if exc_or_resp == "connect_error":
            raise httpx.ConnectError("dns fail")
        if exc_or_resp == "bad_json":
            class RBadJson:
                status_code = 200
                def json(self):
                    raise ValueError("invalid json")
            return RBadJson()
        class RMissingResults:
            status_code = 200
            def json(self):
                return {"results": []}
        return RMissingResults()

    monkeypatch.setattr(httpx.AsyncClient, "post", failing_post)

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="api.core.moderation_providers"):
        clean_text = "Sensitive comment body xyz123 that must never be logged"
        res = await pipeline.evaluate_detailed(clean_text)
        # Repeat failure to verify log throttling
        res2 = await pipeline.evaluate_detailed(clean_text)

        assert res.status == "unavailable"
        assert res.status != "checked"
        assert res.should_quarantine is True
        assert res.provider_results[1].status == "unavailable"
        assert res.provider_results[1].error_code == expected_code
        assert "moderation/provider_unavailable" in res.reasons
        assert res2.status == "unavailable"

        # Heuristic moderation remains operational when OpenAI is unavailable
        spam_res = await pipeline.evaluate_detailed("Buy crypto airdrop now!")
        assert spam_res.status == "unavailable"
        assert spam_res.should_quarantine is True
        assert "spam/promotional" in spam_res.reasons

        # Explicit allow_heuristics_only fallback permits clean text while still marking status=unavailable
        settings.MODERATION_UNAVAILABLE_POLICY = "allow_heuristics_only"
        allow_res = await pipeline.evaluate_detailed(clean_text)
        assert allow_res.status == "unavailable"
        assert allow_res.should_quarantine is False

    # Throttled: only one failure warning for repeated identical error_code; zero PII/secrets leaked
    mod_records = [r for r in caplog.records if r.name == "api.core.moderation_providers"]
    assert len(mod_records) == 1
    msg = mod_records[0].getMessage()
    parsed = json.loads(msg)
    assert parsed["error_code"] == expected_code
    assert parsed["status"] == "unavailable"
    assert "sk-secret-do-not-log" not in msg
    assert "xyz123" not in msg


def test_create_comment_quarantines_when_configured_provider_unavailable(monkeypatch):
    ensure_in_memory_seeded(in_memory_store)
    in_memory_store.comments.clear()
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    monkeypatch.setattr(settings, "OPENAI_MODERATION_ENABLED", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-mock-configured")
    monkeypatch.setattr(settings, "MODERATION_UNAVAILABLE_POLICY", "quarantine")

    async def mock_timeout(self, *args, **kwargs):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_timeout)

    client = TestClient(app)
    email = f"modfail.{uuid.uuid4().hex[:6]}.25bcs200@sst.scaler.com"
    login = client.post("/api/auth/google", json={"id_token": f"mock:{email}"})
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]

    res = client.post(
        "/api/notes/cn-t5-l02/comments",
        json={"content": "Legit question during OpenAI outage"},
        headers={"x-csrf-token": csrf},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["status"] == "quarantined"
    assert "moderation_reasons" not in data
    stored = in_memory_store.get_comment_by_id(data["id"])
    assert "moderation/provider_unavailable" in stored["moderation_reasons"]
