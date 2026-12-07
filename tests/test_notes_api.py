"""
Tests for the Notes REST API (/api/notes), term-level access enforcement,
startup catalogue seeding, projection efficiency, and Moderator Note Studio CRUD.
"""

import pytest
from fastapi.testclient import TestClient
from api.core.config import settings
from api.core.database import in_memory_store, seed_initial_notes


def _with_cookies(cookies, headers=None):
    merged = dict(headers or {})
    if cookies:
        merged["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
    return merged


@pytest.fixture(autouse=False)
def dev_mode(monkeypatch):
    """Patch settings so mock tokens are accepted in local development."""
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)


@pytest.fixture()
def client(dev_mode):
    """FastAPI TestClient in dev mode with seeded InMemoryStore."""
    from api.index import app
    # Ensure startup seeding is populated
    seed_initial_notes(None)
    return TestClient(app)


# ---------------------------------------------------------------------------
# Test 1: Startup Seeding Verification
# ---------------------------------------------------------------------------

def test_startup_fixtures_seeded_into_in_memory_store():
    """Confirms that startup fixture seeding populates all lecture notes into InMemoryStore."""
    seed_initial_notes(None)
    notes = in_memory_store.list_notes(include_drafts=True)
    assert len(notes) >= 3, f"Expected at least 3 fixture notes, found {len(notes)}"
    
    note_ids = {n["note_id"] for n in notes}
    assert "cn-lecture-01-introduction" in note_ids
    assert "cml-lecture-01-linear-regression" in note_ids


# ---------------------------------------------------------------------------
# Test 2: Unauthenticated Access Blocked
# ---------------------------------------------------------------------------

def test_unauthenticated_note_endpoints_rejected(client):
    """Unauthenticated requests to /api/notes or /api/notes/{id} return 401 Unauthorized."""
    resp_index = client.get("/api/notes")
    assert resp_index.status_code == 401
    assert resp_index.json()["error"] == "UNAUTHORIZED"

    resp_note = client.get("/api/notes/cn-lecture-01-introduction")
    assert resp_note.status_code == 401
    assert resp_note.json()["error"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------
# Test 3: Term-Level Access Gating on Note Catalogue (GET /api/notes)
# ---------------------------------------------------------------------------

def test_term_access_catalogue_filtering_by_year_of_study(client):
    """
    Year 1 student (e.g. student.26bcs001@sst.scaler.com -> admitted 2026 -> Year 1 -> max_allowed_term=4)
    only receives notes with term_number <= 4 in GET /api/notes.
    Higher-term notes (e.g. Term 5) are excluded from the response.
    """
    login_resp = client.post("/api/auth/google", json={"id_token": "mock:student.26bcs001@sst.scaler.com"})
    assert login_resp.status_code == 200
    cookies = login_resp.cookies

    # Fetch notes catalogue
    cat_resp = client.get("/api/notes", headers=_with_cookies(cookies))
    assert cat_resp.status_code == 200
    notes = cat_resp.json()

    assert len(notes) > 0
    for note in notes:
        assert note["term_number"] <= 4, f"Year 1 student received note {note['note_id']} from Term {note['term_number']}"
        # Projection verification: lightweight index items MUST NOT include heavy sections or quiz
        assert "sections" not in note
        assert "quiz" not in note


# ---------------------------------------------------------------------------
# Test 4: Term-Level Access Gating on Individual Note (GET /api/notes/{id})
# ---------------------------------------------------------------------------

def test_term_access_individual_note_403_forbidden(client):
    """
    When a Year 1 student attempts to fetch a Term 5 note (e.g. cml-t5-l02),
    FastAPI immediately rejects the request with 403 FORBIDDEN.
    """
    # Seed a Term 5 test note into store
    in_memory_store.save_note({
        "note_id": "test-t5-advanced-deep-learning",
        "term": "Term 5",
        "term_number": 5,
        "subject_code": "DL",
        "topic_title": "Advanced Deep Learning",
        "summary": "Term 5 neural network theory",
        "sections": [{"section_id": "s1", "heading": "Intro", "body": "Math here", "citations": []}],
        "quiz": [],
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z"
    })

    # 1. Login as Year 1 student (max_allowed_term = 4)
    y1_login = client.post("/api/auth/google", json={"id_token": "mock:student.26bcs999@sst.scaler.com"})
    assert y1_login.status_code == 200
    y1_cookies = y1_login.cookies

    # Attempt to access Term 5 note -> 403 FORBIDDEN
    y1_fetch = client.get("/api/notes/test-t5-advanced-deep-learning", headers=_with_cookies(y1_cookies))
    assert y1_fetch.status_code == 403
    assert y1_fetch.json()["error"] == "FORBIDDEN"
    assert "beyond your current academic year" in y1_fetch.json()["message"]

    # 2. Login as Year 2 student (batch '25 -> max_allowed_term = 8)
    y2_login = client.post("/api/auth/google", json={"id_token": "mock:student.25bcs888@sst.scaler.com"})
    assert y2_login.status_code == 200
    y2_cookies = y2_login.cookies

    # Accessing Term 5 note succeeds -> 200 OK
    y2_fetch = client.get("/api/notes/test-t5-advanced-deep-learning", headers=_with_cookies(y2_cookies))
    assert y2_fetch.status_code == 200
    note_data = y2_fetch.json()
    assert note_data["note_id"] == "test-t5-advanced-deep-learning"
    assert len(note_data["sections"]) == 1


# ---------------------------------------------------------------------------
# Test 5: Moderator Bypass of Term Access Limits
# ---------------------------------------------------------------------------

def test_moderator_bypasses_term_access_limits(client):
    """Moderators and Administrators can access notes from all terms (1 to 16)."""
    in_memory_store.save_note({
        "note_id": "test-t12-quantum-computing",
        "term": "Term 12",
        "term_number": 12,
        "subject_code": "QC",
        "topic_title": "Quantum Computing",
        "summary": "Term 12 specialized elective",
        "sections": [{"section_id": "s1", "heading": "Qubits", "body": "Quantum state", "citations": []}],
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z"
    })

    # Login as admin
    admin_login = client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    assert admin_login.status_code == 200
    admin_cookies = admin_login.cookies

    # Admin accesses Term 12 note -> 200 OK
    resp = client.get("/api/notes/test-t12-quantum-computing", headers=_with_cookies(admin_cookies))
    assert resp.status_code == 200
    assert resp.json()["note_id"] == "test-t12-quantum-computing"


# ---------------------------------------------------------------------------
# Test 6: Moderator CRUD Lifecycle (Create, Update, Delete) & CSRF Enforcement
# ---------------------------------------------------------------------------

def test_moderator_note_crud_lifecycle_and_csrf_protection(client):
    """
    Verifies full lifecycle of Note Studio operations:
    1. Regular student rejected on POST /api/notes (403)
    2. Moderator without CSRF rejected (403)
    3. Moderator creates note -> 201 Created
    4. Moderator updates note -> 200 OK
    5. Moderator deletes note -> 204 No Content
    """
    # 1. Student attempt to create note fails
    student_login = client.post("/api/auth/google", json={"id_token": "mock:student.25bcs111@sst.scaler.com"})
    student_csrf = student_login.json()["csrf_token"]
    student_cookies = student_login.cookies

    payload = {
        "schema_version": 1,
        "note_id": "studio-test-lecture-01",
        "term": "Term 3",
        "term_number": 3,
        "subject_code": "OS",
        "topic_title": "Operating Systems Virtual Memory",
        "summary": "Memory management algorithms",
        "sections": [
            {
                "section_id": "sec-01",
                "heading": "Paging Mechanisms",
                "body": "Paging maps virtual addresses to physical page frames.",
                "citations": ["Silberschatz et al. (2018)"]
            }
        ],
        "quiz": {
            "title": "OS Memory Quiz",
            "description": "Comprehension check",
            "estimated_minutes": 10,
            "questions": []
        },
        "approval_status": "approved"
    }

    fail_student = client.post(
        "/api/notes",
        json=payload,
        headers=_with_cookies(student_cookies, {"x-csrf-token": student_csrf, "origin": "http://localhost:5173"}),
    )
    assert fail_student.status_code == 403

    # 2. Login as Administrator
    admin_login = client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    admin_csrf = admin_login.json()["csrf_token"]
    admin_cookies = admin_login.cookies

    # Missing CSRF token rejected
    fail_no_csrf = client.post(
        "/api/notes",
        json=payload,
        headers=_with_cookies(admin_cookies, {"origin": "http://localhost:5173"}),
    )
    assert fail_no_csrf.status_code == 403

    # 3. Create Note with valid CSRF -> 201 Created
    create_resp = client.post(
        "/api/notes",
        json=payload,
        headers=_with_cookies(admin_cookies, {"x-csrf-token": admin_csrf, "origin": "http://localhost:5173"}),
    )
    assert create_resp.status_code == 201
    created_note = create_resp.json()
    assert created_note["note_id"] == "studio-test-lecture-01"
    assert created_note["topic_title"] == "Operating Systems Virtual Memory"

    # 4. Update Note (PUT /api/notes/{id})
    payload["topic_title"] = "Operating Systems Virtual Memory & TLB Caches"
    update_resp = client.put(
        "/api/notes/studio-test-lecture-01",
        json=payload,
        headers=_with_cookies(admin_cookies, {"x-csrf-token": admin_csrf, "origin": "http://localhost:5173"}),
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["topic_title"] == "Operating Systems Virtual Memory & TLB Caches"

    # 5. Delete Note (DELETE /api/notes/{id})
    del_resp = client.delete(
        "/api/notes/studio-test-lecture-01",
        headers=_with_cookies(admin_cookies, {"x-csrf-token": admin_csrf, "origin": "http://localhost:5173"}),
    )
    assert del_resp.status_code == 204

    # Verify note is deleted
    get_del = client.get("/api/notes/studio-test-lecture-01", headers=_with_cookies(admin_cookies))
    assert get_del.status_code == 404


def test_note_access_enforced_across_quizzes_bookmarks_and_legacy_routes(client):
    """
    Quizzes, bookmarks, and legacy /data/notes* endpoints must enforce the same
    note existence, term progression, and publication restrictions as /api/notes.
    """
    in_memory_store.save_note({
        "note_id": "test-t5-quiz-gate",
        "term": "Term 5",
        "term_number": 5,
        "subject_code": "DL",
        "topic_title": "Term 5 Note",
        "summary": "Term 5 gated test note",
        "sections": [],
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })
    in_memory_store.save_note({
        "note_id": "test-t1-draft-gate",
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Unpublished Draft Note",
        "summary": "Draft gated test note",
        "sections": [],
        "approval_status": "draft",
        "last_updated": "2026-10-27T00:00:00Z",
    })

    try:
        y1_login = client.post("/api/auth/google", json={"id_token": "mock:student.26bcs777@sst.scaler.com"})
        assert y1_login.status_code == 200
        y1_cookies = y1_login.cookies
        y1_csrf = y1_login.json()["csrf_token"]

        quiz_payload = {
            "selected_answers": {},
            "checked_questions": {},
            "is_completed": False,
        }

        # Year 1 blocked on Term 5 note & unpublished draft note across all note-scoped routes
        for restricted_id in ("test-t5-quiz-gate", "test-t1-draft-gate"):
            assert client.get(f"/api/notes/{restricted_id}/quiz/attempt", headers=_with_cookies(y1_cookies)).status_code == 403
            assert client.put(
                f"/api/notes/{restricted_id}/quiz/attempt",
                json=quiz_payload,
                headers=_with_cookies(y1_cookies, {"x-csrf-token": y1_csrf}),
            ).status_code == 403
            assert client.delete(
                f"/api/notes/{restricted_id}/quiz/attempt",
                headers=_with_cookies(y1_cookies, {"x-csrf-token": y1_csrf}),
            ).status_code == 403
            assert client.put(
                f"/api/bookmarks/{restricted_id}",
                headers=_with_cookies(y1_cookies, {"x-csrf-token": y1_csrf}),
            ).status_code == 403
            assert client.get(f"/data/notes/{restricted_id}.json", headers=_with_cookies(y1_cookies)).status_code == 403

        legacy_ids = {n["note_id"] for n in client.get("/data/notes-index.json", headers=_with_cookies(y1_cookies)).json()}
        assert "test-t5-quiz-gate" not in legacy_ids
        assert "test-t1-draft-gate" not in legacy_ids

        # Missing note returns 404
        assert client.get("/api/notes/nonexistent-quiz-note/quiz/attempt", headers=_with_cookies(y1_cookies)).status_code == 404
        assert client.get("/data/notes/nonexistent-quiz-note.json", headers=_with_cookies(y1_cookies)).status_code == 404
    finally:
        in_memory_store.delete_note("test-t5-quiz-gate")
        in_memory_store.delete_note("test-t1-draft-gate")


def test_server_side_quiz_grading_and_validation(client):
    """
    Quiz persistence must ignore client-supplied score/percentage/completion claims,
    validate question and option IDs against the note, and compute scores server-side.
    """
    note_id = "test-t1-graded-quiz"
    in_memory_store.save_note({
        "note_id": note_id,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Server Graded Quiz",
        "summary": "Validates server grading",
        "sections": [],
        "quiz": {
            "title": "Graded Quiz",
            "description": "Check grading",
            "estimated_minutes": 5,
            "questions": [
                {
                    "id": "q1",
                    "type": "single_choice",
                    "question": "2 + 2 = ?",
                    "options": [{"id": "a", "text": "3"}, {"id": "b", "text": "4"}],
                    "correctOptionIds": ["b"],
                },
                {
                    "id": "q2",
                    "type": "multiple_choice",
                    "question": "Prime numbers?",
                    "options": [
                        {"id": "p1", "text": "2"},
                        {"id": "p2", "text": "3"},
                        {"id": "p3", "text": "4"},
                    ],
                    "correctOptionIds": ["p1", "p2"],
                },
            ],
        },
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })

    login_resp = client.post("/api/auth/google", json={"id_token": "mock:quizstudent.26bcs555@sst.scaler.com"})
    assert login_resp.status_code == 200
    cookies = login_resp.cookies
    csrf = login_resp.json()["csrf_token"]
    user_id = login_resp.json()["user"]["user_id"]

    try:
        # 1. Forged score/percentage/completion with 1 checked wrong answer -> server computes 0/2, incomplete
        tamper_resp = client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={
                "selected_answers": {"q1": ["a"]},
                "checked_questions": {"q1": True},
                "is_completed": True,
                "score": 2,
                "total_questions": 2,
                "percentage": 100,
            },
            headers=_with_cookies(cookies, {"x-csrf-token": csrf}),
        )
        assert tamper_resp.status_code == 200, tamper_resp.text
        tampered = tamper_resp.json()
        assert tampered["score"] == 0
        assert tampered["total_questions"] == 2
        assert tampered["percentage"] == 0
        assert tampered["is_completed"] is False

        # 2. Unknown question ID or invalid option ID or multi-select on single_choice -> 422
        assert client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={"selected_answers": {"q999": ["a"]}, "checked_questions": {}},
            headers=_with_cookies(cookies, {"x-csrf-token": csrf}),
        ).status_code == 422
        assert client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={"selected_answers": {"q1": ["invalid-opt"]}, "checked_questions": {}},
            headers=_with_cookies(cookies, {"x-csrf-token": csrf}),
        ).status_code == 422
        assert client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={"selected_answers": {"q1": ["a", "b"]}, "checked_questions": {}},
            headers=_with_cookies(cookies, {"x-csrf-token": csrf}),
        ).status_code == 422

        # 2b. Checking only 1 right question out of 2 must record questions_attempted=1 (100% accuracy),
        #     not overcount questions_available=2 as total_questions_answered=2.
        partial_resp = client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={
                "selected_answers": {"q1": ["b"]},
                "checked_questions": {"q1": True},
                "is_completed": False,
            },
            headers=_with_cookies(cookies, {"x-csrf-token": csrf}),
        )
        assert partial_resp.status_code == 200
        p_data = partial_resp.json()
        assert p_data["score"] == 1
        assert p_data["questions_attempted"] == 1
        assert p_data["questions_available"] == 2
        partial_stats = client.get("/api/users/me/quiz-stats", headers=_with_cookies(cookies)).json()
        assert partial_stats["questions_available"] == 2
        assert partial_stats["questions_attempted"] == 1
        assert partial_stats["total_questions_answered"] == 1
        assert partial_stats["questions_correct"] == 1
        assert partial_stats["accuracy"] == 100

        # 3. Completing both questions with 1 right and 1 wrong -> 1/2 = 50%, completed=True
        valid_resp = client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={
                "selected_answers": {"q1": ["b"], "q2": ["p1"]},
                "checked_questions": {"q1": True, "q2": True},
                "is_completed": True,
            },
            headers=_with_cookies(cookies, {"x-csrf-token": csrf}),
        )
        assert valid_resp.status_code == 200
        graded = valid_resp.json()
        assert graded["score"] == 1
        assert graded["total_questions"] == 2
        assert graded["questions_attempted"] == 2
        assert graded["questions_available"] == 2
        assert graded["percentage"] == 50
        assert graded["is_completed"] is True

        stats = client.get("/api/users/me/quiz-stats", headers=_with_cookies(cookies)).json()
        assert stats["total_correct"] == 1
        assert stats["questions_correct"] == 1
        assert stats["total_questions_answered"] == 2
        assert stats["questions_attempted"] == 2
        assert stats["questions_available"] == 2
        assert stats["accuracy"] == 50
    finally:
        in_memory_store.delete_note(note_id)
        in_memory_store.quiz_attempts.pop(f"{user_id}:{note_id}", None)


def test_student_note_responses_strip_quiz_answer_keys_and_reveal_feedback_per_checked_question(client):
    """
    Both /api/notes/{note_id} and /data/notes/{note_id}.json must strip answer keys and
    explanations for students, while moderators retain full quiz data for Note Studio.
    Quiz attempt endpoints reveal feedback strictly for already-checked questions.
    """
    note_id = "test-t1-answer-strip"
    in_memory_store.save_note({
        "note_id": note_id,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Answer Stripping Verification",
        "summary": "Ensures students cannot read quiz keys from note endpoints.",
        "sections": [],
        "quiz": {
            "title": "Hidden Key Quiz",
            "description": "Server-authoritative feedback test",
            "estimated_minutes": 5,
            "questions": [
                {
                    "id": "q1",
                    "type": "single_choice",
                    "question": "Capital of France?",
                    "options": [
                        {"id": "a", "text": "Paris", "is_correct": True},
                        {"id": "b", "text": "Lyon", "is_correct": False},
                    ],
                    "correctOptionIds": ["a"],
                    "explanation": "SECRET_EXPLANATION_Q1",
                },
                {
                    "id": "q2",
                    "type": "single_choice",
                    "question": "3 * 3 = ?",
                    "options": [
                        {"id": "x", "text": "6", "is_correct": False},
                        {"id": "y", "text": "9", "is_correct": True},
                    ],
                    "correctOptionIds": ["y"],
                    "explanation": "SECRET_EXPLANATION_Q2",
                },
            ],
        },
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })

    student_login = client.post("/api/auth/google", json={"id_token": "mock:stripstudent.26bcs444@sst.scaler.com"})
    assert student_login.status_code == 200
    student_cookies = student_login.cookies
    student_csrf = student_login.json()["csrf_token"]
    student_user_id = student_login.json()["user"]["user_id"]

    admin_login = client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    assert admin_login.status_code == 200
    admin_cookies = admin_login.cookies

    try:
        # 1. Both student note endpoints must omit answer keys and explanations completely
        for endpoint in (f"/api/notes/{note_id}", f"/data/notes/{note_id}.json"):
            resp = client.get(endpoint, headers=_with_cookies(student_cookies))
            assert resp.status_code == 200
            raw_text = resp.text
            assert "correctOptionIds" not in raw_text
            assert "is_correct" not in raw_text
            assert "explanation" not in raw_text
            assert "SECRET_EXPLANATION_Q1" not in raw_text
            assert "SECRET_EXPLANATION_Q2" not in raw_text
            q_list = resp.json()["quiz"]["questions"]
            assert len(q_list) == 2
            assert [opt["id"] for opt in q_list[0]["options"]] == ["a", "b"]

        # 2. Moderators retain full answer keys on /api/notes/{note_id} (for Note Studio),
        #    while /data/notes/{note_id}.json enforces the student-safe projection.
        studio_resp = client.get(f"/api/notes/{note_id}", headers=_with_cookies(admin_cookies))
        assert studio_resp.status_code == 200
        studio_q1 = studio_resp.json()["quiz"]["questions"][0]
        assert studio_q1["correctOptionIds"] == ["a"]
        assert studio_q1["explanation"] == "SECRET_EXPLANATION_Q1"
        assert studio_q1["options"][0]["is_correct"] is True

        legacy_admin_resp = client.get(f"/data/notes/{note_id}.json", headers=_with_cookies(admin_cookies))
        assert legacy_admin_resp.status_code == 200
        assert "correctOptionIds" not in legacy_admin_resp.text
        assert "is_correct" not in legacy_admin_resp.text
        assert "explanation" not in legacy_admin_resp.text

        # 3. Cannot probe answer keys by marking a question checked without selecting an answer
        probe_resp = client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={"selected_answers": {}, "checked_questions": {"q1": True}, "is_completed": False},
            headers=_with_cookies(student_cookies, {"x-csrf-token": student_csrf}),
        )
        assert probe_resp.status_code == 422

        # 4. Checking q1 reveals ONLY q1 feedback; unchecked q2 remains absent on PUT and GET
        check_q1 = client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={"selected_answers": {"q1": ["b"]}, "checked_questions": {"q1": True}, "is_completed": False},
            headers=_with_cookies(student_cookies, {"x-csrf-token": student_csrf}),
        )
        assert check_q1.status_code == 200
        fb1 = check_q1.json()["question_feedback"]
        assert set(fb1.keys()) == {"q1"}
        assert fb1["q1"]["is_correct"] is False
        assert fb1["q1"]["correct_option_ids"] == ["a"]
        assert fb1["q1"]["explanation"] == "SECRET_EXPLANATION_Q1"
        assert "SECRET_EXPLANATION_Q2" not in check_q1.text

        reload_resp = client.get(f"/api/notes/{note_id}/quiz/attempt", headers=_with_cookies(student_cookies))
        assert reload_resp.status_code == 200
        assert set(reload_resp.json()["question_feedback"].keys()) == {"q1"}
        assert "SECRET_EXPLANATION_Q2" not in reload_resp.text

        # 5. Checking q2 reveals q2 feedback too
        check_q2 = client.put(
            f"/api/notes/{note_id}/quiz/attempt",
            json={
                "selected_answers": {"q1": ["b"], "q2": ["y"]},
                "checked_questions": {"q1": True, "q2": True},
                "is_completed": True,
            },
            headers=_with_cookies(student_cookies, {"x-csrf-token": student_csrf}),
        )
        assert check_q2.status_code == 200
        fb2 = check_q2.json()["question_feedback"]
        assert set(fb2.keys()) == {"q1", "q2"}
        assert fb2["q2"]["is_correct"] is True
        assert fb2["q2"]["correct_option_ids"] == ["y"]
        assert fb2["q2"]["explanation"] == "SECRET_EXPLANATION_Q2"
    finally:
        in_memory_store.delete_note(note_id)
        in_memory_store.quiz_attempts.pop(f"{student_user_id}:{note_id}", None)


def test_note_term_number_validation_and_consistency(client):
    """
    Note creation/upserts must require term_number >= 1 and reject metadata where
    term_number contradicts the numeric term inside the 'term' label.
    """
    admin_login = client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
    assert admin_login.status_code == 200
    admin_cookies = admin_login.cookies
    admin_csrf = admin_login.json()["csrf_token"]

    base_payload = {
        "schema_version": 1,
        "note_id": "test-term-validation-note",
        "subject_code": "CS",
        "topic_title": "Term Validation Check",
        "summary": "Ensures term label and term_number agree",
        "sections": [],
        "approval_status": "approved",
    }

    try:
        # Mismatch: label says Term 12, term_number says 1 -> 422
        mismatch = client.post(
            "/api/notes",
            json={**base_payload, "term": "Term 12", "term_number": 1},
            headers=_with_cookies(admin_cookies, {"x-csrf-token": admin_csrf}),
        )
        assert mismatch.status_code == 422

        # Zero / negative term_number -> 422
        zero_term = client.post(
            "/api/notes",
            json={**base_payload, "term": "Term 1", "term_number": 0},
            headers=_with_cookies(admin_cookies, {"x-csrf-token": admin_csrf}),
        )
        assert zero_term.status_code == 422

        neg_term = client.post(
            "/api/notes",
            json={**base_payload, "term": "Term 1", "term_number": -2},
            headers=_with_cookies(admin_cookies, {"x-csrf-token": admin_csrf}),
        )
        assert neg_term.status_code == 422

        # Omitted term_number is derived cleanly from 'Term 5'
        ok_resp = client.post(
            "/api/notes",
            json={**base_payload, "term": "Term 5"},
            headers=_with_cookies(admin_cookies, {"x-csrf-token": admin_csrf}),
        )
        assert ok_resp.status_code == 201
        assert ok_resp.json()["term_number"] == 5
    finally:
        in_memory_store.delete_note("test-term-validation-note")


def test_mongo_notes_repo_isolated_from_in_memory_store(monkeypatch):
    """
    Phase 1 regression: _MongoNotesRepo must never fall back to or mutate in_memory_store.
    - Draft note in MongoDB cannot be leaked by an approved stale copy in in_memory_store.
    - Deleted note in MongoDB is never resurrected by a stale copy in in_memory_store.
    - MongoDB writes (create, upsert, delete) do not mutate in_memory_store.
    - Importing database module does not unconditionally seed in_memory_store.
    """
    import copy
    import uuid
    from api.core.collections import Collections
    from api.core.in_memory_store import InMemoryStore
    from api.core.seeder import ensure_in_memory_seeded
    from api.index import app
    from api.repositories.mongo.content import _MongoNotesRepo

    # 1. Verify fresh InMemoryStore is empty until seeded, and local seeding serves all fixtures
    fresh_store = InMemoryStore()
    assert len(fresh_store.notes) == 0
    seeded_count = ensure_in_memory_seeded(fresh_store)
    assert seeded_count >= 31
    assert len(fresh_store.list_notes(include_drafts=True)) == seeded_count

    # 2. Isolated in-memory PyMongo collection double for _MongoNotesRepo unit isolation check
    mongo_docs = {}

    class _FakeCursor:
        def __init__(self, items, projection):
            self._items = items
            self._projection = projection

        def sort(self, keys):
            for field, direction in reversed(keys):
                self._items.sort(key=lambda d: d.get(field, ""), reverse=(direction < 0))
            return self

        def __iter__(self):
            for item in self._items:
                out = copy.deepcopy(item)
                if self._projection:
                    for k, v in self._projection.items():
                        if v == 0:
                            out.pop(k, None)
                yield out

    class _FakeNotesCol:
        def _match(self, doc, query):
            for k, v in query.items():
                if isinstance(v, dict) and "$lte" in v:
                    if doc.get(k, 0) > v["$lte"]:
                        return False
                elif doc.get(k) != v:
                    return False
            return True

        def find(self, query, projection=None):
            matched = [d for d in mongo_docs.values() if self._match(d, query)]
            return _FakeCursor(matched, projection)

        def find_one(self, query, projection=None):
            for d in mongo_docs.values():
                if self._match(d, query):
                    out = copy.deepcopy(d)
                    if projection:
                        for k, v in projection.items():
                            if v == 0:
                                out.pop(k, None)
                    return out
            return None

        def count_documents(self, query, limit=0):
            count = sum(1 for d in mongo_docs.values() if self._match(d, query))
            return min(count, limit) if limit else count

        def insert_one(self, payload):
            nid = payload["note_id"]
            if nid in mongo_docs:
                from pymongo.errors import DuplicateKeyError
                raise DuplicateKeyError("dup")
            mongo_docs[nid] = copy.deepcopy(payload)

        def update_one(self, query, update, upsert=False):
            nid = query["note_id"]
            if "$set" in update:
                mongo_docs[nid] = copy.deepcopy(update["$set"])

        def find_one_and_update(self, query, update, upsert=False, return_document=None, projection=None):
            nid = query["note_id"]
            existing = mongo_docs.get(nid)
            if existing is None:
                if not upsert:
                    return None
                doc = {}
                if "$setOnInsert" in update:
                    doc.update(copy.deepcopy(update["$setOnInsert"]))
                if "$set" in update:
                    doc.update(copy.deepcopy(update["$set"]))
                mongo_docs[nid] = doc
            else:
                if "$set" in update:
                    existing.update(copy.deepcopy(update["$set"]))
            out = copy.deepcopy(mongo_docs[nid])
            if projection:
                for k, v in projection.items():
                    if v == 0:
                        out.pop(k, None)
            return out

        def delete_one(self, query):
            nid = query["note_id"]
            deleted = 1 if mongo_docs.pop(nid, None) is not None else 0

            class _Res:
                deleted_count = deleted

            return _Res()

    fake_db = {Collections.NOTES: _FakeNotesCol()}
    mongo_repo = _MongoNotesRepo(fake_db)

    draft_id = f"test-phase1-draft-{uuid.uuid4().hex[:6]}"
    ghost_id = f"test-phase1-ghost-{uuid.uuid4().hex[:6]}"
    write_id = f"test-phase1-write-{uuid.uuid4().hex[:6]}"

    approved_fixture = {
        "schema_version": 1,
        "note_id": draft_id,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Should Stay Draft",
        "summary": "Draft isolation check",
        "sections": [],
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    }
    ghost_fixture = {
        **approved_fixture,
        "note_id": ghost_id,
        "topic_title": "Deleted Ghost Note",
    }

    try:
        # Stale approved copy in global in_memory_store
        in_memory_store.save_note(dict(approved_fixture))
        in_memory_store.save_note(dict(ghost_fixture))

        # MongoDB holds draft_id as draft, and ghost_id is absent (deleted)
        mongo_repo.create({**approved_fixture, "approval_status": "draft"})

        student_ids = {n["note_id"] for n in mongo_repo.list_notes(max_allowed_term=4, include_drafts=False)}
        assert draft_id not in student_ids
        assert ghost_id not in student_ids
        assert mongo_repo.get_by_id(ghost_id) is None
        assert mongo_repo.exists(ghost_id) is False

        # MongoDB writes must never populate or remove notes in in_memory_store
        mongo_repo.create({**approved_fixture, "note_id": write_id})
        assert in_memory_store.get_note(write_id) is None

        mongo_repo.upsert(write_id, {**approved_fixture, "note_id": write_id, "topic_title": "Updated"})
        assert in_memory_store.get_note(write_id) is None

        assert mongo_repo.delete(write_id) is True
        assert in_memory_store.get_note(draft_id) is not None
        assert mongo_repo.delete(ghost_id) is False
        assert in_memory_store.get_note(ghost_id) is not None

        # Verify through FastAPI student catalogue when Mongo notes repo is active
        from api.repositories import RepositoryBundle, get_repositories
        from api.repositories.memory import build_in_memory_repositories

        mem_bundle = build_in_memory_repositories(in_memory_store)
        hybrid_bundle = RepositoryBundle(
            users=mem_bundle.users,
            bookmarks=mem_bundle.bookmarks,
            notes=mongo_repo,
            comments=mem_bundle.comments,
            notifications=mem_bundle.notifications,
            quizzes=mem_bundle.quizzes,
            annotations=mem_bundle.annotations,
        )
        monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
        monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
        app.dependency_overrides[get_repositories] = lambda: hybrid_bundle
        try:
            api_client = TestClient(app)
            login_resp = api_client.post("/api/auth/google", json={"id_token": "mock:student.26bcs101@sst.scaler.com"})
            assert login_resp.status_code == 200
            cookies = login_resp.cookies

            cat_ids = {n["note_id"] for n in api_client.get("/api/notes", headers=_with_cookies(cookies)).json()}
            assert draft_id not in cat_ids
            assert ghost_id not in cat_ids
            assert api_client.get(f"/api/notes/{draft_id}", headers=_with_cookies(cookies)).status_code == 403
            assert api_client.get(f"/api/notes/{ghost_id}", headers=_with_cookies(cookies)).status_code == 404
        finally:
            app.dependency_overrides.pop(get_repositories, None)
    finally:
        in_memory_store.delete_note(draft_id)
        in_memory_store.delete_note(ghost_id)
        in_memory_store.delete_note(write_id)


def test_importing_database_in_production_does_not_seed_in_memory_store():
    """Importing api.core.database in production must not populate in_memory_store."""
    import os
    import subprocess
    import sys

    env = dict(os.environ)
    env["ENVIRONMENT"] = "production"
    env["MONGODB_URI"] = " "
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from api.core.database import in_memory_store; assert len(in_memory_store.notes) == 0, len(in_memory_store.notes)",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_quiz_attempt_save_and_reset_rate_limits(client, monkeypatch):
    """PUT and DELETE quiz attempt endpoints enforce per-user rate limits and return 429 / 503."""
    from api.core.rate_limiter import _local_rate_limit_store

    _local_rate_limit_store.clear()
    quiz_note_id = "test-quiz-rl-note"
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": quiz_note_id,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Quiz Rate Limit Note",
        "summary": "Quiz fixture",
        "sections": [],
        "quiz": {
            "questions": [
                {
                    "id": "q1",
                    "question": "2+2?",
                    "type": "single_choice",
                    "options": [{"id": "a", "text": "4"}, {"id": "b", "text": "5"}],
                    "correctOptionIds": ["a"],
                }
            ]
        },
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })
    try:
        login_resp = client.post("/api/auth/google", json={"id_token": "mock:quizrl.25bcs201@sst.scaler.com"})
        assert login_resp.status_code == 200
        csrf = login_resp.json()["csrf_token"]
        cookies = login_resp.cookies

        monkeypatch.setattr(settings, "RATE_LIMIT_QUIZ_SAVE_MAX", 2)
        monkeypatch.setattr(settings, "RATE_LIMIT_QUIZ_RESET_MAX", 1)

        payload = {"selected_answers": {"q1": ["a"]}, "checked_questions": {"q1": True}, "is_completed": True}
        assert client.put(f"/api/notes/{quiz_note_id}/quiz/attempt", json=payload, headers=_with_cookies(cookies, {"x-csrf-token": csrf})).status_code == 200
        assert client.put(f"/api/notes/{quiz_note_id}/quiz/attempt", json=payload, headers=_with_cookies(cookies, {"x-csrf-token": csrf})).status_code == 200
        save_blocked = client.put(f"/api/notes/{quiz_note_id}/quiz/attempt", json=payload, headers=_with_cookies(cookies, {"x-csrf-token": csrf}))
        assert save_blocked.status_code == 429

        assert client.delete(f"/api/notes/{quiz_note_id}/quiz/attempt", headers=_with_cookies(cookies, {"x-csrf-token": csrf})).status_code == 204
        reset_blocked = client.delete(f"/api/notes/{quiz_note_id}/quiz/attempt", headers=_with_cookies(cookies, {"x-csrf-token": csrf}))
        assert reset_blocked.status_code == 429

        # Production without Upstash fails closed with 503
        monkeypatch.setattr(settings, "ENVIRONMENT", "production")
        monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_URL", "")
        monkeypatch.setattr(settings, "UPSTASH_REDIS_REST_TOKEN", "")
        prod_resp = client.put(f"/api/notes/{quiz_note_id}/quiz/attempt", json=payload, headers=_with_cookies(cookies, {"x-csrf-token": csrf}))
        assert prod_resp.status_code == 503
    finally:
        in_memory_store.delete_note(quiz_note_id)


def test_metadata_only_note_access_projection_and_authz(client):
    """Comments access gates use metadata-only lookup while enforcing 404/403."""
    from fastapi.testclient import TestClient
    from api.core.database import ensure_in_memory_seeded
    from api.index import app
    from api.repositories import get_repositories

    ensure_in_memory_seeded(in_memory_store)
    draft_id = "test-meta-draft-t1"
    locked_id = "test-meta-locked-t12"
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": draft_id,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Meta Draft Note",
        "summary": "Draft summary",
        "sections": [{"section_id": "s1", "heading": "H", "body": "Heavy body", "citations": []}],
        "approval_status": "draft",
        "last_updated": "2026-10-27T00:00:00Z",
    })
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": locked_id,
        "term": "Term 12",
        "term_number": 12,
        "subject_code": "CS",
        "topic_title": "Meta Locked Note",
        "summary": "Locked summary",
        "sections": [{"section_id": "s1", "heading": "H", "body": "Heavy body", "citations": []}],
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })

    calls = {"full": [], "meta": []}
    real_repos = get_repositories()

    class SpyNotesRepo:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def get_by_id(self, note_id: str):
            calls["full"].append(note_id)
            return self._inner.get_by_id(note_id)

        def get_access_meta(self, note_id: str):
            calls["meta"].append(note_id)
            meta = self._inner.get_access_meta(note_id)
            if meta is not None:
                assert "sections" not in meta
                assert "quiz" not in meta
            return meta

    from dataclasses import replace
    spy_bundle = replace(real_repos, notes=SpyNotesRepo(real_repos.notes))
    app.dependency_overrides[get_repositories] = lambda: spy_bundle

    try:
        login = client.post("/api/auth/google", json={"id_token": "mock:metauser.25bcs555@sst.scaler.com"})
        assert login.status_code == 200
        cookies = login.cookies

        assert client.get("/api/notes/cn-t5-l02/comments?sort=top", headers=_with_cookies(cookies)).status_code == 200
        assert calls["full"] == []
        assert calls["meta"] == ["cn-t5-l02"]

        assert client.get(f"/api/notes/{draft_id}/comments?sort=top", headers=_with_cookies(cookies)).status_code == 403
        assert client.get(f"/api/notes/{locked_id}/comments?sort=top", headers=_with_cookies(cookies)).status_code == 403
        assert client.get("/api/notes/nonexistent-meta-xyz/comments?sort=top", headers=_with_cookies(cookies)).status_code == 404
        assert calls["full"] == []

        # Verify Mongo repository uses projection omitting sections/quiz
        from api.repositories.mongo.content import _MongoNotesRepo
        captured = {}

        class FakeCol:
            def find_one(self, query, projection=None):
                captured["query"] = query
                captured["projection"] = projection
                return {"note_id": "cn-t5-l02", "term": "Term 5", "term_number": 5, "approval_status": "approved"}

        mongo_repo = _MongoNotesRepo({"notes": FakeCol()})
        res = mongo_repo.get_access_meta("cn-t5-l02")
        assert res["note_id"] == "cn-t5-l02"
        assert captured["projection"] == {"_id": 0, "note_id": 1, "term": 1, "term_number": 1, "approval_status": 1}
    finally:
        app.dependency_overrides.pop(get_repositories, None)
        in_memory_store.delete_note(draft_id)
        in_memory_store.delete_note(locked_id)


def test_parallel_user_and_note_reads_enforce_authz_boundaries(client):
    """
    User and note lookups execute concurrently while strictly enforcing 401 -> 404 -> 403
    ordering and never fetching comments when authentication or note access fails.
    """
    from dataclasses import replace
    import threading
    from fastapi.testclient import TestClient
    from api.core.database import ensure_in_memory_seeded
    from api.index import app
    from api.repositories import get_repositories

    ensure_in_memory_seeded(in_memory_store)
    draft_id = "test-par-draft-t1"
    locked_id = "test-par-locked-t12"
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": draft_id,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Parallel Draft Note",
        "summary": "Draft summary",
        "sections": [],
        "approval_status": "draft",
        "last_updated": "2026-10-27T00:00:00Z",
    })
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": locked_id,
        "term": "Term 12",
        "term_number": 12,
        "subject_code": "CS",
        "topic_title": "Parallel Locked Note",
        "summary": "Locked summary",
        "sections": [],
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })

    real_repos = get_repositories()
    barrier = threading.Barrier(2, timeout=2.0)
    use_barrier = {"enabled": True}
    comments_calls = []

    class ConcurrentUsersRepo:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def get_by_sub(self, google_sub: str):
            if use_barrier["enabled"]:
                barrier.wait()
            return self._inner.get_by_sub(google_sub)

    class ConcurrentNotesRepo:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def get_by_id(self, note_id: str):
            if use_barrier["enabled"]:
                barrier.wait()
            return self._inner.get_by_id(note_id)

        def get_access_meta(self, note_id: str):
            if use_barrier["enabled"]:
                barrier.wait()
            return self._inner.get_access_meta(note_id)

    class SpyCommentsRepo:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def list_for_note(self, note_id: str, sort: str = "top"):
            comments_calls.append((note_id, sort))
            return self._inner.list_for_note(note_id, sort=sort)

        def list_for_note_paginated(self, note_id: str, sort: str = "top", **kwargs):
            comments_calls.append((note_id, sort))
            return self._inner.list_for_note_paginated(note_id, sort=sort, **kwargs)

    spy_bundle = replace(
        real_repos,
        users=ConcurrentUsersRepo(real_repos.users),
        notes=ConcurrentNotesRepo(real_repos.notes),
        comments=SpyCommentsRepo(real_repos.comments),
    )

    try:
        login = client.post("/api/auth/google", json={"id_token": "mock:paruser.25bcs666@sst.scaler.com"})
        assert login.status_code == 200
        cookies = login.cookies
        uid = login.json()["user"]["user_id"]

        app.dependency_overrides[get_repositories] = lambda: spy_bundle

        # Barrier proves users.get_by_sub and notes.get_* run concurrently across threads
        assert client.get("/api/notes/cn-t5-l02", headers=_with_cookies(cookies)).status_code == 200
        barrier.reset()
        assert client.get("/api/notes/cn-t5-l02/comments?sort=top", headers=_with_cookies(cookies)).status_code == 200
        assert comments_calls == [("cn-t5-l02", "top")]

        # Authorization failures must NEVER call comments.list_for_note
        use_barrier["enabled"] = False
        comments_calls.clear()

        unauth_client = TestClient(app)
        assert unauth_client.get("/api/notes/cn-t5-l02/comments?sort=top").status_code == 401
        assert client.get(f"/api/notes/{draft_id}/comments?sort=top", headers=_with_cookies(cookies)).status_code == 403
        assert client.get(f"/api/notes/{locked_id}/comments?sort=top", headers=_with_cookies(cookies)).status_code == 403
        assert client.get("/api/notes/does-not-exist-par/comments?sort=top", headers=_with_cookies(cookies)).status_code == 404
        assert comments_calls == []

        # Deactivated user must receive 401 even when requesting missing or locked note
        in_memory_store.users[uid]["status"] = "inactive"
        assert client.get("/api/notes/does-not-exist-par", headers=_with_cookies(cookies)).status_code == 401
        assert client.get(f"/api/notes/{locked_id}/comments?sort=top", headers=_with_cookies(cookies)).status_code == 401
        assert comments_calls == []
    finally:
        app.dependency_overrides.pop(get_repositories, None)
        in_memory_store.delete_note(draft_id)
        in_memory_store.delete_note(locked_id)


def test_quiz_endpoints_use_quiz_doc_projection_and_enforce_access(client):
    """GET/PUT quiz attempt routes use get_quiz_doc (never full get_by_id) while enforcing 404/403."""
    from dataclasses import replace
    from api.core.database import ensure_in_memory_seeded
    from api.index import app
    from api.repositories import get_repositories
    from api.repositories.mongo.content import _MongoNotesRepo

    ensure_in_memory_seeded(in_memory_store)
    locked_id = "test-quiz-proj-locked-t12"
    in_memory_store.save_note({
        "schema_version": 1,
        "note_id": locked_id,
        "term": "Term 12",
        "term_number": 12,
        "subject_code": "CS",
        "topic_title": "Locked Quiz Projection Note",
        "summary": "Locked",
        "sections": [{"section_id": "s1", "heading": "H", "body": "Heavy body", "citations": []}],
        "quiz": {"questions": []},
        "approval_status": "approved",
        "last_updated": "2026-10-27T00:00:00Z",
    })

    calls = {"full": [], "quiz_doc": []}
    real_repos = get_repositories()

    class SpyNotesRepo:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def get_by_id(self, note_id: str):
            calls["full"].append(note_id)
            return self._inner.get_by_id(note_id)

        def get_quiz_doc(self, note_id: str):
            calls["quiz_doc"].append(note_id)
            doc = self._inner.get_quiz_doc(note_id)
            if doc is not None:
                assert "sections" not in doc
                assert "summary" not in doc
            return doc

    app.dependency_overrides[get_repositories] = lambda: replace(
        real_repos, notes=SpyNotesRepo(real_repos.notes)
    )
    try:
        login = client.post("/api/auth/google", json={"id_token": "mock:quizproj.25bcs777@sst.scaler.com"})
        assert login.status_code == 200
        cookies = login.cookies
        csrf = login.json()["csrf_token"]

        assert client.get("/api/notes/cn-t5-l02/quiz/attempt", headers=_with_cookies(cookies)).status_code == 200
        save_res = client.put(
            "/api/notes/cn-t5-l02/quiz/attempt",
            json={"selected_answers": {}, "checked_questions": {}, "is_completed": False},
            headers=_with_cookies(cookies, {"x-csrf-token": csrf}),
        )
        assert save_res.status_code == 200
        assert calls["full"] == []
        assert calls["quiz_doc"] == ["cn-t5-l02", "cn-t5-l02"]

        assert client.get(f"/api/notes/{locked_id}/quiz/attempt", headers=_with_cookies(cookies)).status_code == 403
        assert client.get("/api/notes/missing-quiz-proj-note/quiz/attempt", headers=_with_cookies(cookies)).status_code == 404

        captured = {}

        class FakeCol:
            def find_one(self, query, projection=None):
                captured["query"] = query
                captured["projection"] = projection
                return {"note_id": "cn-t5-l02", "term_number": 5, "approval_status": "approved", "quiz": {}}

        mongo_repo = _MongoNotesRepo({"notes": FakeCol()})
        mongo_repo.get_quiz_doc("cn-t5-l02")
        assert captured["projection"] == {
            "_id": 0,
            "note_id": 1,
            "term": 1,
            "term_number": 1,
            "approval_status": 1,
            "topic_title": 1,
            "quiz": 1,
        }
    finally:
        app.dependency_overrides.pop(get_repositories, None)
        in_memory_store.delete_note(locked_id)


