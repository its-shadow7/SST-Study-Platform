"""End-to-end verification tests for the single pilot HTML lecture (`cn-t5-l06`)."""

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from api.content_gateway import content_app
from api.core.config import settings
from api.core.database import in_memory_store
from api.core.seeder import ensure_in_memory_seeded
from api.index import app
from api.storage import LocalFilesystemStorage, publish_bundle_to_storage

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = REPO_ROOT / "scripts" / "lectures" / "cli.mjs"


def test_pilot_cn_t5_l06_validate_build_publish_and_serve(tmp_path, monkeypatch):
    pilot_dir = REPO_ROOT / "content" / "lectures" / "cn-t5-l06"
    if pilot_dir.is_dir():
        lectures_dir = REPO_ROOT / "content" / "lectures"
    else:
        lectures_dir = tmp_path / "lectures"
        scaffold = subprocess.run(
            [
                "node",
                str(CLI_PATH),
                "new",
                "--id",
                "cn-t5-l06",
                "--template",
                "interactive",
                "--title",
                "Shortest Path Routing - Dijkstra, Bellman-Ford & Minimum Spanning Tree (MST)",
                "--subject",
                "CN",
                "--term",
                "Term 5",
                "--lectures-dir",
                str(lectures_dir),
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        assert scaffold.returncode == 0, scaffold.stderr or scaffold.stdout

    # 1. Validate cn-t5-l06 source
    val = subprocess.run(
        ["node", str(CLI_PATH), "validate", "--id", "cn-t5-l06", "--lectures-dir", str(lectures_dir)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert val.returncode == 0, val.stderr or val.stdout

    # 2. Deterministic build
    b1 = subprocess.run(
        ["node", str(CLI_PATH), "build", "--id", "cn-t5-l06", "--lectures-dir", str(lectures_dir)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert b1.returncode == 0, b1.stderr or b1.stdout

    dist_dir = lectures_dir / "cn-t5-l06" / "dist"
    manifest = json.loads((dist_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["note_id"] == "cn-t5-l06"
    assert len(manifest["files"]) >= 3  # index.html + js + css

    # 3. Publish to isolated temp storage and serve through protected content gateway
    storage_dir = tmp_path / "pilot_store"
    storage = LocalFilesystemStorage(storage_dir)
    version_entry = publish_bundle_to_storage(storage, "cn-t5-l06", dist_dir, version=1, created_by="test")

    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "LECTURE_STORAGE_LOCAL_DIR", str(storage_dir))

    ensure_in_memory_seeded()
    api_client = TestClient(app)

    original_note = in_memory_store.get_note("cn-t5-l06")
    in_memory_store.save_note({
        "schema_version": 2,
        "note_id": "cn-t5-l06",
        "term": "Term 5",
        "term_number": 5,
        "subject_code": "CN",
        "topic_title": "Shortest Path Routing - Dijkstra, Bellman-Ford & Minimum Spanning Tree (MST)",
        "summary": "Pilot HTML lecture",
        "sections": [],
        "approval_status": "approved",
        "content_format": "html_package",
        "html_package": {
            "current_version": 1,
            "storage_prefix": version_entry["storage_prefix"],
            "entry_file": "index.html",
            "content_checksum": version_entry["checksum"],
            "bridge_protocol_version": 1,
            "versions": [version_entry],
        },
        "last_updated": "2026-12-03T00:00:00Z",
    })

    try:
        login = api_client.post("/api/auth/google", json={"id_token": "mock:pilot.25bcs902@sst.scaler.com"})
        assert login.status_code == 200
        csrf = login.json()["csrf_token"]

        sess = api_client.post("/api/notes/cn-t5-l06/content-session", headers={"x-csrf-token": csrf})
        assert sess.status_code == 200
        entry_url = sess.json()["entry_url"]
        # Extract path relative to gateway root
        prefix_path = "/" + entry_url.split("://", 1)[1].split("/", 1)[1]
        base_prefix = prefix_path.rsplit("/", 1)[0]

        gw_client = TestClient(content_app)
        for file_entry in manifest["files"]:
            res = gw_client.get(f"{base_prefix}/{file_entry['path']}")
            assert res.status_code == 200, f"Failed asset {file_entry['path']}: {res.status_code}"
            assert res.headers.get("access-control-allow-origin") == "*"
            assert res.headers["x-content-type-options"] == "nosniff"
            assert res.headers["referrer-policy"] == "no-referrer"
            assert "private" in res.headers["cache-control"]
    finally:
        if original_note:
            in_memory_store.save_note(original_note)
        else:
            in_memory_store.delete_note("cn-t5-l06")

    # 4. Legacy fixture must still exist untouched
    legacy_fixture = REPO_ROOT / "content" / "fixtures" / "term-5" / "computer-networks" / "cn-t5-l06.json"
    assert legacy_fixture.is_file()
