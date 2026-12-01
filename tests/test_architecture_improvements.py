"""Unit and integration tests for modular architecture improvements."""
import asyncio
from datetime import datetime, timezone
from fastapi.testclient import TestClient

from api.core.config import Settings, settings
from api.core.moderation_providers import (
    CompositeModerationPipeline,
    SpamHeuristicProvider,
)
from api.core.security import extract_batch_info
from api.index import app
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

    prod_cfg = Settings(ENVIRONMENT="production")
    missing = prod_cfg.validate_production_invariants()
    assert "MONGODB_URI" in missing
    assert "GOOGLE_CLIENT_ID" in missing
