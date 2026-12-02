"""
Real MongoDB integration tests executed against a live MongoDB 7 instance.

These tests fail loudly if MONGODB_URI is unset or unreachable rather than
silently skipping, and always isolate/drop their ephemeral database on teardown.
"""
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

from api.core.collections import Collections
from api.core.database import _ensure_mongo_indexes
from api.repositories.mongo import build_mongo_repositories


@pytest.fixture(scope="module")
def mongo_db():
    uri = (os.getenv("MONGODB_URI") or "").strip()
    if not uri:
        pytest.fail("MONGODB_URI must be set for MongoDB integration tests (refusing to skip silently).")

    db_name = f"sst_ci_integration_{uuid.uuid4().hex[:10]}"
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
        db = client[db_name]
        _ensure_mongo_indexes(db)
        yield db
    finally:
        try:
            client.drop_database(db_name)
        finally:
            client.close()


def test_mongo_indexes_enforced(mongo_db):
    index_names = set(mongo_db[Collections.USERS].index_information().keys())
    assert any("google_sub_id" in name for name in index_names)
    assert any("username" in name for name in index_names)

    note_indexes = set(mongo_db[Collections.NOTES].index_information().keys())
    assert any("note_id" in name for name in note_indexes)

    # Unique index on users.google_sub_id prevents duplicate identities
    mongo_db[Collections.USERS].insert_one({"google_sub_id": "dup_sub_1", "username": "dup_u1"})
    with pytest.raises(DuplicateKeyError):
        mongo_db[Collections.USERS].insert_one({"google_sub_id": "dup_sub_1", "username": "dup_u2"})


def test_mongo_notes_workspace_and_profile_stats_persistence(mongo_db):
    repos = build_mongo_repositories(mongo_db)

    t1_pub = {
        "schema_version": 1,
        "note_id": "int-t1-pub",
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Integration T1 Note",
        "summary": "Public note",
        "sections": [],
        "approval_status": "approved",
        "last_updated": datetime.now(timezone.utc).isoformat(),
    }
    t5_pub = {
        "schema_version": 1,
        "note_id": "int-t5-pub",
        "term": "Term 5",
        "term_number": 5,
        "subject_code": "ML",
        "topic_title": "Integration T5 Note",
        "summary": "Higher-term note",
        "sections": [],
        "approval_status": "approved",
        "last_updated": datetime.now(timezone.utc).isoformat(),
    }
    t1_draft = {
        "schema_version": 1,
        "note_id": "int-t1-draft",
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Integration Draft Note",
        "summary": "Draft note",
        "sections": [],
        "approval_status": "draft",
        "last_updated": datetime.now(timezone.utc).isoformat(),
    }

    for doc in (t1_pub, t5_pub, t1_draft):
        repos.notes.create(doc)

    y1_notes = repos.notes.list_notes(max_allowed_term=4, include_drafts=False)
    y1_ids = {n["note_id"] for n in y1_notes}
    assert "int-t1-pub" in y1_ids
    assert "int-t5-pub" not in y1_ids
    assert "int-t1-draft" not in y1_ids

    all_pub_ids = {
        n["note_id"] for n in repos.notes.list_notes(max_allowed_term=None, include_drafts=False)
    }
    assert {"int-t1-pub", "int-t5-pub"}.issubset(all_pub_ids)
    assert "int-t1-draft" not in all_pub_ids

    user = repos.users.upsert_on_login(
        sub="int_sub_1",
        email="int.25bcs100@sst.scaler.com",
        display_name="Integration Student",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    uid = user["user_id"]

    # Bookmarks, scratchpads, and partial quiz attempt persistence
    assert repos.bookmarks.add(uid, "int-t1-pub") is True
    assert repos.bookmarks.add(uid, "int-t1-pub") is False
    assert [b["note_id"] for b in repos.bookmarks.list_for_user(uid)] == ["int-t1-pub"]

    saved_pad = repos.scratchpads.upsert(uid, "int-t1-pub", "Mongo scratchpad text")
    assert saved_pad["content"] == "Mongo scratchpad text"
    assert repos.scratchpads.list_note_ids_for_user(uid) == ["int-t1-pub"]

    repos.quizzes.save_attempt(uid, "int-t1-pub", {
        "user_id": uid,
        "note_id": "int-t1-pub",
        "selected_answers": {"q1": ["a"]},
        "checked_questions": {"q1": True},
        "is_completed": False,
        "score": 1,
        "total_questions": 4,
        "questions_available": 4,
        "questions_attempted": 1,
        "percentage": 25,
    })
    q_stats = repos.quizzes.get_user_stats(uid)
    assert q_stats["questions_available"] == 4
    assert q_stats["questions_attempted"] == 1
    assert q_stats["total_questions_answered"] == 1
    assert q_stats["questions_correct"] == 1
    assert q_stats["accuracy"] == 100

    # Comment stats exclude draft/quarantined/deleted notes globally, while scoping recent_comments
    c1 = repos.comments.create("int-t1-pub", uid, "T1 comment", None, "published", [])
    repos.comments.create("int-t5-pub", uid, "T5 comment", None, "published", [])
    repos.comments.create("int-t1-draft", uid, "Draft comment", None, "published", [])
    repos.comments.create("int-t1-pub", uid, "Quarantined comment", None, "quarantined", ["spam"])
    repos.comments.create("deleted-note", uid, "Orphan comment", None, "published", [])

    fetched = repos.comments.list_for_note("int-t1-pub")
    assert len(fetched) == 1
    assert fetched[0]["id"] == c1["id"]
    assert fetched[0]["username"] == user["username"]

    total_c, _total_up, y1_recent = repos.comments.get_user_comment_stats(
        uid,
        accessible_note_ids={"int-t1-pub"},
        published_note_ids={"int-t1-pub", "int-t5-pub"},
    )
    assert total_c == 2
    assert [rc["note_id"] for rc in y1_recent] == ["int-t1-pub"]


def test_mongo_concurrent_session_rotation_and_report_quarantine(mongo_db):
    repos = build_mongo_repositories(mongo_db)

    u1 = repos.users.upsert_on_login(
        sub="conc_sub_1",
        email="conc1.25bcs101@sst.scaler.com",
        display_name="Conc User 1",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    uid1 = u1["user_id"]

    # 1. Concurrent refresh session rotation against real MongoDB: exact single winner
    now_utc = datetime.now(timezone.utc)
    repos.users.create_session(uid1, "hash_old_1", now_utc + timedelta(days=7))
    sess_barrier = threading.Barrier(2)

    def _rotate(idx: int) -> bool:
        sess_barrier.wait()
        return repos.users.rotate_session("hash_old_1", f"hash_new_{idx}", now_utc + timedelta(days=7))

    with ThreadPoolExecutor(max_workers=2) as pool:
        rot_results = list(pool.map(_rotate, [1, 2]))
    assert rot_results.count(True) == 1
    assert rot_results.count(False) == 1

    # 2. Concurrent comment reports crossing auto-quarantine threshold against real MongoDB
    comment = repos.comments.create("int-t1-pub", uid1, "Spammy content", None, "published", [])
    cid = comment["id"]
    repos.comments.report(cid, "rep_1", "Spam", threshold=5, window_hours=2)
    repos.comments.report(cid, "rep_2", "Spam", threshold=5, window_hours=2)

    rep_barrier = threading.Barrier(3)

    def _report_worker(rep_uid: str):
        rep_barrier.wait()
        return repos.comments.report(cid, rep_uid, "Abuse", threshold=5, window_hours=2)

    with ThreadPoolExecutor(max_workers=3) as pool:
        rep_results = list(pool.map(_report_worker, ["rep_3", "rep_4", "rep_5"]))

    stored = repos.comments.get_by_id(cid)
    assert stored is not None
    assert stored["status"] == "quarantined"
    assert set(stored["reported_by"]) == {"rep_1", "rep_2", "rep_3", "rep_4", "rep_5"}
    assert sum(1 for _, newly in rep_results if newly) == 1

    # 3. Account deletion cascade removes private data and anonymizes threads anchoring replies
    u2 = repos.users.upsert_on_login(
        sub="conc_sub_2",
        email="conc2.25bcs102@sst.scaler.com",
        display_name="Conc User 2",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    parent = repos.comments.create("int-t1-pub", uid1, "Parent to anonymize", None, "published", [])
    leaf = repos.comments.create("int-t1-pub", uid1, "Leaf to delete", None, "published", [])
    reply = repos.comments.create("int-t1-pub", u2["user_id"], "Child reply", parent["id"], "published", [])

    repos.users.delete_cascade(uid1)
    assert repos.users.get_by_id(uid1) is None
    assert repos.comments.get_by_id(leaf["id"]) is None
    anonymized_parent = repos.comments.get_by_id(parent["id"])
    assert anonymized_parent is not None
    assert anonymized_parent["content"] == "[Deleted]"
    assert anonymized_parent["user_id"] == "[deleted]"
    assert repos.comments.get_by_id(reply["id"]) is not None
