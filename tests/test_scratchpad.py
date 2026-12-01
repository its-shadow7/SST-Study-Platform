import uuid
import pytest
from fastapi.testclient import TestClient
from api.core.config import settings
from api.index import app
from api.core.database import in_memory_store, get_mongo_db


@pytest.fixture(autouse=True)
def setup_test_env(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    # Clear in-memory stores for clean testing
    in_memory_store.scratchpads.clear()
    in_memory_store.users.clear()
    in_memory_store.sub_to_id.clear()
    in_memory_store.username_to_id.clear()
    for stale_id in [nid for nid in in_memory_store.notes if nid.startswith("test-note-")]:
        in_memory_store.delete_note(stale_id)
    # Clean up test scratchpads & notes in MongoDB if connected
    db = get_mongo_db()
    if db is not None:
        db.scratchpads.delete_many({"note_id": {"$regex": "^test-note-"}})
        db.notes.delete_many({"note_id": {"$regex": "^test-note-"}})


def _new_test_note(term_number: int = 1, approval_status: str = "approved") -> str:
    note_id = f"test-note-{uuid.uuid4().hex[:8]}"
    payload = {
        "schema_version": 1,
        "note_id": note_id,
        "term": f"Term {term_number}",
        "term_number": term_number,
        "subject_code": "TST",
        "topic_title": f"Test Scratchpad Note {note_id}",
        "summary": "Fixture note for scratchpad tests",
        "sections": [],
        "approval_status": approval_status,
        "last_updated": "2026-10-27T00:00:00Z",
    }
    in_memory_store.save_note(payload)
    db = get_mongo_db()
    if db is not None:
        db.notes.update_one({"note_id": note_id}, {"$set": payload}, upsert=True)
    return note_id


def _login(client: TestClient, email: str = "alice.25bcs10001@sst.scaler.com"):
    resp = client.post("/api/auth/google", json={"id_token": f"mock:{email}"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    csrf = data["csrf_token"]
    user_id = data["user"]["user_id"]
    return csrf, user_id


def test_scratchpad_requires_jwt():
    client = TestClient(app)
    # GET summary
    res_summary = client.get("/api/scratchpads/summary")
    assert res_summary.status_code == 401

    # GET note scratchpad
    res_get = client.get("/api/notes/test-note-1/scratchpad")
    assert res_get.status_code == 401

    # PUT note scratchpad
    res_put = client.put("/api/notes/test-note-1/scratchpad", json={"content": "Notes"})
    assert res_put.status_code == 401


def test_scratchpad_get_default_empty():
    client = TestClient(app)
    csrf, user_id = _login(client, f"student_{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    res = client.get(f"/api/notes/{note_id}/scratchpad")
    assert res.status_code == 200
    data = res.json()
    assert data["content"] == ""
    assert data["updated_at"] is None
    assert data["note_id"] == note_id


def test_scratchpad_upsert_and_summary():
    client = TestClient(app)
    csrf, user_id = _login(client, f"student_{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note1 = _new_test_note()
    note2 = _new_test_note()

    # 1. Summary initially empty
    sum_res1 = client.get("/api/scratchpads/summary")
    assert sum_res1.status_code == 200
    assert sum_res1.json()["note_ids"] == []

    # 2. Put note 1
    content1 = "## Key concepts\n- KaTeX: $E = mc^2$\n- AI summary notes."
    put_res1 = client.put(
        f"/api/notes/{note1}/scratchpad",
        json={"content": content1},
        headers={"x-csrf-token": csrf},
    )
    assert put_res1.status_code == 200
    assert put_res1.json()["content"] == content1
    assert put_res1.json()["updated_at"] is not None

    # 3. Put note 2
    content2 = "TCP Three-way handshake:\n1. SYN\n2. SYN-ACK\n3. ACK"
    put_res2 = client.put(
        f"/api/notes/{note2}/scratchpad",
        json={"content": content2},
        headers={"x-csrf-token": csrf},
    )
    assert put_res2.status_code == 200

    # 4. Summary now contains both notes
    sum_res2 = client.get("/api/scratchpads/summary")
    assert sum_res2.status_code == 200
    note_ids = sum_res2.json()["note_ids"]
    assert note1 in note_ids
    assert note2 in note_ids

    # 5. Emptying note 1 removes it from summary
    put_empty = client.put(
        f"/api/notes/{note1}/scratchpad",
        json={"content": ""},
        headers={"x-csrf-token": csrf},
    )
    assert put_empty.status_code == 200
    sum_res3 = client.get("/api/scratchpads/summary")
    assert note1 not in sum_res3.json()["note_ids"]
    assert note2 in sum_res3.json()["note_ids"]


def test_scratchpad_max_length_validation():
    client = TestClient(app)
    csrf, user_id = _login(client, f"student_{uuid.uuid4().hex[:6]}@sst.scaler.com")
    note_id = _new_test_note()

    # Content within limit (30,000 chars)
    valid_content = "A" * 30000
    res_valid = client.put(
        f"/api/notes/{note_id}/scratchpad",
        json={"content": valid_content},
        headers={"x-csrf-token": csrf},
    )
    assert res_valid.status_code == 200

    # Content exceeding limit (30,001 chars)
    invalid_content = "A" * 30001
    res_invalid = client.put(
        f"/api/notes/{note_id}/scratchpad",
        json={"content": invalid_content},
        headers={"x-csrf-token": csrf},
    )
    assert res_invalid.status_code == 422


def test_scratchpad_requires_csrf_and_note_access():
    """PUT scratchpad requires valid CSRF, and GET/PUT enforce note existence, term bounds, and approval status."""
    y1_client = TestClient(app)
    y1_csrf, _ = _login(y1_client, f"y1.{uuid.uuid4().hex[:6]}.26bcs101@sst.scaler.com")

    valid_note = _new_test_note(term_number=1, approval_status="approved")
    t5_note = _new_test_note(term_number=5, approval_status="approved")
    draft_note = _new_test_note(term_number=1, approval_status="draft")

    # 1. Missing / wrong CSRF on PUT -> 403
    no_csrf_res = y1_client.put(f"/api/notes/{valid_note}/scratchpad", json={"content": "No CSRF"})
    assert no_csrf_res.status_code == 403

    bad_csrf_res = y1_client.put(
        f"/api/notes/{valid_note}/scratchpad",
        json={"content": "Bad CSRF"},
        headers={"x-csrf-token": "wrong-csrf-token"},
    )
    assert bad_csrf_res.status_code == 403

    # 2. Missing note -> 404
    missing_id = f"test-note-missing-{uuid.uuid4().hex[:6]}"
    assert y1_client.get(f"/api/notes/{missing_id}/scratchpad").status_code == 404
    assert y1_client.put(
        f"/api/notes/{missing_id}/scratchpad",
        json={"content": "Note missing"},
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 404

    # 3. Term-restricted note -> 403 for Year 1 student
    assert y1_client.get(f"/api/notes/{t5_note}/scratchpad").status_code == 403
    assert y1_client.put(
        f"/api/notes/{t5_note}/scratchpad",
        json={"content": "Locked term"},
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 403

    # 4. Unpublished draft note -> 403 for student
    assert y1_client.get(f"/api/notes/{draft_note}/scratchpad").status_code == 403
    assert y1_client.put(
        f"/api/notes/{draft_note}/scratchpad",
        json={"content": "Draft note"},
        headers={"x-csrf-token": y1_csrf},
    ).status_code == 403
