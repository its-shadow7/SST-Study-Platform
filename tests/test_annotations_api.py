"""API tests for annotations and collections (CRUD, search/filter/pagination, isolation, CSRF, term-lock, cascade)."""

import uuid
from fastapi.testclient import TestClient

from api.core.database import in_memory_store
from api.index import app


def _login(client: TestClient, email: str):
    resp = client.post("/api/auth/google", json={"id_token": f"mock:{email}"})
    assert resp.status_code == 200
    return resp.json()["csrf_token"], resp.json()["user"]


def test_annotations_crud_search_pagination_and_collections():
    client = TestClient(app)
    csrf, user = _login(client, f"ann.{uuid.uuid4().hex[:6]}.25bcs301@sst.scaler.com")

    # 1. Create collection
    col_resp = client.post(
        "/api/annotation-collections",
        json={"name": "Midterm Prep", "description": "CN routing notes"},
        headers={"x-csrf-token": csrf},
    )
    assert col_resp.status_code == 201
    col_id = col_resp.json()["id"]

    # 2. Create two annotations on an accessible lecture (cn-t5-l06)
    a1_resp = client.post(
        "/api/annotations",
        json={
            "lecture_id": "cn-t5-l06",
            "section_id": "sec-l06-01",
            "block_id": "blk-l06-01-greedy",
            "selected_text": "greedy invariant",
            "prefix": "operates on a ",
            "suffix": ": whenever",
            "start_offset": 35,
            "end_offset": 51,
            "content_version": 1,
            "color": "yellow",
            "note": "Key Dijkstra assumption",
            "tags": ["Dijkstra", "Exam"],
            "collection_id": col_id,
        },
        headers={"x-csrf-token": csrf},
    )
    assert a1_resp.status_code == 201
    a1 = a1_resp.json()
    assert a1["user_id"] == user["user_id"]
    assert a1["tags"] == ["dijkstra", "exam"]

    a2_resp = client.post(
        "/api/annotations",
        json={
            "lecture_id": "cn-t5-l06",
            "section_id": "sec-l06-03",
            "block_id": "blk-l06-03-bellman",
            "selected_text": "Bellman-Ford algorithm",
            "color": "blue",
            "note": "",
            "tags": ["bellman-ford"],
        },
        headers={"x-csrf-token": csrf},
    )
    assert a2_resp.status_code == 201
    a2 = a2_resp.json()

    # 3. Search, color filter, tag filter, pagination
    q_res = client.get("/api/annotations?q=Dijkstra").json()
    assert q_res["total"] == 1
    assert q_res["items"][0]["id"] == a1["id"]

    page1 = client.get("/api/annotations?limit=1&offset=0").json()
    assert page1["total"] == 2
    assert page1["has_more"] is True
    assert len(page1["items"]) == 1

    lec_res = client.get("/api/notes/cn-t5-l06/annotations").json()
    assert lec_res["total"] == 2

    # 4. Update annotation (color, note, status)
    patch_res = client.patch(
        f"/api/annotations/{a2['id']}",
        json={"color": "green", "note": "Handles negative edges", "status": "detached"},
        headers={"x-csrf-token": csrf},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["color"] == "green"
    assert patch_res.json()["status"] == "detached"

    # 5. Deleting collection unsets collection_id on annotations
    assert client.delete(f"/api/annotation-collections/{col_id}", headers={"x-csrf-token": csrf}).status_code == 204
    after_col = client.get("/api/annotations?lecture_id=cn-t5-l06").json()
    a1_after = next(i for i in after_col["items"] if i["id"] == a1["id"])
    assert a1_after["collection_id"] is None

    # 6. Delete annotation
    assert client.delete(f"/api/annotations/{a1['id']}", headers={"x-csrf-token": csrf}).status_code == 204
    assert client.get("/api/annotations").json()["total"] == 1


def test_annotations_user_isolation_csrf_termlock_and_account_deletion():
    locked_id = "test-locked-t12-ann"
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": locked_id,
        "term": "Term 12",
        "term_number": 12,
        "subject_code": "CS",
        "topic_title": "Locked T12 Note",
        "summary": "Locked",
        "sections": [],
        "approval_status": "approved",
        "last_updated": "2026-12-03T00:00:00Z",
    })
    try:
        client_a = TestClient(app)
        csrf_a, user_a = _login(client_a, f"anna.{uuid.uuid4().hex[:6]}.25bcs302@sst.scaler.com")

        client_b = TestClient(app)
        csrf_b, _ = _login(client_b, f"annb.{uuid.uuid4().hex[:6]}.25bcs303@sst.scaler.com")

        # CSRF required on POST
        assert (
            client_a.post(
                "/api/annotations",
                json={
                    "lecture_id": "cn-t5-l06",
                    "section_id": "sec-1",
                    "block_id": "blk-1",
                    "selected_text": "hello",
                },
            ).status_code
            == 403
        )

        # Term-lock enforced on locked lecture
        assert (
            client_a.post(
                "/api/annotations",
                json={
                    "lecture_id": locked_id,
                    "section_id": "sec-1",
                    "block_id": "blk-1",
                    "selected_text": "hello",
                },
                headers={"x-csrf-token": csrf_a},
            ).status_code
            == 403
        )

        # User A creates annotation
        created = client_a.post(
            "/api/annotations",
            json={
                "lecture_id": "cn-t5-l06",
                "section_id": "sec-1",
                "block_id": "blk-1",
                "selected_text": "private highlight",
            },
            headers={"x-csrf-token": csrf_a},
        ).json()

        # User B cannot see, update, or delete User A's annotation
        assert client_b.get("/api/annotations").json()["total"] == 0
        assert (
            client_b.patch(
                f"/api/annotations/{created['id']}",
                json={"note": "hacked"},
                headers={"x-csrf-token": csrf_b},
            ).status_code
            == 404
        )
        assert (
            client_b.delete(
                f"/api/annotations/{created['id']}",
                headers={"x-csrf-token": csrf_b},
            ).status_code
            == 404
        )

        # Account deletion removes User A's annotations
        assert client_a.delete("/api/users/me", headers={"x-csrf-token": csrf_a}).status_code == 204
        assert not any(a.get("user_id") == user_a["user_id"] for a in in_memory_store.annotations.values())
    finally:
        in_memory_store.delete_note(locked_id)


def test_annotation_cursor_fingerprint_rejects_mismatched_filters():
    client = TestClient(app)
    csrf_a, _ = _login(client, f"cur_a.{uuid.uuid4().hex[:6]}.25bcs301@sst.scaler.com")
    client_b = TestClient(app)
    csrf_b, _ = _login(client_b, f"cur_b.{uuid.uuid4().hex[:6]}.25bcs302@sst.scaler.com")
    for idx in range(4):
        res = client.post(
            "/api/annotations",
            json={
                "lecture_id": "cn-t5-l06",
                "section_id": "sec-1",
                "block_id": f"blk-{idx}",
                "selected_text": f"Highlighted phrase {idx}",
                "start_offset": idx,
                "end_offset": idx + 5,
                "color": "yellow" if idx % 2 == 0 else "blue",
                "note": "important" if idx % 2 == 0 else "",
                "tags": ["exam"],
            },
            headers={"x-csrf-token": csrf_a},
        )
        assert res.status_code == 201

    page1 = client.get("/api/annotations?limit=2&sort=newest")
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["has_more"] is True
    cursor = body1["next_cursor"]
    assert cursor

    # Valid continuation with identical filters succeeds
    page2 = client.get(f"/api/annotations?limit=2&sort=newest&cursor={cursor}")
    assert page2.status_code == 200
    ids1 = {a["id"] for a in body1["items"]}
    ids2 = {a["id"] for a in page2.json()["items"]}
    assert ids1.isdisjoint(ids2)

    # Reusing cursor with any changed filter, sort, or user must fail with 400
    for mismatch_qs in (
        f"sort=oldest&cursor={cursor}",
        f"sort=newest&lecture_id=cn-t5-l02&cursor={cursor}",
        f"sort=newest&q=phrase&cursor={cursor}",
        f"sort=newest&color=yellow&cursor={cursor}",
        f"sort=newest&tag=exam&cursor={cursor}",
        f"sort=newest&has_note=true&cursor={cursor}",
        f"sort=newest&status=anchored&cursor={cursor}",
    ):
        bad = client.get(f"/api/annotations?limit=2&{mismatch_qs}")
        assert bad.status_code == 400, f"Expected 400 for {mismatch_qs}, got {bad.status_code}"

    # Different user cannot use User A's cursor
    other_user_res = client_b.get(f"/api/annotations?limit=2&sort=newest&cursor={cursor}")
    assert other_user_res.status_code == 400

    assert client.delete("/api/users/me", headers={"x-csrf-token": csrf_a}).status_code == 204
    assert client_b.delete("/api/users/me", headers={"x-csrf-token": csrf_b}).status_code == 204


def test_annotation_offset_invariants_at_api_boundary():
    client = TestClient(app)
    csrf, _ = _login(client, f"offs.{uuid.uuid4().hex[:6]}.25bcs305@sst.scaler.com")

    base_payload = {
        "lecture_id": "cn-t5-l06",
        "section_id": "sec-1",
        "block_id": "blk-1",
        "selected_text": "offset check",
    }

    # Invalid: end_offset < start_offset -> 422
    bad_order = client.post(
        "/api/annotations",
        json={**base_payload, "start_offset": 10, "end_offset": 4},
        headers={"x-csrf-token": csrf},
    )
    assert bad_order.status_code == 422

    # Invalid: negative offsets -> 422
    bad_neg = client.post(
        "/api/annotations",
        json={**base_payload, "start_offset": -1, "end_offset": 5},
        headers={"x-csrf-token": csrf},
    )
    assert bad_neg.status_code == 422

    # Valid: end_offset == start_offset -> 201
    eq_res = client.post(
        "/api/annotations",
        json={**base_payload, "start_offset": 5, "end_offset": 5},
        headers={"x-csrf-token": csrf},
    )
    assert eq_res.status_code == 201

    # Valid: end_offset > start_offset -> 201
    gt_res = client.post(
        "/api/annotations",
        json={**base_payload, "start_offset": 5, "end_offset": 17},
        headers={"x-csrf-token": csrf},
    )
    assert gt_res.status_code == 201

    assert client.delete("/api/users/me", headers={"x-csrf-token": csrf}).status_code == 204


def test_patch_annotation_rejects_null_for_non_nullable_fields():
    client = TestClient(app)
    csrf, _ = _login(client, f"nullpatch.{uuid.uuid4().hex[:6]}.25bcs306@sst.scaler.com")

    col_res = client.post(
        "/api/annotation-collections",
        json={"name": "Important"},
        headers={"x-csrf-token": csrf},
    )
    assert col_res.status_code == 201
    col_id = col_res.json()["id"]

    created = client.post(
        "/api/annotations",
        json={
            "lecture_id": "cn-t5-l06",
            "section_id": "sec-1",
            "block_id": "blk-null",
            "selected_text": "null guard check",
            "start_offset": 0,
            "end_offset": 16,
            "collection_id": col_id,
        },
        headers={"x-csrf-token": csrf},
    )
    assert created.status_code == 201
    ann_id = created.json()["id"]

    # Non-nullable fields must return 422 instead of persisting null and crashing GETs
    for bad_field in ("color", "note", "tags", "status"):
        bad = client.patch(
            f"/api/annotations/{ann_id}",
            json={bad_field: None},
            headers={"x-csrf-token": csrf},
        )
        assert bad.status_code == 422, f"Expected 422 for null {bad_field}, got {bad.status_code}"

    # Nullable collection_id=null continues to unassign cleanly
    ok = client.patch(
        f"/api/annotations/{ann_id}",
        json={"collection_id": None},
        headers={"x-csrf-token": csrf},
    )
    assert ok.status_code == 200
    assert ok.json()["collection_id"] is None

    # Subsequent reads remain healthy (200 OK)
    assert client.get("/api/annotations").status_code == 200
    assert client.get("/api/notes/cn-t5-l06/annotations").status_code == 200
    assert client.delete("/api/users/me", headers={"x-csrf-token": csrf}).status_code == 204

