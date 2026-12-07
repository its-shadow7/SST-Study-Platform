"""Pass 3 tests for F12 cursor pagination across annotations, moderation queue, and audit logs."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.core.config import settings
from api.core.database import in_memory_store
from api.core.seeder import ensure_in_memory_seeded
from api.index import app

client = TestClient(app)


def _login(email: str) -> str:
    res = client.post("/api/auth/google", json={"id_token": f"mock:{email}"})
    assert res.status_code == 200, res.text
    return res.json()["csrf_token"]


def test_f12_annotations_cursor_pagination_and_validation():
    ensure_in_memory_seeded()
    csrf = _login("f12ann.25bcs111@sst.scaler.com")

    created_ids = []
    for i in range(5):
        r = client.post(
            "/api/annotations",
            headers={"x-csrf-token": csrf},
            json={
                "lecture_id": "cn-t5-l06",
                "section_id": "sec-1",
                "block_id": "blk-1",
                "selected_text": f"Cursor item {i}",
                "note": "" if i % 2 == 0 else f"Note {i}",
            },
        )
        assert r.status_code == 201, r.text
        created_ids.append(r.json()["id"])

    # Page 1 (newest)
    p1 = client.get("/api/annotations?sort=newest&limit=2")
    assert p1.status_code == 200
    d1 = p1.json()
    assert len(d1["items"]) == 2
    assert d1["has_more"] is True
    assert d1["next_cursor"]

    # Page 2 via cursor
    p2 = client.get(f"/api/annotations?sort=newest&limit=2&cursor={d1['next_cursor']}")
    assert p2.status_code == 200
    d2 = p2.json()
    assert len(d2["items"]) == 2
    assert d2["has_more"] is True
    assert {x["id"] for x in d1["items"]}.isdisjoint({x["id"] for x in d2["items"]})

    # Page 3 via cursor
    p3 = client.get(f"/api/annotations?sort=newest&limit=2&cursor={d2['next_cursor']}")
    assert p3.status_code == 200
    d3 = p3.json()
    assert len(d3["items"]) == 1
    assert d3["has_more"] is False
    assert d3["next_cursor"] is None

    # Sort mismatch cursor -> 400
    bad_sort = client.get(f"/api/annotations?sort=oldest&limit=2&cursor={d1['next_cursor']}")
    assert bad_sort.status_code == 400

    # Malformed cursor -> 400
    bad_cur = client.get("/api/annotations?cursor=not-a-valid-cursor")
    assert bad_cur.status_code == 400

    # has_note=false + cursor works cleanly without $or collision
    hn1 = client.get("/api/annotations?has_note=false&limit=2")
    assert hn1.status_code == 200
    if hn1.json()["next_cursor"]:
        hn2 = client.get(f"/api/annotations?has_note=false&limit=2&cursor={hn1.json()['next_cursor']}")
        assert hn2.status_code == 200


def test_f12_moderation_queue_and_audit_log_pagination(monkeypatch):
    ensure_in_memory_seeded()
    monkeypatch.setattr(settings, "SPECIAL_EMAILS", "admin@sst.scaler.com")
    _login("admin@sst.scaler.com")

    # Seed 4 flagged comments (2 reported, 2 quarantined) and 4 audit logs
    for i in range(4):
        in_memory_store.comments[f"f12-c-{i}"] = {
            "id": f"f12-c-{i}",
            "note_id": "cn-t5-l06",
            "user_id": "user-1",
            "content": f"Flagged {i}",
            "parent_id": None,
            "status": "reported" if i < 2 else "quarantined",
            "moderation_reasons": ["test"],
            "reported_by": ["r1"],
            "report_history": [],
            "upvoted_by": [],
            "downvoted_by": [],
            "score": 0,
            "created_at": f"2026-12-06T00:00:0{i}Z",
            "updated_at": f"2026-12-06T00:00:0{i}Z",
        }
        in_memory_store.add_audit_log(
            action="approved",
            comment_id=f"f12-c-{i}",
            moderator_id="admin-1",
            moderator_name="Admin",
            moderator_role="admin",
            note_id="cn-t5-l06",
        )

    q1 = client.get("/api/moderation/queue?limit=2")
    assert q1.status_code == 200
    qd1 = q1.json()
    assert len(qd1["queue"]) == 2
    assert qd1["has_more"] is True
    assert qd1["next_cursor"]

    q2 = client.get(f"/api/moderation/queue?limit=2&cursor={qd1['next_cursor']}")
    assert q2.status_code == 200
    assert {x["id"] for x in qd1["queue"]}.isdisjoint({x["id"] for x in q2.json()["queue"]})

    q_rep = client.get("/api/moderation/queue?status=reported&limit=10")
    assert q_rep.status_code == 200
    assert all(x["status"] == "reported" for x in q_rep.json()["queue"])

    a1 = client.get("/api/moderation/audit-log?limit=2")
    assert a1.status_code == 200
    ad1 = a1.json()
    assert len(ad1["logs"]) == 2
    assert ad1["has_more"] is True
    a2 = client.get(f"/api/moderation/audit-log?limit=2&cursor={ad1['next_cursor']}")
    assert a2.status_code == 200
    assert {x["id"] for x in ad1["logs"]}.isdisjoint({x["id"] for x in a2.json()["logs"]})

    # Invalid cursor -> 400
    assert client.get("/api/moderation/queue?cursor=bad").status_code == 400
    assert client.get("/api/moderation/audit-log?cursor=bad").status_code == 400
