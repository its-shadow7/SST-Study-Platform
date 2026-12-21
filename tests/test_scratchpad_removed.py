"""Regression tests verifying complete Scratchpad removal and preservation of Notifications/Quizzes."""

from dataclasses import fields
from fastapi.testclient import TestClient

from api.core.collections import Collections
from api.core.database import ensure_in_memory_seeded, in_memory_store
from api.index import app
from api.repositories.base import RepositoryBundle
from scripts.cleanup_scratchpads import cleanup_scratchpads


def test_no_scratchpad_routes_or_schema_wiring_remain():
    route_paths = [getattr(route, "path", "") for route in app.routes]
    assert not any("scratchpad" in path.lower() for path in route_paths), route_paths
    assert not hasattr(Collections, "SCRATCHPADS")
    bundle_fields = {f.name for f in fields(RepositoryBundle)}
    assert "scratchpads" not in bundle_fields


def test_scratchpad_endpoints_return_404_while_notifications_and_quizzes_work():
    ensure_in_memory_seeded(in_memory_store)
    client = TestClient(app)

    login = client.post("/api/auth/google", json={"id_token": "mock:verify.25bcs888@sst.scaler.com"})
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]
    headers = {"x-csrf-token": csrf}

    assert client.get("/api/scratchpads/summary").status_code == 404
    assert client.get("/api/notes/cn-t5-l01/scratchpad").status_code == 404
    assert client.put("/api/notes/cn-t5-l01/scratchpad", json={"content": "x"}, headers=headers).status_code == 404

    notif_resp = client.get("/api/notifications")
    assert notif_resp.status_code == 200
    assert "notifications" in notif_resp.json()

    quiz_resp = client.get("/api/notes/cn-t5-l01/quiz/attempt")
    assert quiz_resp.status_code == 200
    assert quiz_resp.json()["note_id"] == "cn-t5-l01"


def test_cleanup_scratchpads_script_dry_run_and_confirm_drop():
    class FakeCollection:
        def __init__(self, count: int):
            self._count = count

        def count_documents(self, query):
            assert query == {}
            return self._count

    class FakeDb:
        def __init__(self, collections):
            self._collections = dict(collections)
            self.dropped = []

        def list_collection_names(self):
            return list(self._collections.keys())

        def __getitem__(self, name):
            return self._collections[name]

        def drop_collection(self, name):
            self.dropped.append(name)
            self._collections.pop(name, None)

    # Dry run must never drop
    db_dry = FakeDb({"scratchpads": FakeCollection(42), "notes": FakeCollection(31)})
    res_dry = cleanup_scratchpads(db_dry, confirm_drop=False)
    assert res_dry["action"] == "dry_run"
    assert res_dry["document_count"] == 42
    assert db_dry.dropped == []
    assert "scratchpads" in db_dry.list_collection_names()

    # Explicit confirm_drop drops only scratchpads
    res_drop = cleanup_scratchpads(db_dry, confirm_drop=True)
    assert res_drop["action"] == "dropped"
    assert res_drop["document_count"] == 42
    assert db_dry.dropped == ["scratchpads"]
    assert "notes" in db_dry.list_collection_names()

    # Missing collection is a safe no-op
    res_missing = cleanup_scratchpads(db_dry, confirm_drop=True)
    assert res_missing["action"] == "noop_missing"
    assert res_missing["document_count"] == 0


def test_no_scratchpad_docs_or_svg_artifacts_remain():
    from pathlib import Path

    repo_root = Path(__file__).resolve().parent.parent
    assert not (repo_root / "docs" / "images" / "screen-discussions-scratchpad.png").exists()

    svg_dir = repo_root / "docs" / "readme"
    svg_files = sorted(svg_dir.glob("*.svg"))
    assert svg_files, "Expected README SVG diagrams under docs/readme/"
    for svg_path in svg_files:
        text = svg_path.read_text(encoding="utf-8")
        assert "scratchpad" not in text.lower(), f"Stale scratchpad reference in {svg_path.name}"
