import json
from unittest.mock import MagicMock
import httpx
import pytest
from fastapi.testclient import TestClient

from api.core.collections import Collections
from api.core.config import settings
from api.core.database import bootstrap_database, in_memory_store
from api.index import app
from scripts.seed_db import bootstrap_cli, load_validated_fixtures


def test_bootstrap_fails_on_empty_or_invalid_fixture_dir(tmp_path):
    empty_dir = tmp_path / "empty_fixtures"
    empty_dir.mkdir()
    with pytest.raises(SystemExit) as exc_empty:
        load_validated_fixtures(fixtures_dir=empty_dir)
    assert exc_empty.value.code == 1

    invalid_dir = tmp_path / "invalid_fixtures"
    invalid_dir.mkdir()
    (invalid_dir / "bad_note.json").write_text(
        json.dumps({"note_id": "BAD ID WITH SPACES"}), encoding="utf-8"
    )
    with pytest.raises(SystemExit) as exc_bad:
        load_validated_fixtures(fixtures_dir=invalid_dir)
    assert exc_bad.value.code == 1


def test_bootstrap_cli_succeeds_and_is_idempotent_in_memory():
    in_memory_store.notes.clear()
    in_memory_store._fixtures_seeded = False

    bootstrap_cli(force_overwrite=False)
    count_first = len(in_memory_store.notes)
    assert count_first >= 31

    bootstrap_cli(force_overwrite=False)
    assert len(in_memory_store.notes) == count_first


def test_seed_mongo_notes_fails_when_fixtures_missing_or_empty(tmp_path):
    from api.core.seeder import seed_mongo_notes

    empty_dir = tmp_path / "none"
    empty_dir.mkdir()
    fake_db = MagicMock()
    with pytest.raises(RuntimeError, match="no valid lecture note fixtures"):
        seed_mongo_notes(fake_db, fixtures_dir=empty_dir)


def test_readiness_degraded_when_mongo_empty_and_ready_when_catalogue_present(monkeypatch):
    client = TestClient(app)

    async def fake_pong(self, url, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"result": "PONG"}
        return resp

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_pong)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "MONGODB_URI", "mongodb://example.invalid")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "https://mock-redis.upstash.io")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "mock-token")

    empty_notes_col = MagicMock()
    empty_notes_col.find_one.return_value = None
    db_empty = {Collections.NOTES: empty_notes_col}
    db_empty_obj = MagicMock()
    db_empty_obj.command.return_value = {"ok": 1}
    db_empty_obj.__getitem__.side_effect = db_empty.__getitem__

    monkeypatch.setattr("api.index.get_mongo_db", lambda: db_empty_obj)
    res_empty = client.get("/api/health/ready")
    assert res_empty.status_code == 503
    assert res_empty.json()["status"] == "degraded"
    assert res_empty.json()["checks"] == {
        "mongodb": "ok",
        "redis": "ok",
        "catalogue": "empty",
    }

    seeded_notes_col = MagicMock()
    seeded_notes_col.find_one.return_value = {"_id": "obj1"}
    db_seeded = {Collections.NOTES: seeded_notes_col}
    db_seeded_obj = MagicMock()
    db_seeded_obj.command.return_value = {"ok": 1}
    db_seeded_obj.__getitem__.side_effect = db_seeded.__getitem__

    monkeypatch.setattr("api.index.get_mongo_db", lambda: db_seeded_obj)
    res_ready = client.get("/api/health/ready")
    assert res_ready.status_code == 200
    assert res_ready.json()["status"] == "ready"
    assert res_ready.json()["checks"] == {
        "mongodb": "ok",
        "redis": "ok",
        "catalogue": "ok",
    }


def test_dev_in_memory_startup_and_readiness_functional(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "MONGODB_URI", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
    monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
    in_memory_store.notes.clear()
    in_memory_store._fixtures_seeded = False

    summary = bootstrap_database(db=None)
    assert summary["backend"] == "memory"
    assert summary["notes_seeded"] >= 31

    client = TestClient(app)
    res = client.get("/api/health/ready")
    assert res.status_code == 200
    assert res.json()["checks"] == {
        "mongodb": "in_memory",
        "redis": "in_memory",
        "catalogue": "ok",
    }
