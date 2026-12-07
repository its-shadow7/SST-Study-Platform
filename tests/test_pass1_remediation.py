"""Pass 1 regression tests covering F01, F03, F04, F05, and F06."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.core.config import settings
from api.core.database import in_memory_store
from api.core.seeder import ensure_in_memory_seeded
from api.index import app
from api.repositories import get_repositories
from api.storage import BundleValidationError
from scripts.lecture_fixtures import add_published_version, fixture_asset_files
from scripts.publish_lecture import publish_lecture

client = TestClient(app)


def _login(email: str, sub_suffix: str) -> tuple[str, str]:
    res = client.post("/api/auth/google", json={"id_token": f"mock:{email}"})
    assert res.status_code == 200, res.text
    data = res.json()
    return data["csrf_token"], data["user"]["user_id"]


def test_f01_note_studio_save_preserves_html_package_and_versions(monkeypatch):
    ensure_in_memory_seeded()
    monkeypatch.setattr(settings, "SPECIAL_EMAILS", "admin@sst.scaler.com")
    note_id = "f01-html-studio-test"
    v1_entry = {
        "version": 1,
        "checksum": "a" * 64,
        "storage_prefix": f"lectures/{note_id}/versions/1",
        "entry_file": "index.html",
        "bridge_protocol_version": 1,
        "status": "published",
        "created_at": "2026-12-01T00:00:00Z",
        "created_by": "cli-publisher",
    }
    v2_entry = {
        "version": 2,
        "checksum": "b" * 64,
        "storage_prefix": f"lectures/{note_id}/versions/2",
        "entry_file": "index.html",
        "bridge_protocol_version": 1,
        "status": "published",
        "created_at": "2026-12-02T00:00:00Z",
        "created_by": "cli-publisher",
    }
    in_memory_store.save_note(
        {
            "schema_version": 2,
            "note_id": note_id,
            "term": "Term 5",
            "term_number": 5,
            "subject_code": "CN",
            "topic_title": "Original Title",
            "tags": ["routing"],
            "learning_objectives": ["Understand routing"],
            "summary": "Original summary",
            "key_takeaways": ["Key 1"],
            "sections": [],
            "approval_status": "approved",
            "content_format": "html_package",
            "html_package": {
                "current_version": 2,
                "storage_prefix": v2_entry["storage_prefix"],
                "entry_file": "index.html",
                "content_checksum": v2_entry["checksum"],
                "bridge_protocol_version": 1,
                "published_at": "2026-12-02T00:00:00Z",
                "published_by": "cli-publisher",
                "revision": 2,
                "versions": [v1_entry, v2_entry],
            },
            "last_updated": "2026-12-02T00:00:00Z",
        }
    )

    try:
        csrf, _ = _login("admin@sst.scaler.com", "admin")
        put_res = client.put(
            f"/api/notes/{note_id}",
            headers={"x-csrf-token": csrf},
            json={
                "note_id": note_id,
                "term": "Term 5",
                "subject_code": "CN",
                "topic_title": "Updated Studio Title",
                "tags": ["routing", "updated"],
                "learning_objectives": ["Understand routing"],
                "summary": "Updated summary from Note Studio",
                "key_takeaways": ["Key 1", "Key 2"],
                "sections": [],
                "approval_status": "approved",
            },
        )
        assert put_res.status_code == 200, put_res.text
        body = put_res.json()
        assert body["schema_version"] == 2
        assert body["content_format"] == "html_package"
        assert body["topic_title"] == "Updated Studio Title"
        assert body["html_package"]["current_version"] == 2
        assert len(body["html_package"]["versions"]) == 2
        assert [v["version"] for v in body["html_package"]["versions"]] == [1, 2]
    finally:
        in_memory_store.delete_note(note_id)


def test_f03_annotation_collection_ownership_and_referential_integrity():
    ensure_in_memory_seeded()

    # User A creates a collection
    csrf_a, user_a = _login("f03a.25bcs101@sst.scaler.com", "a")
    col_a = client.post(
        "/api/annotation-collections",
        headers={"x-csrf-token": csrf_a},
        json={"name": "User A Collection", "description": ""},
    )
    assert col_a.status_code == 201, col_a.text
    col_a_id = col_a.json()["id"]

    # User B creates a collection
    csrf_b, user_b = _login("f03b.25bcs102@sst.scaler.com", "b")
    col_b = client.post(
        "/api/annotation-collections",
        headers={"x-csrf-token": csrf_b},
        json={"name": "User B Private Collection", "description": ""},
    )
    assert col_b.status_code == 201, col_b.text
    col_b_id = col_b.json()["id"]

    # Back to User A
    csrf_a, _ = _login("f03a.25bcs101@sst.scaler.com", "a")

    # 1. User A cannot create annotation referencing User B's collection
    bad_create = client.post(
        "/api/annotations",
        headers={"x-csrf-token": csrf_a},
        json={
            "lecture_id": "cn-t5-l06",
            "section_id": "sec-1",
            "block_id": "blk-1",
            "selected_text": "Dijkstra invariant",
            "collection_id": col_b_id,
        },
    )
    assert bad_create.status_code == 404

    # 2. User A cannot create annotation referencing nonexistent collection
    missing_create = client.post(
        "/api/annotations",
        headers={"x-csrf-token": csrf_a},
        json={
            "lecture_id": "cn-t5-l06",
            "section_id": "sec-1",
            "block_id": "blk-1",
            "selected_text": "Dijkstra invariant",
            "collection_id": "col_does_not_exist",
        },
    )
    assert missing_create.status_code == 404

    # 3. User A can create annotation with own collection
    good_create = client.post(
        "/api/annotations",
        headers={"x-csrf-token": csrf_a},
        json={
            "lecture_id": "cn-t5-l06",
            "section_id": "sec-1",
            "block_id": "blk-1",
            "selected_text": "Dijkstra invariant",
            "collection_id": col_a_id,
        },
    )
    assert good_create.status_code == 201, good_create.text
    ann_id = good_create.json()["id"]
    assert good_create.json()["collection_id"] == col_a_id

    # 4. User A cannot patch annotation to User B's collection
    bad_patch = client.patch(
        f"/api/annotations/{ann_id}",
        headers={"x-csrf-token": csrf_a},
        json={"collection_id": col_b_id},
    )
    assert bad_patch.status_code == 404

    # 5. User A can clear collection with null
    clear_patch = client.patch(
        f"/api/annotations/{ann_id}",
        headers={"x-csrf-token": csrf_a},
        json={"collection_id": None},
    )
    assert clear_patch.status_code == 200
    assert clear_patch.json()["collection_id"] is None

    # 6. Deleting col_a then attempting to assign it fails with 404
    del_col = client.delete(f"/api/annotation-collections/{col_a_id}", headers={"x-csrf-token": csrf_a})
    assert del_col.status_code == 204
    deleted_patch = client.patch(
        f"/api/annotations/{ann_id}",
        headers={"x-csrf-token": csrf_a},
        json={"collection_id": col_a_id},
    )
    assert deleted_patch.status_code == 404


def test_f04_annotation_rate_limits_and_concurrent_quotas(monkeypatch):
    ensure_in_memory_seeded()
    monkeypatch.setattr(settings, "RATE_LIMIT_ANNOTATION_WRITE_MAX", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_ANNOTATION_WRITE_WINDOW", 60)
    monkeypatch.setattr(settings, "MAX_ANNOTATIONS_PER_USER", 50)
    monkeypatch.setattr(settings, "MAX_ANNOTATION_COLLECTIONS_PER_USER", 2)

    csrf, user_id = _login("f04rate.25bcs103@sst.scaler.com", "r")
    for i in range(3):
        r = client.post(
            "/api/annotations",
            headers={"x-csrf-token": csrf},
            json={
                "lecture_id": "cn-t5-l06",
                "section_id": "sec-1",
                "block_id": "blk-1",
                "selected_text": f"Passage {i}",
            },
        )
        assert r.status_code == 201, r.text

    # 4th write exceeds rate limit -> 429
    r4 = client.post(
        "/api/annotations",
        headers={"x-csrf-token": csrf},
        json={
            "lecture_id": "cn-t5-l06",
            "section_id": "sec-1",
            "block_id": "blk-1",
            "selected_text": "Passage 4",
        },
    )
    assert r4.status_code == 429

    # Concurrent repository-level quota enforcement (max 2 collections)
    repos = get_repositories()

    def _create_col(idx: int):
        try:
            repos.annotations.create_collection(user_id, f"Col-{idx}", max_collections=2)
            return "ok"
        except Exception:
            return "rejected"

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = list(pool.map(_create_col, range(5)))

    assert outcomes.count("ok") == 2
    assert outcomes.count("rejected") == 3
    assert repos.annotations.count_collections(user_id) == 2


def test_f05_account_deletion_partial_failure_and_retry(monkeypatch):
    ensure_in_memory_seeded()
    csrf, user_id = _login("f05del.25bcs104@sst.scaler.com", "d")
    user1_client = TestClient(app)
    r_u1 = user1_client.post("/api/auth/google", json={"id_token": "mock:f05del.25bcs104@sst.scaler.com"})
    assert r_u1.status_code == 200

    # Seed private annotation and a comment
    ann_res = client.post(
        "/api/annotations",
        headers={"x-csrf-token": csrf},
        json={
            "lecture_id": "cn-t5-l06",
            "section_id": "sec-1",
            "block_id": "blk-1",
            "selected_text": "Private highlight",
        },
    )
    assert ann_res.status_code == 201
    c_res = client.post(
        "/api/notes/cn-t5-l06/comments",
        headers={"x-csrf-token": csrf},
        json={"content": "My parent comment for deletion test"},
    )
    assert c_res.status_code == 201
    comment_id = c_res.json()["id"]

    # Reply from another user so parent comment must be anonymized
    csrf2, _ = _login("f05reply.25bcs105@sst.scaler.com", "d2")
    r_res = client.post(
        "/api/notes/cn-t5-l06/comments",
        headers={"x-csrf-token": csrf2},
        json={"content": "Active reply", "parent_id": comment_id},
    )
    assert r_res.status_code == 201

    # Inject a simulated crash right before Phase 3 user removal (or during comment cleanup)
    orig_delete_user = in_memory_store.delete_user

    def _failing_once(uid: str):
        # Run Phase 1 tombstone + session clear, then fail before cleanup finishes
        user = in_memory_store.users.get(uid)
        if user:
            user["status"] = "deletion_pending"
        with in_memory_store._session_lock:
            in_memory_store.sessions = {
                k: v for k, v in in_memory_store.sessions.items() if v.get("user_id") != uid
            }
        raise RuntimeError("Simulated DB failure mid-deletion")

    monkeypatch.setattr(in_memory_store, "delete_user", _failing_once)
    with pytest.raises(RuntimeError, match="Simulated DB failure"):
        get_repositories().users.delete_cascade(user_id)

    # Account is now locked out (401 on /api/users/me) and cannot re-login (409)
    me_res = user1_client.get("/api/users/me")
    # Re-login attempt must fail with 409 while deletion_pending
    relogin_res = client.post("/api/auth/google", json={"id_token": "mock:f05del.25bcs104@sst.scaler.com"})
    assert relogin_res.status_code == 409
    assert me_res.status_code == 401

    # Restore real delete_user and retry
    monkeypatch.setattr(in_memory_store, "delete_user", orig_delete_user)
    get_repositories().users.delete_cascade(user_id)

    assert in_memory_store.get_user_by_id(user_id) is None
    assert not any(a.get("user_id") == user_id for a in in_memory_store.annotations.values())
    assert in_memory_store.comments[comment_id]["user_id"] == "[deleted]"
    assert in_memory_store.comments[comment_id]["content"] == "[Deleted]"

    # Repeated call is safe and idempotent
    get_repositories().users.delete_cascade(user_id)


def test_f06_concurrent_lecture_publish_and_rollback(tmp_path: Path, monkeypatch):
    ensure_in_memory_seeded()
    monkeypatch.setattr(settings, "SPECIAL_EMAILS", "admin@sst.scaler.com")
    note_id = "f06-concurrent-pub"
    pub_dir = tmp_path / "published"
    add_published_version(pub_dir, note_id, 1, fixture_asset_files("v1"))
    add_published_version(pub_dir, note_id, 2, fixture_asset_files("v2"))
    add_published_version(pub_dir, note_id, 3, fixture_asset_files("v3"))

    try:
        # Publish v1
        r1 = publish_lecture(note_id, version=1, actor="pub-1", published_dir=pub_dir)
        assert r1["html_package"]["current_version"] == 1

        # Concurrent publish of v2 and v3
        with ThreadPoolExecutor(max_workers=2) as pool:
            f2 = pool.submit(publish_lecture, note_id, 2, "pub-2", pub_dir)
            f3 = pool.submit(publish_lecture, note_id, 3, "pub-3", pub_dir)
            f2.result()
            f3.result()

        doc = get_repositories().notes.get_by_id(note_id)
        assert doc is not None
        vers = {v["version"] for v in doc["html_package"]["versions"]}
        assert vers == {1, 2, 3}
        assert doc["html_package"]["current_version"] in {2, 3}

        # Idempotent re-publish of v2
        r2_again = publish_lecture(note_id, version=2, actor="pub-2", published_dir=pub_dir)
        assert {v["version"] for v in r2_again["html_package"]["versions"]} == {1, 2, 3}

        # Checksum conflict under existing version number is rejected
        index_path = pub_dir / "index.json"
        import json

        idx = json.loads(index_path.read_text(encoding="utf-8"))
        # Tamper v2 to v3's dir checksum test -> use mismatch via direct repo call
        with pytest.raises(ValueError, match="different checksum"):
            get_repositories().notes.publish_html_package_version(
                note_id,
                term="Term 5",
                term_number=5,
                subject_code="CS",
                topic_title="Conflict",
                version_entry={
                    "version": 2,
                    "checksum": "f" * 64,
                    "storage_prefix": f"lectures/{note_id}/versions/2",
                    "entry_file": "index.html",
                    "bridge_protocol_version": 1,
                    "status": "published",
                    "created_at": "2026-12-06T00:00:00Z",
                    "created_by": "pub-x",
                },
                now_iso="2026-12-06T00:00:00Z",
                actor="pub-x",
            )
        assert idx["lectures"][note_id][0]["version"] == 1

        # Rollback to v1 preserves all 3 immutable versions
        csrf, _ = _login("admin@sst.scaler.com", "admin")
        rb = client.post(
            f"/api/notes/{note_id}/versions/1/rollback",
            headers={"x-csrf-token": csrf},
        )
        assert rb.status_code == 200, rb.text
        after_rb = get_repositories().notes.get_by_id(note_id)
        assert after_rb["html_package"]["current_version"] == 1
        assert {v["version"] for v in after_rb["html_package"]["versions"]} == {1, 2, 3}
    finally:
        in_memory_store.delete_note(note_id)
