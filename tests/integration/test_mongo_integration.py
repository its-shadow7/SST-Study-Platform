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

    # Bookmarks and partial quiz attempt persistence
    assert repos.bookmarks.add(uid, "int-t1-pub") is True
    assert repos.bookmarks.add(uid, "int-t1-pub") is False
    assert [b["note_id"] for b in repos.bookmarks.list_for_user(uid)] == ["int-t1-pub"]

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


def test_mongo_notes_no_in_memory_fallback_or_mutation(mongo_db):
    """
    Phase 1 real MongoDB test: Mongo notes repository never falls back to
    in_memory_store for deleted/draft notes and never mutates in_memory_store.
    """
    from api.core.database import in_memory_store

    repos = build_mongo_repositories(mongo_db)
    draft_id = f"int-draft-iso-{uuid.uuid4().hex[:6]}"
    deleted_id = f"int-deleted-iso-{uuid.uuid4().hex[:6]}"
    created_id = f"int-created-iso-{uuid.uuid4().hex[:6]}"

    base_doc = {
        "schema_version": 1,
        "term": "Term 1",
        "term_number": 1,
        "subject_code": "CS",
        "topic_title": "Mongo Isolation Note",
        "summary": "Integration isolation test",
        "sections": [],
        "approval_status": "approved",
        "last_updated": datetime.now(timezone.utc).isoformat(),
    }

    try:
        # 1. Stale approved note in memory vs draft in MongoDB
        in_memory_store.save_note({**base_doc, "note_id": draft_id, "approval_status": "approved"})
        repos.notes.create({**base_doc, "note_id": draft_id, "approval_status": "draft"})
        student_catalogue_ids = {n["note_id"] for n in repos.notes.list_notes(max_allowed_term=4, include_drafts=False)}
        assert draft_id not in student_catalogue_ids

        # 2. Deleted MongoDB note with stale in-memory copy never resurrects
        in_memory_store.save_note({**base_doc, "note_id": deleted_id, "approval_status": "approved"})
        repos.notes.create({**base_doc, "note_id": deleted_id, "approval_status": "approved"})
        assert repos.notes.delete(deleted_id) is True
        assert repos.notes.get_by_id(deleted_id) is None
        assert repos.notes.exists(deleted_id) is False
        assert deleted_id not in {n["note_id"] for n in repos.notes.list_notes(include_drafts=True)}
        # Deleting in MongoDB did not mutate in_memory_store
        assert in_memory_store.get_note(deleted_id) is not None

        # 3. MongoDB create/upsert does not write into in_memory_store
        repos.notes.create({**base_doc, "note_id": created_id})
        assert in_memory_store.get_note(created_id) is None
        repos.notes.upsert(created_id, {**base_doc, "note_id": created_id, "topic_title": "Updated in Mongo"})
        assert in_memory_store.get_note(created_id) is None
    finally:
        in_memory_store.delete_note(draft_id)
        in_memory_store.delete_note(deleted_id)
        in_memory_store.delete_note(created_id)


def test_mongo_account_deletion_recalculates_comment_scores_and_parity(mongo_db):
    """
    Phase 4.7 real MongoDB test: deleting an account removes its vote IDs and
    recalculates score = upvotes - downvotes identically across MongoDB and memory.
    """
    from api.core.in_memory_store import InMemoryStore
    from api.repositories.memory import build_in_memory_repositories

    mongo_repos = build_mongo_repositories(mongo_db)
    mem_repos = build_in_memory_repositories(InMemoryStore())

    def _run_scenario(repos, prefix: str):
        batch = {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8}
        author = repos.users.upsert_on_login(f"{prefix}_auth", f"{prefix}_a.25bcs10@sst.scaler.com", "Author", None, batch, False)
        bob = repos.users.upsert_on_login(f"{prefix}_bob", f"{prefix}_b.25bcs11@sst.scaler.com", "Bob", None, batch, False)
        carol = repos.users.upsert_on_login(f"{prefix}_carol", f"{prefix}_c.25bcs12@sst.scaler.com", "Carol", None, batch, False)
        dave = repos.users.upsert_on_login(f"{prefix}_dave", f"{prefix}_d.25bcs13@sst.scaler.com", "Dave", None, batch, False)

        note_id = f"{prefix}-score-note"
        c_up = repos.comments.create(note_id, author["user_id"], "Deleted upvote", None, "published", [])
        c_down = repos.comments.create(note_id, author["user_id"], "Deleted downvote", None, "published", [])
        c_multi = repos.comments.create(note_id, author["user_id"], "Multi voters", None, "published", [])

        repos.comments.vote(c_up["id"], bob["user_id"], "upvote")
        repos.comments.vote(c_down["id"], bob["user_id"], "downvote")
        repos.comments.vote(c_multi["id"], bob["user_id"], "upvote")
        repos.comments.vote(c_multi["id"], carol["user_id"], "upvote")
        repos.comments.vote(c_multi["id"], dave["user_id"], "downvote")

        repos.users.delete_cascade(bob["user_id"], bob.get("_id"))

        out = {}
        for key, cid in (("up", c_up["id"]), ("down", c_down["id"]), ("multi", c_multi["id"])):
            doc = repos.comments.get_by_id(cid)
            assert doc is not None
            out[key] = (
                doc["score"],
                len(doc.get("upvoted_by", [])),
                len(doc.get("downvoted_by", [])),
                bob["user_id"] in doc.get("upvoted_by", []),
                bob["user_id"] in doc.get("downvoted_by", []),
            )
        return out

    mongo_out = _run_scenario(mongo_repos, f"mg_{uuid.uuid4().hex[:6]}")
    mem_out = _run_scenario(mem_repos, f"mem_{uuid.uuid4().hex[:6]}")
    assert mongo_out == mem_out
    assert mongo_out["up"] == (0, 0, 0, False, False)
    assert mongo_out["down"] == (0, 0, 0, False, False)
    assert mongo_out["multi"] == (0, 1, 1, False, False)


def test_mongo_concurrent_voting_and_username_race(mongo_db):
    """
    Phase 4.7/4.8 real MongoDB test: concurrent votes keep score exact, and
    concurrent registrations with the same email local-part never raise DuplicateKeyError.
    """
    repos = build_mongo_repositories(mongo_db)
    batch = {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8}

    # 1. Concurrent username registration race on the same base prefix
    shared_prefix = f"race_{uuid.uuid4().hex[:6]}"
    reg_barrier = threading.Barrier(4)

    def _register_worker(idx: int):
        reg_barrier.wait()
        return repos.users.upsert_on_login(
            sub=f"race_sub_{shared_prefix}_{idx}",
            email=f"{shared_prefix}@sst.scaler.com",
            display_name=f"Race Student {idx}",
            avatar_url=None,
            batch_info=batch,
            is_special=False,
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        registered = list(pool.map(_register_worker, range(4)))

    usernames = [u["username"] for u in registered]
    assert len(set(usernames)) == 4

    # Duplicate username update raises ValueError -> mapped to HTTP 409
    with pytest.raises(ValueError, match="already taken"):
        repos.users.update_profile(registered[1]["user_id"], {"username": usernames[0]})

    # 2. Concurrent comment votes keep score == upvotes - downvotes
    target = repos.comments.create("int-vote-note", registered[0]["user_id"], "Concurrent votes", None, "published", [])
    vote_barrier = threading.Barrier(4)
    actions = ["upvote", "upvote", "downvote", "upvote"]

    def _vote_worker(item):
        uid, act = item
        vote_barrier.wait()
        return repos.comments.vote(target["id"], uid, act)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(_vote_worker, [(u["user_id"], act) for u, act in zip(registered, actions, strict=True)]))

    final_doc = repos.comments.get_by_id(target["id"])
    assert final_doc is not None
    up_set = set(final_doc.get("upvoted_by", []))
    down_set = set(final_doc.get("downvoted_by", []))
    assert up_set.isdisjoint(down_set)
    assert final_doc["score"] == len(up_set) - len(down_set) == 2


def test_mongo_profile_comment_and_quiz_aggregations_and_bootstrap(mongo_db):
    """
    Phase 5 real MongoDB test:
    - Comment and quiz stats run as MongoDB aggregation pipelines matching InMemoryStore parity.
    - Compound comment index (user_id, status, created_at) exists.
    - bootstrap_database() preserves edits under $setOnInsert and overwrites when force_overwrite=True.
    """
    from api.core.database import bootstrap_database, in_memory_store
    from api.core.in_memory_store import InMemoryStore
    from api.repositories.memory import build_in_memory_repositories

    # 1. Compound index present on comments
    comment_indexes = mongo_db[Collections.COMMENTS].index_information()
    assert any(
        idx.get("key") == [("user_id", 1), ("status", 1), ("created_at", -1)]
        for idx in comment_indexes.values()
    )

    mongo_repos = build_mongo_repositories(mongo_db)
    mem_store = InMemoryStore()
    mem_repos = build_in_memory_repositories(mem_store)

    prefix = f"agg_{uuid.uuid4().hex[:6]}"
    notes = [
        {
            "schema_version": 1,
            "note_id": f"{prefix}-t1-pub",
            "term": "Term 1",
            "term_number": 1,
            "subject_code": "CS",
            "topic_title": "Agg T1",
            "summary": "Public T1",
            "sections": [],
            "approval_status": "approved",
            "last_updated": datetime.now(timezone.utc).isoformat(),
        },
        {
            "schema_version": 1,
            "note_id": f"{prefix}-t5-pub",
            "term": "Term 5",
            "term_number": 5,
            "subject_code": "ML",
            "topic_title": "Agg T5",
            "summary": "Public T5",
            "sections": [],
            "approval_status": "approved",
            "last_updated": datetime.now(timezone.utc).isoformat(),
        },
        {
            "schema_version": 1,
            "note_id": f"{prefix}-t1-draft",
            "term": "Term 1",
            "term_number": 1,
            "subject_code": "CS",
            "topic_title": "Agg Draft",
            "summary": "Draft T1",
            "sections": [],
            "approval_status": "draft",
            "last_updated": datetime.now(timezone.utc).isoformat(),
        },
    ]
    for doc in notes:
        mongo_repos.notes.create(dict(doc))
        mem_repos.notes.create(dict(doc))

    batch = {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8}
    mg_user = mongo_repos.users.upsert_on_login(f"{prefix}_sub", f"{prefix}.25bcs1@sst.scaler.com", "Agg Student", None, batch, False)
    mem_user = mem_repos.users.upsert_on_login(f"{prefix}_sub", f"{prefix}.25bcs1@sst.scaler.com", "Agg Student", None, batch, False)
    mg_uid = mg_user["user_id"]
    mem_uid = mem_user["user_id"]

    # Create 6 T1 comments, 2 T5 comments, 1 draft comment, 1 orphan comment, 1 quarantined comment
    specs = [
        (f"{prefix}-t1-pub", f"T1-{i}", "published", i, f"2026-10-01T00:00:0{i}+00:00")
        for i in range(6)
    ] + [
        (f"{prefix}-t5-pub", "T5-0", "published", 10, "2026-10-02T00:00:00+00:00"),
        (f"{prefix}-t5-pub", "T5-1", "published", 5, "2026-10-02T00:00:01+00:00"),
        (f"{prefix}-t1-draft", "Draft-0", "published", 99, "2026-10-03T00:00:00+00:00"),
        ("missing-orphan-note", "Orphan-0", "published", 99, "2026-10-03T00:00:01+00:00"),
        (f"{prefix}-t1-pub", "Quarantined-0", "quarantined", 50, "2026-10-03T00:00:02+00:00"),
    ]
    for nid, text, st, sc, ts in specs:
        mc = mongo_repos.comments.create(nid, mg_uid, text, None, st, [])
        from bson import ObjectId
        mongo_db[Collections.COMMENTS].update_one(
            {"_id": ObjectId(mc["id"])},
            {"$set": {"score": sc, "created_at": ts}},
        )
        ic = mem_repos.comments.create(nid, mem_uid, text, None, st, [])
        mem_store.comments[ic["id"]]["score"] = sc
        mem_store.comments[ic["id"]]["created_at"] = ts

    for max_t, elevated in ((4, False), (8, False), (None, True)):
        mg_tot, mg_up, mg_rec = mongo_repos.comments.get_user_comment_stats(
            mg_uid, viewer_max_term=max_t, viewer_is_elevated=elevated
        )
        mem_tot, mem_up, mem_rec = mem_repos.comments.get_user_comment_stats(
            mem_uid, viewer_max_term=max_t, viewer_is_elevated=elevated
        )
        assert (mg_tot, mg_up) == (mem_tot, mem_up) == (8, sum(range(6)) + 10 + 5)
        assert len(mg_rec) == len(mem_rec) == 5
        assert [(r["note_id"], r["content"], r["score"]) for r in mg_rec] == [
            (r["note_id"], r["content"], r["score"]) for r in mem_rec
        ]

    # 2. Quiz stats aggregation vs in-memory parity (including legacy document without questions_available/questions_attempted)
    attempts = [
        (
            f"{prefix}-t1-pub",
            {
                "user_id": mg_uid,
                "note_id": f"{prefix}-t1-pub",
                "is_completed": True,
                "score": 3,
                "total_questions": 4,
                "questions_available": 4,
                "questions_attempted": 4,
                "checked_questions": {"q1": True, "q2": True, "q3": True, "q4": True},
            },
        ),
        (
            f"{prefix}-t5-pub",
            {
                "user_id": mg_uid,
                "note_id": f"{prefix}-t5-pub",
                "is_completed": False,
                "score": 1,
                "total_questions": 5,
                "checked_questions": {"q1": True, "q2": True},
            },
        ),
    ]
    for nid, data in attempts:
        mongo_repos.quizzes.save_attempt(mg_uid, nid, dict(data))
        mem_store.quiz_attempts[f"{mem_uid}:{nid}"] = {**data, "user_id": mem_uid}

    mg_qstats = mongo_repos.quizzes.get_user_stats(mg_uid)
    mem_qstats = mem_repos.quizzes.get_user_stats(mem_uid)
    assert mg_qstats == mem_qstats == {
        "quizzes_attempted": 2,
        "quizzes_completed": 1,
        "total_questions_answered": 6,
        "questions_available": 9,
        "questions_attempted": 6,
        "questions_correct": 4,
        "total_correct": 4,
        "accuracy": 67,
    }

    # 3. bootstrap_database() preserves edits via $setOnInsert and overwrites with force_overwrite=True
    target_nid = "cn-lecture-01-introduction"
    had_in_mem = in_memory_store.get_note(target_nid)
    try:
        in_memory_store.delete_note(target_nid)
        summary_1 = bootstrap_database(db=mongo_db, force_overwrite=False)
        assert summary_1["backend"] == "mongodb"
        assert summary_1["indexes_created"] is True
        assert summary_1["notes_seeded"] == 31
        assert in_memory_store.get_note(target_nid) is None

        orig_doc = mongo_repos.get_by_id(target_nid) if hasattr(mongo_repos, "get_by_id") else mongo_repos.notes.get_by_id(target_nid)
        assert orig_doc is not None
        orig_title = orig_doc["topic_title"]

        mongo_db[Collections.NOTES].update_one(
            {"note_id": target_nid},
            {"$set": {"topic_title": "Custom Admin Edit"}},
        )
        bootstrap_database(db=mongo_db, force_overwrite=False)
        assert mongo_repos.notes.get_by_id(target_nid)["topic_title"] == "Custom Admin Edit"

        bootstrap_database(db=mongo_db, force_overwrite=True)
        assert mongo_repos.notes.get_by_id(target_nid)["topic_title"] == orig_title
    finally:
        if had_in_mem is not None:
            in_memory_store.save_note(had_in_mem)


def test_mongo_comments_top_sort_index_and_author_lookup_formats(mongo_db):
    """
    Verifies sort=top uses note_id_1_score_-1_created_at_-1 IXSCAN (no SORT stage) and
    the indexed author $lookup resolves ObjectId users, string _id users, and [deleted].
    """
    from api.repositories.mongo.common import _author_lookup_stages

    comment_indexes = set(mongo_db[Collections.COMMENTS].index_information().keys())
    assert "note_id_1_score_-1_created_at_-1" in comment_indexes

    repos = build_mongo_repositories(mongo_db)
    prefix = f"int-idx-{uuid.uuid4().hex[:6]}"
    note_id = f"{prefix}-note"

    oid_user = repos.users.upsert_on_login(
        sub=f"{prefix}_sub_oid",
        email=f"{prefix}.25bcs01@sst.scaler.com",
        display_name="OID Author",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    str_user_id = f"str_user_{uuid.uuid4().hex[:8]}"
    mongo_db[Collections.USERS].insert_one({
        "_id": str_user_id,
        "google_sub_id": f"{prefix}_sub_str",
        "email": f"{prefix}.25bcs02@sst.scaler.com",
        "username": f"{prefix}_str_author",
        "role": "moderator",
        "status": "active",
    })

    c1 = repos.comments.create(note_id, oid_user["user_id"], "OID author low score", None, "published", [])
    c2 = repos.comments.create(note_id, str_user_id, "String ID author high score", None, "published", [])
    repos.comments.vote(c2["id"], oid_user["user_id"], "upvote")
    c3 = repos.comments.create(note_id, "[deleted]", "Anonymized thread anchor", None, "published", [])

    listed = repos.comments.list_for_note(note_id, sort="top")
    assert [c["id"] for c in listed] == [c2["id"], c3["id"], c1["id"]]
    assert listed[0]["username"] == f"{prefix}_str_author"
    assert listed[0]["author_role"] == "moderator"
    assert listed[1].get("username") is None
    assert listed[1]["author_role"] == "student"
    assert listed[2]["username"] == oid_user["username"]
    assert listed[2]["author_role"] == "student"

    pipeline = [
        {
            "$match": {
                "note_id": note_id,
                "$or": [
                    {"status": {"$in": ["published", "reported"]}},
                    {"status": {"$exists": False}},
                ],
            }
        },
        {"$sort": {"score": -1, "created_at": -1}},
        *_author_lookup_stages(),
    ]
    exp = mongo_db.command(
        "explain",
        {"aggregate": Collections.COMMENTS, "pipeline": pipeline, "cursor": {}},
        verbosity="executionStats",
    )
    winning_plan = exp["stages"][0]["$cursor"]["queryPlanner"]["winningPlan"]

    def _collect_stages(node):
        names = [node["stage"]] if "stage" in node else []
        if "inputStage" in node:
            names.extend(_collect_stages(node["inputStage"]))
        for sub in node.get("inputStages", []):
            names.extend(_collect_stages(sub))
        return names

    stage_names = _collect_stages(winning_plan)
    assert "SORT" not in stage_names
    assert "IXSCAN" in stage_names

    # Verify public projection computes viewer user_vote without exposing internal voter/report arrays
    from api.schemas.comment import ModerationCommentResponse, to_public_comment

    repos.comments.report(c1["id"], str_user_id, "Mongo privacy check", threshold=5, window_hours=2)
    mongo_listed = repos.comments.list_for_note(note_id, sort="top")
    raw_c2 = next(c for c in mongo_listed if c["id"] == c2["id"])
    raw_c1 = next(c for c in mongo_listed if c["id"] == c1["id"])

    pub_for_oid_user = to_public_comment(raw_c2, oid_user["user_id"]).model_dump()
    assert pub_for_oid_user["user_vote"] == "upvote"
    for private_key in ("upvoted_by", "downvoted_by", "reported_by", "report_history", "moderation_reasons"):
        assert private_key not in pub_for_oid_user

    pub_for_other_user = to_public_comment(raw_c2, str_user_id).model_dump()
    assert pub_for_other_user["user_vote"] is None

    mod_view = ModerationCommentResponse(**raw_c1).model_dump()
    assert str_user_id in mod_view["reported_by"]
    assert "Mongo privacy check" in mod_view["moderation_reasons"]


def test_mongo_comments_cursor_pagination_and_explain(mongo_db):
    """
    Verifies MongoDB keyset comment pagination across multiple pages, bounded reply previews,
    paginated /replies, deep-link ancestor inclusion, invalid cursor rejection, and IXSCAN plan.
    """
    comment_indexes = set(mongo_db[Collections.COMMENTS].index_information().keys())
    assert "note_id_1_parent_id_1_score_-1_created_at_-1__id_-1" in comment_indexes
    assert "note_id_1_parent_id_1_created_at_-1__id_-1" in comment_indexes

    repos = build_mongo_repositories(mongo_db)
    prefix = f"int-page-{uuid.uuid4().hex[:6]}"
    note_id = f"{prefix}-note"

    user = repos.users.upsert_on_login(
        sub=f"{prefix}_sub",
        email=f"{prefix}.25bcs50@sst.scaler.com",
        display_name="Mongo Pager",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    uid = user["user_id"]

    roots = []
    for i in range(6):
        c = repos.comments.create(note_id, uid, f"Mongo Root {i}", None, "published", [])
        from bson import ObjectId
        score_val = 5 if i in (1, 2) else (10 if i == 5 else 0)
        mongo_db[Collections.COMMENTS].update_one(
            {"_id": ObjectId(c["id"])},
            {"$set": {"created_at": f"2026-10-01T00:0{i}:00+00:00", "score": score_val}},
        )
        roots.append(c["id"])

    # Walk pages for sort="top" (limit=2 -> 3 pages)
    top_ids = []
    cur = None
    while True:
        page, cur, has_more = repos.comments.list_for_note_paginated(
            note_id, sort="top", limit=2, cursor=cur
        )
        top_ids.extend(c["id"] for c in page if not c.get("parent_id"))
        if not has_more:
            assert cur is None
            break
        assert cur is not None

    assert len(top_ids) == 6
    assert len(set(top_ids)) == 6
    assert top_ids[0] == roots[5]
    assert top_ids[1] == roots[2]
    assert top_ids[2] == roots[1]

    # Walk pages for sort="newest"
    newest_ids = []
    cur = None
    while True:
        page, cur, has_more = repos.comments.list_for_note_paginated(
            note_id, sort="newest", limit=4, cursor=cur
        )
        newest_ids.extend(c["id"] for c in page if not c.get("parent_id"))
        if not has_more:
            break
    assert newest_ids == list(reversed(roots))

    # Mismatched/malformed cursor raises ValueError
    with pytest.raises(ValueError):
        repos.comments.list_for_note_paginated(note_id, sort="top", cursor="bad-cursor")

    # Bounded reply preview (8 replies under top root, preview limit=5) + /replies pagination
    reply_ids = []
    for j in range(8):
        r = repos.comments.create(note_id, uid, f"Mongo Reply {j}", roots[5], "published", [])
        from bson import ObjectId
        mongo_db[Collections.COMMENTS].update_one(
            {"_id": ObjectId(r["id"])},
            {"$set": {"created_at": f"2026-10-01T01:0{j}:00+00:00"}},
        )
        reply_ids.append(r["id"])

    p1, _, _ = repos.comments.list_for_note_paginated(note_id, sort="top", limit=2, reply_preview_limit=5)
    root_top = next(c for c in p1 if c["id"] == roots[5])
    assert root_top["reply_count"] == 8
    assert root_top["has_more_replies"] is True
    assert len([c for c in p1 if c.get("parent_id") == roots[5]]) == 5

    rp1, rcur, rmore = repos.comments.list_replies_paginated(note_id, roots[5], limit=5)
    assert len(rp1) == 5 and rmore is True and rcur is not None
    rp2, rcur2, rmore2 = repos.comments.list_replies_paginated(note_id, roots[5], limit=5, cursor=rcur)
    assert len(rp2) == 3 and rmore2 is False and rcur2 is None
    assert [c["id"] for c in rp1 + rp2] == reply_ids

    # Deep-link target_comment_id under older root (roots[0]) included on page 1
    deep = repos.comments.create(note_id, uid, "Mongo deep reply", roots[0], "published", [])
    deep_page, _, _ = repos.comments.list_for_note_paginated(
        note_id, sort="top", limit=2, target_comment_id=deep["id"]
    )
    deep_ids = [c["id"] for c in deep_page]
    assert roots[0] in deep_ids
    assert deep["id"] in deep_ids
    assert len(deep_ids) == len(set(deep_ids))

    # Verify MongoDB query planner uses IXSCAN (no SORT stage) for root pagination queries
    for sort_mode, sort_spec in (
        ("top", {"score": -1, "created_at": -1, "_id": -1}),
        ("newest", {"created_at": -1, "_id": -1}),
    ):
        exp = mongo_db.command(
            "explain",
            {
                "aggregate": Collections.COMMENTS,
                "pipeline": [
                    {
                        "$match": {
                            "note_id": note_id,
                            "parent_id": None,
                            "$or": [
                                {"status": {"$in": ["published", "reported"]}},
                                {"status": {"$exists": False}},
                            ],
                        }
                    },
                    {"$sort": sort_spec},
                    {"$limit": 21},
                ],
                "cursor": {},
            },
            verbosity="executionStats",
        )
        qp = (
            exp["stages"][0]["$cursor"]["queryPlanner"]
            if "stages" in exp
            else exp["queryPlanner"]
        )
        wp = qp["winningPlan"]

        def _stages(node):
            out = [node["stage"]] if "stage" in node else []
            if "queryPlan" in node:
                out.extend(_stages(node["queryPlan"]))
            if "inputStage" in node:
                out.extend(_stages(node["inputStage"]))
            for sub in node.get("inputStages", []):
                out.extend(_stages(sub))
            return out

        names = _stages(wp)
        assert "SORT" not in names, f"Unexpected SORT stage for {sort_mode}: {wp}"
        assert "IXSCAN" in names

    # Verify reply-count aggregation restricts by note_id and uses IXSCAN (never COLLSCAN)
    reply_count_exp = mongo_db.command(
        "explain",
        {
            "aggregate": Collections.COMMENTS,
            "pipeline": [
                {
                    "$match": {
                        "note_id": note_id,
                        "parent_id": {"$in": [roots[5], roots[0]]},
                        "$or": [
                            {"status": {"$in": ["published", "reported"]}},
                            {"status": {"$exists": False}},
                        ],
                    }
                },
                {"$group": {"_id": "$parent_id", "count": {"$sum": 1}}},
            ],
            "cursor": {},
        },
        verbosity="executionStats",
    )
    rc_qp = (
        reply_count_exp["stages"][0]["$cursor"]["queryPlanner"]
        if "stages" in reply_count_exp
        else reply_count_exp["queryPlanner"]
    )
    rc_names = _stages(rc_qp["winningPlan"])
    assert "COLLSCAN" not in rc_names, f"Reply-count aggregation fell back to COLLSCAN: {rc_qp['winningPlan']}"
    assert "IXSCAN" in rc_names, f"Expected IXSCAN in reply-count plan, got: {rc_qp['winningPlan']}"
    rc_stats = (
        reply_count_exp["stages"][0]["$cursor"].get("executionStats", {})
        if "stages" in reply_count_exp
        else reply_count_exp.get("executionStats", {})
    )
    if "totalDocsExamined" in rc_stats:
        # Must examine only documents matching note_id + parent_id, never scanning unrelated notes
        assert rc_stats["totalDocsExamined"] <= 10


def test_mongo_atomic_annotation_quotas_concurrent_and_rollback(mongo_db, monkeypatch):
    """
    Pass 2 Phase 1 real MongoDB test:
    - Concurrent per-user, per-lecture, and collection quota enforcement via transactions.
    - Rollback on failed insert (duplicate collection name and injected insert failure).
    - TransientTransactionError retry without double counting.
    - Deletion decrements counters exactly once.
    - Migration/initialization of pre-existing records + sync_annotation_quotas.
    - Account deletion cleans up annotation_quotas documents.
    """
    from pymongo.errors import OperationFailure

    from api.repositories.base import QuotaExceededError
    from scripts.sync_annotation_quotas import sync_annotation_quotas

    repos = build_mongo_repositories(mongo_db)
    uid = f"quota_u_{uuid.uuid4().hex[:8]}"
    uid_lec = f"quota_lec_{uuid.uuid4().hex[:8]}"
    uid_col = f"quota_col_{uuid.uuid4().hex[:8]}"

    def _payload(lecture_id: str, idx: int) -> dict:
        return {
            "lecture_id": lecture_id,
            "source_type": "html_package",
            "section_id": "sec-1",
            "block_id": "blk-1",
            "selected_text": f"Highlighted snippet {idx}",
            "prefix": "pre",
            "suffix": "suf",
            "start_offset": idx,
            "end_offset": idx + 5,
            "content_version": 1,
            "color": "yellow",
            "note": "",
            "tags": [],
        }

    # 1. Concurrent annotation creation against max_per_user (10 threads, limit 4)
    barrier_user = threading.Barrier(10)

    def _create_user_quota(idx: int):
        barrier_user.wait()
        try:
            return ("ok", repos.annotations.create(uid, _payload(f"lec-{idx % 3}", idx), max_per_user=4, max_per_lecture=10))
        except QuotaExceededError:
            return ("quota", None)

    with ThreadPoolExecutor(max_workers=10) as pool:
        res_user = list(pool.map(_create_user_quota, range(10)))

    assert sum(1 for k, _ in res_user if k == "ok") == 4
    assert sum(1 for k, _ in res_user if k == "quota") == 6
    assert repos.annotations.count_for_user(uid) == 4
    u_qdoc = mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid}"})
    assert u_qdoc is not None and u_qdoc["annotations_count"] == 4

    # 2. Concurrent annotation creation against max_per_lecture (8 threads, limit 3)
    barrier_lec = threading.Barrier(8)

    def _create_lec_quota(idx: int):
        barrier_lec.wait()
        try:
            return ("ok", repos.annotations.create(uid_lec, _payload("cn-t5-l06", idx), max_per_user=20, max_per_lecture=3))
        except QuotaExceededError:
            return ("quota", None)

    with ThreadPoolExecutor(max_workers=8) as pool:
        res_lec = list(pool.map(_create_lec_quota, range(8)))

    assert sum(1 for k, _ in res_lec if k == "ok") == 3
    assert sum(1 for k, _ in res_lec if k == "quota") == 5
    assert repos.annotations.count_for_user(uid_lec, lecture_id="cn-t5-l06") == 3
    lec_qdoc = mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"lec:{uid_lec}:cn-t5-l06"})
    assert lec_qdoc is not None and lec_qdoc["annotations_count"] == 3

    # 3. Concurrent collection creation against max_collections (8 threads, limit 3)
    barrier_col = threading.Barrier(8)

    def _create_col_quota(idx: int):
        barrier_col.wait()
        try:
            return ("ok", repos.annotations.create_collection(uid_col, f"Col {idx}", max_collections=3))
        except QuotaExceededError:
            return ("quota", None)

    with ThreadPoolExecutor(max_workers=8) as pool:
        res_col = list(pool.map(_create_col_quota, range(8)))

    assert sum(1 for k, _ in res_col if k == "ok") == 3
    assert sum(1 for k, _ in res_col if k == "quota") == 5
    assert repos.annotations.count_collections(uid_col) == 3
    col_qdoc = mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid_col}"})
    assert col_qdoc is not None and col_qdoc["collections_count"] == 3

    # 4. Failed insert rollback: duplicate collection name + injected annotation insert failure
    uid_rb = f"quota_rb_{uuid.uuid4().hex[:8]}"
    c1 = repos.annotations.create_collection(uid_rb, "Unique Name", max_collections=5)
    with pytest.raises(ValueError, match="already exists"):
        repos.annotations.create_collection(uid_rb, "Unique Name", max_collections=5)
    rb_qdoc = mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid_rb}"})
    assert rb_qdoc is not None and rb_qdoc["collections_count"] == 1
    assert repos.annotations.count_collections(uid_rb) == 1

    orig_insert_one = mongo_db[Collections.ANNOTATIONS].insert_one

    def _failing_insert_one(*args, **kwargs):
        raise RuntimeError("Simulated disk failure during insert")

    monkeypatch.setattr(repos.annotations._col, "insert_one", _failing_insert_one)
    with pytest.raises(RuntimeError, match="Simulated disk failure"):
        repos.annotations.create(uid_rb, _payload("cn-t5-l01", 0), max_per_user=5, max_per_lecture=5)
    monkeypatch.setattr(repos.annotations._col, "insert_one", orig_insert_one)

    assert repos.annotations.count_for_user(uid_rb) == 0
    rb_qdoc_after = mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid_rb}"})
    assert rb_qdoc_after is not None and rb_qdoc_after["annotations_count"] == 1 - 1
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"lec:{uid_rb}:cn-t5-l01"}) is None

    # 5. Transaction retry behavior on TransientTransactionError (no double counting)
    attempts = {"n": 0}
    orig_ann_insert = repos.annotations._col.insert_one

    def _transient_once_insert(*args, **kwargs):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise OperationFailure(
                "Simulated write conflict",
                code=112,
                details={"errorLabels": ["TransientTransactionError"], "errmsg": "WriteConflict"},
            )
        return orig_ann_insert(*args, **kwargs)

    monkeypatch.setattr(repos.annotations._col, "insert_one", _transient_once_insert)
    retried_ann = repos.annotations.create(uid_rb, _payload("cn-t5-l01", 1), max_per_user=5, max_per_lecture=5)
    monkeypatch.setattr(repos.annotations._col, "insert_one", orig_ann_insert)

    assert attempts["n"] == 2
    assert repos.annotations.count_for_user(uid_rb) == 1
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid_rb}"})["annotations_count"] == 1
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"lec:{uid_rb}:cn-t5-l01"})["annotations_count"] == 1

    # 6. Deletion decrements counters exactly once; repeated delete does not underflow
    assert repos.annotations.delete(retried_ann["id"], uid_rb) is True
    assert repos.annotations.delete(retried_ann["id"], uid_rb) is False
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid_rb}"})["annotations_count"] == 0
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"lec:{uid_rb}:cn-t5-l01"})["annotations_count"] == 0
    assert repos.annotations.delete_collection(c1["id"], uid_rb) is True
    assert repos.annotations.delete_collection(c1["id"], uid_rb) is False
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid_rb}"})["collections_count"] == 0

    # 7. Pre-existing records (without annotation_quotas docs) are accounted for on write and sync
    uid_pre = f"quota_pre_{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now(timezone.utc).isoformat()
    mongo_db[Collections.ANNOTATIONS].insert_many(
        [
            {
                "_id": f"pre_{i}_{uuid.uuid4().hex[:6]}",
                "user_id": uid_pre,
                "lecture_id": "cn-t5-l02",
                "source_type": "html_package",
                "section_id": "s1",
                "block_id": "b1",
                "selected_text": f"pre {i}",
                "prefix": "",
                "suffix": "",
                "start_offset": i,
                "end_offset": i + 2,
                "content_version": 1,
                "color": "yellow",
                "note": "",
                "tags": [],
                "collection_id": None,
                "status": "anchored",
                "created_at": now_iso,
                "updated_at": now_iso,
            }
            for i in range(2)
        ]
    )
    with pytest.raises(QuotaExceededError):
        repos.annotations.create(uid_pre, _payload("cn-t5-l02", 99), max_per_user=2, max_per_lecture=5)
    # Reconcile via sync_annotation_quotas script
    dry_summary = sync_annotation_quotas(mongo_db, confirm=False)
    assert dry_summary["dry_run"] is True
    assert dry_summary["user_docs_needing_sync"] >= 1
    applied_summary = sync_annotation_quotas(mongo_db, confirm=True)
    assert applied_summary["dry_run"] is False
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid_pre}"})["annotations_count"] == 2
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"lec:{uid_pre}:cn-t5-l02"})["annotations_count"] == 2

    # 8. Account deletion cleans up annotation_quotas docs
    u_del = repos.users.upsert_on_login(
        sub=f"qdel_{uuid.uuid4().hex[:8]}",
        email=f"qdel_{uuid.uuid4().hex[:6]}.25bcs10@sst.scaler.com",
        display_name="Quota Delete",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    repos.annotations.create(u_del["user_id"], _payload("cn-t5-l03", 1), max_per_user=10, max_per_lecture=10)
    assert mongo_db[Collections.ANNOTATION_QUOTAS].count_documents({"user_id": u_del["user_id"]}) == 2
    repos.users.delete_cascade(u_del["user_id"], u_del.get("_id"))
    assert mongo_db[Collections.ANNOTATION_QUOTAS].count_documents({"user_id": u_del["user_id"]}) == 0


def test_mongo_pending_account_deletion_recovery_stages(mongo_db, monkeypatch):
    """
    Pass 2 Phase 2 real MongoDB test:
    Simulates crashes after tombstoning, session revocation, private-data cleanup,
    and comment cleanup, verifies login remains blocked while deletion_pending,
    and verifies recover_pending_deletions completes cleanup idempotently.
    """
    from scripts.recover_pending_deletions import recover_pending_deletions

    repos = build_mongo_repositories(mongo_db)
    batch = {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8}

    # Helper user to reply to parent comments so anonymization path is exercised
    replier = repos.users.upsert_on_login(
        sub=f"rep_rec_{uuid.uuid4().hex[:8]}",
        email=f"rep_{uuid.uuid4().hex[:6]}.25bcs10@sst.scaler.com",
        display_name="Replier",
        avatar_url=None,
        batch_info=batch,
        is_special=False,
    )

    stages = [
        ("sessions", Collections.SESSIONS, "delete_many"),
        ("bookmarks", Collections.BOOKMARKS, "delete_many"),
        ("comments_vote_scrub", Collections.COMMENTS, "update_many"),
        ("user_delete", Collections.USERS, "delete_one"),
    ]

    for stage_name, col_name, method_name in stages:
        sub = f"pend_{stage_name}_{uuid.uuid4().hex[:6]}"
        email = f"pend_{stage_name}_{uuid.uuid4().hex[:4]}.25bcs10@sst.scaler.com"
        u = repos.users.upsert_on_login(sub, email, f"Pending {stage_name}", None, batch, False)
        uid = u["user_id"]

        repos.users.create_session(uid, f"sess_{stage_name}_{uuid.uuid4().hex[:6]}", datetime.now(timezone.utc) + timedelta(days=1))
        repos.bookmarks.add(uid, "cn-t5-l01")
        repos.annotations.create(
            uid,
            {
                "lecture_id": "cn-t5-l01",
                "section_id": "s1",
                "block_id": "b1",
                "selected_text": "text",
                "start_offset": 0,
                "end_offset": 4,
            },
        )
        parent = repos.comments.create("cn-t5-l01", uid, "Parent comment", None, "published", [])
        leaf = repos.comments.create("cn-t5-l01", uid, "Leaf comment", None, "published", [])
        repos.comments.create("cn-t5-l01", replier["user_id"], "Child reply", parent["id"], "published", [])

        from pymongo.collection import Collection

        orig_method = getattr(Collection, method_name)

        def _fail_once(self_col, *args, _col=col_name, _stage=stage_name, _orig=orig_method, **kwargs):
            if self_col.name == _col:
                raise RuntimeError(f"Simulated crash at {_stage}")
            return _orig(self_col, *args, **kwargs)

        monkeypatch.setattr(Collection, method_name, _fail_once)
        try:
            with pytest.raises(RuntimeError, match=f"Simulated crash at {stage_name}"):
                repos.users.delete_cascade(uid, u.get("_id"))
        finally:
            monkeypatch.setattr(Collection, method_name, orig_method)

        # User is tombstoned and cannot reactivate via re-login
        with pytest.raises(ValueError, match="deletion is in progress"):
            repos.users.upsert_on_login(sub, email, f"Pending {stage_name}", None, batch, False)

        # Dry-run lists the pending user without deleting it
        dry = recover_pending_deletions(repos, confirm=False, limit=50)
        assert dry["dry_run"] is True
        assert dry["found"] >= 1
        assert repos.users.get_by_id(uid) is not None

        # Confirm recovery completes deletion
        applied = recover_pending_deletions(repos, confirm=True, limit=50)
        assert applied["dry_run"] is False
        assert uid in applied["recovered_ids"]
        assert applied["failed"] == 0

        assert repos.users.get_by_id(uid) is None
        assert mongo_db[Collections.SESSIONS].count_documents({"user_id": uid}) == 0
        assert mongo_db[Collections.BOOKMARKS].count_documents({"user_id": uid}) == 0
        assert mongo_db[Collections.ANNOTATIONS].count_documents({"user_id": uid}) == 0
        assert mongo_db[Collections.ANNOTATION_QUOTAS].count_documents({"user_id": uid}) == 0
        assert repos.comments.get_by_id(leaf["id"]) is None
        anon_parent = repos.comments.get_by_id(parent["id"])
        assert anon_parent is not None and anon_parent["user_id"] == "[deleted]"

        # Second run is idempotent
        second = recover_pending_deletions(repos, confirm=True, limit=50)
        assert second["recovered"] == 0


def test_mongo_concurrent_lecture_publish_and_rollback(mongo_db, monkeypatch):
    """
    Pass 2 Phase 3 real MongoDB test:
    - Independent repository instances publishing versions concurrently via CAS
      preserve all versions without lost updates.
    - Idempotent re-publish succeeds; conflicting checksum raises ValueError.
    - Concurrent rollback and publish preserve version history and consistency.
    - CAS retry exhaustion raises RuntimeError.
    """
    note_id = f"conc-lec-{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now(timezone.utc).isoformat()

    def _ver_entry(ver: int, checksum: str) -> dict:
        return {
            "version": ver,
            "checksum": checksum,
            "storage_prefix": f"lectures/{note_id}/versions/{ver}",
            "entry_file": "index.html",
            "bridge_protocol_version": 1,
            "status": "published",
            "created_at": now_iso,
            "created_by": f"pub-v{ver}",
        }

    # 1. Concurrent publish of v1, v2, v3 from independent repo instances
    barrier = threading.Barrier(3)

    def _pub_worker(ver: int):
        independent_repos = build_mongo_repositories(mongo_db)
        barrier.wait()
        return independent_repos.notes.publish_html_package_version(
            note_id,
            term="Term 5",
            term_number=5,
            subject_code="CN",
            topic_title="Concurrent Lecture",
            version_entry=_ver_entry(ver, f"chk_{ver}_{'a' * 56}"),
            now_iso=now_iso,
            actor=f"actor-{ver}",
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        pub_results = list(pool.map(_pub_worker, [1, 2, 3]))

    assert len(pub_results) == 3
    repos = build_mongo_repositories(mongo_db)
    stored = repos.notes.get_by_id(note_id)
    assert stored is not None
    pkg = stored["html_package"]
    versions = sorted(int(v["version"]) for v in pkg["versions"])
    assert versions == [1, 2, 3]
    assert int(pkg["revision"]) >= 3

    # 2. Idempotent re-publish succeeds without duplicating version entry
    idem = repos.notes.publish_html_package_version(
        note_id,
        term="Term 5",
        term_number=5,
        subject_code="CN",
        topic_title="Concurrent Lecture",
        version_entry=_ver_entry(2, f"chk_2_{'a' * 56}"),
        now_iso=now_iso,
        actor="actor-2-retry",
    )
    assert len(idem["html_package"]["versions"]) == 3

    # 3. Conflicting checksum for existing version raises ValueError
    with pytest.raises(ValueError, match="different checksum"):
        repos.notes.publish_html_package_version(
            note_id,
            term="Term 5",
            term_number=5,
            subject_code="CN",
            topic_title="Concurrent Lecture",
            version_entry=_ver_entry(2, f"chk_bad_{'b' * 56}"),
            now_iso=now_iso,
            actor="actor-bad",
        )

    # 4. Concurrent rollback to v1 and publish of v4
    rb_barrier = threading.Barrier(2)

    def _rollback_worker():
        r = build_mongo_repositories(mongo_db)
        rb_barrier.wait()
        return r.notes.rollback_html_package_version(note_id, 1, actor="rb-mod", now_iso=now_iso)

    def _pub_v4_worker():
        r = build_mongo_repositories(mongo_db)
        rb_barrier.wait()
        return r.notes.publish_html_package_version(
            note_id,
            term="Term 5",
            term_number=5,
            subject_code="CN",
            topic_title="Concurrent Lecture",
            version_entry=_ver_entry(4, f"chk_4_{'a' * 56}"),
            now_iso=now_iso,
            actor="actor-4",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_rb = pool.submit(_rollback_worker)
        f_p4 = pool.submit(_pub_v4_worker)
        f_rb.result()
        f_p4.result()

    after_rb = repos.notes.get_by_id(note_id)
    assert after_rb is not None
    assert sorted(int(v["version"]) for v in after_rb["html_package"]["versions"]) == [1, 2, 3, 4]
    cur_v = int(after_rb["html_package"]["current_version"])
    assert cur_v in (1, 4)
    matching_v = next(v for v in after_rb["html_package"]["versions"] if int(v["version"]) == cur_v)
    assert after_rb["html_package"]["content_checksum"] == matching_v["checksum"]

    # 5. CAS retry exhaustion raises RuntimeError
    monkeypatch.setattr(repos.notes._col, "find_one_and_update", lambda *a, **kw: None)
    with pytest.raises(RuntimeError, match="Concurrent publication conflict"):
        repos.notes.publish_html_package_version(
            note_id,
            term="Term 5",
            term_number=5,
            subject_code="CN",
            topic_title="Concurrent Lecture",
            version_entry=_ver_entry(5, f"chk_5_{'a' * 56}"),
            now_iso=now_iso,
            actor="actor-5",
        )


def test_mongo_annotation_cursor_fingerprint_and_pagination(mongo_db):
    """
    Pass 2 Phase 5 real MongoDB test:
    - Keyset pagination returns disjoint pages in order.
    - Cursor is bound to user_id, sort, and all active filters.
    """
    repos = build_mongo_repositories(mongo_db)
    uid = f"cur_u_{uuid.uuid4().hex[:8]}"
    other_uid = f"cur_other_{uuid.uuid4().hex[:8]}"

    for idx in range(5):
        repos.annotations.create(
            uid,
            {
                "lecture_id": "cn-t5-l01" if idx < 3 else "cn-t5-l02",
                "section_id": "s1",
                "block_id": f"b{idx}",
                "selected_text": f"Span {idx}",
                "start_offset": idx,
                "end_offset": idx + 3,
                "color": "yellow" if idx % 2 == 0 else "green",
                "tags": ["midterm"],
                "note": "keep" if idx % 2 == 0 else "",
            },
        )

    p1, total1, cur1, more1 = repos.annotations.list_for_user_cursor(uid, sort="newest", limit=2)
    assert total1 == 5
    assert more1 is True and cur1 is not None
    p2, total2, cur2, more2 = repos.annotations.list_for_user_cursor(uid, sort="newest", limit=2, cursor=cur1)
    assert total2 is None
    assert more2 is True and cur2 is not None
    p3, _, cur3, more3 = repos.annotations.list_for_user_cursor(uid, sort="newest", limit=2, cursor=cur2)
    assert more3 is False and cur3 is None
    all_ids = [a["id"] for a in [*p1, *p2, *p3]]
    assert len(all_ids) == 5 and len(set(all_ids)) == 5

    for kwargs in (
        {"sort": "oldest"},
        {"lecture_id": "cn-t5-l01"},
        {"q": "Span"},
        {"color": "yellow"},
        {"tag": "midterm"},
        {"collection_id": "col_fake"},
        {"status": "anchored"},
        {"has_note": True},
    ):
        with pytest.raises(ValueError, match="does not match"):
            repos.annotations.list_for_user_cursor(uid, cursor=cur1, **kwargs)

    with pytest.raises(ValueError, match="does not match"):
        repos.annotations.list_for_user_cursor(other_uid, sort="newest", cursor=cur1)


def test_mongo_orphan_quota_reconciliation_and_rollback_cas_guard(mongo_db):
    """
    Real MongoDB integration tests for:
    - Phase 5: sync_annotation_quotas reconciles stale orphan quota docs (with no
      remaining annotations/collections) back to 0 without disturbing valid users.
    - Phase 3: rollback_html_package_version(..., expected_revision=...) fails closed
      when a concurrent publish advances revision.
    """
    from scripts.sync_annotation_quotas import sync_annotation_quotas

    repos = build_mongo_repositories(mongo_db)
    valid_uid = f"sync_valid_{uuid.uuid4().hex[:8]}"
    orphan_uid = f"sync_orphan_{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now(timezone.utc).isoformat()

    repos.annotations.create(
        valid_uid,
        {
            "lecture_id": "cn-t5-l01",
            "section_id": "s1",
            "block_id": "b1",
            "selected_text": "Valid highlight",
            "start_offset": 0,
            "end_offset": 5,
        },
    )

    # Deliberately insert stale orphan quota documents with positive counts
    mongo_db[Collections.ANNOTATION_QUOTAS].insert_many(
        [
            {
                "_id": f"user:{orphan_uid}",
                "kind": "user",
                "user_id": orphan_uid,
                "annotations_count": 12,
                "collections_count": 3,
                "updated_at": now_iso,
            },
            {
                "_id": f"lec:{orphan_uid}:cn-t5-l02",
                "kind": "lecture",
                "user_id": orphan_uid,
                "lecture_id": "cn-t5-l02",
                "annotations_count": 7,
                "updated_at": now_iso,
            },
        ]
    )

    dry = sync_annotation_quotas(mongo_db, confirm=False)
    assert dry["dry_run"] is True
    assert dry["stale_user_docs_reconciled"] >= 1
    assert dry["stale_lecture_docs_reconciled"] >= 1
    # Dry-run must not mutate
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{orphan_uid}"})["annotations_count"] == 12

    applied = sync_annotation_quotas(mongo_db, confirm=True)
    assert applied["dry_run"] is False
    assert applied["stale_user_docs_reconciled"] >= 1
    assert applied["stale_lecture_docs_reconciled"] >= 1

    reconciled_u = mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{orphan_uid}"})
    assert reconciled_u["annotations_count"] == 0
    assert reconciled_u["collections_count"] == 0
    reconciled_l = mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"lec:{orphan_uid}:cn-t5-l02"})
    assert reconciled_l["annotations_count"] == 0

    # Valid user's counter remains untouched at 1
    assert mongo_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{valid_uid}"})["annotations_count"] == 1

    # CAS expected_revision guard on rollback_html_package_version
    note_id = f"cas-rb-{uuid.uuid4().hex[:8]}"
    for ver in (1, 2):
        repos.notes.publish_html_package_version(
            note_id,
            term="Term 5",
            term_number=5,
            subject_code="CN",
            topic_title="CAS Rollback Guard",
            version_entry={
                "version": ver,
                "checksum": f"chk_{ver}_{'c' * 56}",
                "storage_prefix": f"lectures/{note_id}/versions/{ver}",
                "entry_file": "index.html",
                "bridge_protocol_version": 1,
                "status": "published",
                "created_at": now_iso,
                "created_by": "ci",
            },
            now_iso=now_iso,
            actor="ci",
        )
    cur_doc = repos.notes.get_by_id(note_id)
    rev = int(cur_doc["html_package"]["revision"])
    with pytest.raises(RuntimeError, match="Concurrent modification detected"):
        repos.notes.rollback_html_package_version(
            note_id, 1, actor="ci", now_iso=now_iso, expected_revision=rev - 1
        )
    ok_rb = repos.notes.rollback_html_package_version(
        note_id, 1, actor="ci", now_iso=now_iso, expected_revision=rev
    )
    assert ok_rb["html_package"]["current_version"] == 1
    assert ok_rb["html_package"]["revision"] == rev + 1


def test_mongo_annotation_pagination_explain_total_skip_and_concurrency(mongo_db):
    """
    Real MongoDB Phase 6 test:
    - total is returned on page 1, skipped (None) on cursor page 2, and returned with include_total=True.
    - explain("executionStats") uses IXSCAN without COLLSCAN or in-memory SORT across common filters.
    - Cursor pagination remains stable (no duplicates or skips) under concurrent inserts and deletes.
    """
    from pymongo import ASCENDING, DESCENDING

    repos = build_mongo_repositories(mongo_db)
    uid = f"perf_u_{uuid.uuid4().hex[:8]}"
    col = repos.annotations.create_collection(uid, "Perf Collection")

    # Seed 8 annotations for uid and 10 noise annotations for another user
    for i in range(8):
        repos.annotations.create(
            uid,
            {
                "lecture_id": "cn-t5-l01" if i < 5 else "cn-t5-l02",
                "section_id": "s1",
                "block_id": f"b{i}",
                "selected_text": f"Routing algorithm {i}",
                "start_offset": i,
                "end_offset": i + 5,
                "color": "yellow" if i % 2 == 0 else "blue",
                "tags": ["midterm"],
                "collection_id": col["id"] if i % 2 == 0 else None,
            },
        )
    for j in range(10):
        repos.annotations.create(
            f"noise_{uuid.uuid4().hex[:6]}",
            {
                "lecture_id": "cn-t5-l01",
                "section_id": "s1",
                "block_id": f"n{j}",
                "selected_text": f"Noise {j}",
                "start_offset": 0,
                "end_offset": 5,
            },
        )

    # 1. Total is computed on page 1, skipped on cursor page 2, and computed when include_total=True
    p1, t1, c1, m1 = repos.annotations.list_for_user_cursor(uid, sort="newest", limit=3)
    assert t1 == 8 and m1 is True and c1 is not None
    p2, t2, c2, m2 = repos.annotations.list_for_user_cursor(uid, sort="newest", limit=3, cursor=c1)
    assert t2 is None and m2 is True and c2 is not None
    p2_with_total, t2_inc, _, _ = repos.annotations.list_for_user_cursor(
        uid, sort="newest", limit=3, cursor=c1, include_total=True
    )
    assert t2_inc == 8
    assert [a["id"] for a in p2] == [a["id"] for a in p2_with_total]

    # 2. explain("executionStats") verifies IXSCAN and zero in-memory SORT across filter/sort patterns
    def _stages(node):
        out = [node["stage"]] if "stage" in node else []
        if "queryPlan" in node:
            out.extend(_stages(node["queryPlan"]))
        if "inputStage" in node:
            out.extend(_stages(node["inputStage"]))
        for sub in node.get("inputStages", []):
            out.extend(_stages(sub))
        return out

    queries_and_sorts = [
        ({"user_id": uid}, [("created_at", DESCENDING), ("_id", DESCENDING)]),
        ({"user_id": uid, "lecture_id": "cn-t5-l01"}, [("created_at", ASCENDING), ("_id", ASCENDING)]),
        ({"user_id": uid, "collection_id": col["id"]}, [("created_at", DESCENDING), ("_id", DESCENDING)]),
        ({"user_id": uid, "color": "yellow"}, [("created_at", DESCENDING), ("_id", DESCENDING)]),
        ({"user_id": uid, "tags": "midterm"}, [("created_at", DESCENDING), ("_id", DESCENDING)]),
        ({"user_id": uid, "status": "anchored"}, [("created_at", DESCENDING), ("_id", DESCENDING)]),
        (
            {
                "user_id": uid,
                "$and": [{"$or": [{"selected_text": {"$regex": "Routing", "$options": "i"}}, {"note": {"$regex": "Routing", "$options": "i"}}]}],
            },
            [("created_at", DESCENDING), ("_id", DESCENDING)],
        ),
    ]
    for q_filter, q_sort in queries_and_sorts:
        exp = mongo_db.command(
            "explain",
            {
                "find": Collections.ANNOTATIONS,
                "filter": q_filter,
                "sort": dict(q_sort),
                "limit": 4,
            },
            verbosity="executionStats",
        )
        wp = exp["queryPlanner"]["winningPlan"]
        names = _stages(wp)
        assert "COLLSCAN" not in names, f"Unexpected COLLSCAN for {q_filter}: {wp}"
        assert "SORT" not in names, f"Unexpected in-memory SORT for {q_filter}: {wp}"
        assert "IXSCAN" in names, f"Expected IXSCAN for {q_filter}: {wp}"
        exec_stats = exp.get("executionStats", {})
        if "$and" not in q_filter and "totalDocsExamined" in exec_stats:
            # Equality+sort queries must examine only matching docs for uid, never the 10 noise docs
            assert exec_stats["totalDocsExamined"] <= 8

    # 3. Cursor stability under concurrent insert (newer item) and delete (tail of page 1)
    page1, _, cursor_1, _ = repos.annotations.list_for_user_cursor(uid, sort="newest", limit=3)
    p1_ids = [a["id"] for a in page1]
    # Insert a newer annotation while client holds cursor_1
    newest_inserted = repos.annotations.create(
        uid,
        {
            "lecture_id": "cn-t5-l01",
            "section_id": "s1",
            "block_id": "b-new",
            "selected_text": "Inserted mid-pagination",
            "start_offset": 0,
            "end_offset": 5,
        },
    )
    # Delete the last item of page1 before fetching page 2
    assert repos.annotations.delete(p1_ids[-1], uid) is True

    page2, _, cursor_2, has_more_2 = repos.annotations.list_for_user_cursor(uid, sort="newest", limit=3, cursor=cursor_1)
    assert has_more_2 is True and cursor_2 is not None
    page3, _, _, has_more_3 = repos.annotations.list_for_user_cursor(uid, sort="newest", limit=3, cursor=cursor_2)
    assert has_more_3 is False

    seen_after_cursor = [a["id"] for a in [*page2, *page3]]
    assert newest_inserted["id"] not in seen_after_cursor
    assert set(p1_ids).isdisjoint(set(seen_after_cursor))
    assert len(seen_after_cursor) == 5 and len(set(seen_after_cursor)) == 5


def test_mongo_concurrent_publish_previous_version_and_first_activation_rollback(mongo_db, monkeypatch):
    """
    Real MongoDB integration test for Pass 3 Sections 1 & 2:
    - When a concurrent publisher activates v3 between Publisher A's initial read (v2)
      and Publisher A's winning CAS for v4, return_transition=True reports previous_version=3.
    - Compensating rollback restores v3 (not v2), and refuses if a third publisher advances revision.
    - First HTML-package activation rollback restores legacy_json or demotes brand-new notes to draft.
    """
    repos = build_mongo_repositories(mongo_db)
    note_id = f"race-prev-{uuid.uuid4().hex[:8]}"
    now_iso = datetime.now(timezone.utc).isoformat()

    def _entry(ver: int) -> dict:
        return {
            "version": ver,
            "checksum": f"chk_{ver}_{'d' * 56}",
            "storage_prefix": f"lectures/{note_id}/versions/{ver}",
            "entry_file": "index.html",
            "bridge_protocol_version": 1,
            "status": "published",
            "created_at": now_iso,
            "created_by": f"pub-v{ver}",
        }

    # 1. Start with v1, then v2 active
    for ver in (1, 2):
        repos.notes.publish_html_package_version(
            note_id,
            term="Term 5",
            term_number=5,
            subject_code="CN",
            topic_title="Race Prev Version",
            version_entry=_entry(ver),
            now_iso=now_iso,
            actor="setup",
        )

    # 2. Inject Publisher B activating v3 right before Publisher A's first CAS attempt for v4
    orig_find_one_and_update = repos.notes._col.find_one_and_update
    injected = {"done": False}
    other_repo = build_mongo_repositories(mongo_db)

    def _race_once(*args, **kwargs):
        if not injected["done"]:
            injected["done"] = True
            other_repo.notes.publish_html_package_version(
                note_id,
                term="Term 5",
                term_number=5,
                subject_code="CN",
                topic_title="Race Prev Version",
                version_entry=_entry(3),
                now_iso=now_iso,
                actor="publisher-b",
            )
        return orig_find_one_and_update(*args, **kwargs)

    monkeypatch.setattr(repos.notes._col, "find_one_and_update", _race_once)
    saved_v4, transition = repos.notes.publish_html_package_version(
        note_id,
        term="Term 5",
        term_number=5,
        subject_code="CN",
        topic_title="Race Prev Version",
        version_entry=_entry(4),
        now_iso=now_iso,
        actor="publisher-a",
        return_transition=True,
    )
    monkeypatch.setattr(repos.notes._col, "find_one_and_update", orig_find_one_and_update)

    assert injected["done"] is True
    assert saved_v4["html_package"]["current_version"] == 4
    assert transition["previous_version"] == 3
    act_rev = int(saved_v4["html_package"]["revision"])

    # 3. Rollback restores v3 (not stale v2)
    rb_doc = repos.notes.rollback_html_package_version(
        note_id,
        int(transition["previous_version"]),
        actor="smoke-rb",
        now_iso=now_iso,
        expected_revision=act_rev,
    )
    assert rb_doc["html_package"]["current_version"] == 3

    # 4. Third publisher changes revision -> CAS rollback using stale revision is refused
    with pytest.raises(RuntimeError, match="Concurrent modification detected"):
        repos.notes.rollback_html_package_version(
            note_id, 2, actor="stale-rb", now_iso=now_iso, expected_revision=act_rev
        )

    # 5. First HTML-package activation rollback (legacy_json restore + brand-new draft demotion + CAS refusal)
    leg_id = f"first-leg-{uuid.uuid4().hex[:8]}"
    repos.notes.create(
        {
            "note_id": leg_id,
            "schema_version": 1,
            "term": "Term 5",
            "term_number": 5,
            "subject_code": "CN",
            "topic_title": "Legacy Mongo Note",
            "summary": "Keep legacy summary",
            "sections": [{"section_id": "s1", "heading": "H1", "body": "B1"}],
            "approval_status": "approved",
            "content_format": "legacy_json",
        }
    )
    leg_saved, leg_trans = repos.notes.publish_html_package_version(
        leg_id,
        term="Term 5",
        term_number=5,
        subject_code="CN",
        topic_title="Legacy Mongo Note",
        version_entry={**_entry(1), "storage_prefix": f"lectures/{leg_id}/versions/1"},
        now_iso=now_iso,
        actor="pub",
        return_transition=True,
    )
    assert leg_trans["note_existed"] is True and leg_trans["had_html_package"] is False
    leg_restored = repos.notes.deactivate_first_html_package(
        leg_id,
        expected_revision=int(leg_saved["html_package"]["revision"]),
        previous_content_format=leg_trans["previous_content_format"],
        previous_schema_version=leg_trans["previous_schema_version"],
        note_existed=leg_trans["note_existed"],
        actor="rb",
        now_iso=now_iso,
    )
    assert leg_restored["content_format"] == "legacy_json"
    assert "html_package" not in leg_restored
    assert leg_restored["summary"] == "Keep legacy summary"

    brand_id = f"first-new-{uuid.uuid4().hex[:8]}"
    new_saved, new_trans = repos.notes.publish_html_package_version(
        brand_id,
        term="Term 5",
        term_number=5,
        subject_code="CN",
        topic_title="Brand New Mongo Note",
        version_entry={**_entry(1), "storage_prefix": f"lectures/{brand_id}/versions/1"},
        now_iso=now_iso,
        actor="pub",
        return_transition=True,
    )
    assert new_trans["note_existed"] is False
    # Concurrent v2 blocks first-activation deactivation
    repos.notes.publish_html_package_version(
        brand_id,
        term="Term 5",
        term_number=5,
        subject_code="CN",
        topic_title="Brand New Mongo Note",
        version_entry={**_entry(2), "storage_prefix": f"lectures/{brand_id}/versions/2"},
        now_iso=now_iso,
        actor="other",
    )
    with pytest.raises(RuntimeError, match="Concurrent modification detected"):
        repos.notes.deactivate_first_html_package(
            brand_id,
            expected_revision=int(new_saved["html_package"]["revision"]),
            previous_content_format=None,
            previous_schema_version=None,
            note_existed=False,
            actor="rb",
            now_iso=now_iso,
        )


def test_mongo_refresh_grace_multihop_replay_and_notification_batch(mongo_db):
    """Verifies real MongoDB consume_refresh_session grace/replay, winner preservation, and create_many."""
    repos = build_mongo_repositories(mongo_db)
    u = repos.users.upsert_on_login(
        sub=f"mhop_{uuid.uuid4().hex[:8]}",
        email=f"mhop_{uuid.uuid4().hex[:6]}.25bcs10@sst.scaler.com",
        display_name="Multihop User",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    uid = u["user_id"]
    exp = datetime.now(timezone.utc) + timedelta(days=7)

    # 1. rotate_session concurrent miss never revokes winner
    repos.users.create_session(uid, "mhop_r0", exp)
    assert repos.users.rotate_session("mhop_r0", "mhop_r1", exp) is True
    assert repos.users.rotate_session("mhop_r0", "mhop_r_loser", exp) is False
    assert repos.users.get_active_session("mhop_r1") is not None

    # 2. Grace window accepts previous token, then multi-hop replay revokes entire session
    out1, _ = repos.users.consume_refresh_session("mhop_r1", "mhop_r2", exp, grace_seconds=10)
    assert out1 == "rotated"
    out_grace, _ = repos.users.consume_refresh_session("mhop_r1", "mhop_r_unused", exp, grace_seconds=10)
    assert out_grace == "grace"
    out2, _ = repos.users.consume_refresh_session("mhop_r2", "mhop_r3", exp, grace_seconds=10)
    assert out2 == "rotated"
    out_replay, _ = repos.users.consume_refresh_session("mhop_r0", "mhop_evil", exp, grace_seconds=10)
    assert out_replay == "reused"
    assert repos.users.get_active_session("mhop_r3") is None

    # 3. notifications.create_many batch insert and read ordering
    repos.notifications.create_many([
        {"user_id": uid, "notif_type": "system", "title": "Batch A", "message": "Msg A"},
        {"user_id": uid, "notif_type": "system", "title": "Batch B", "message": "Msg B"},
    ])
    items, unread = repos.notifications.list_for_user(uid, limit=10)
    assert unread == 2
    assert {i["title"] for i in items} == {"Batch A", "Batch B"}


def test_mongo_refresh_token_family_quiz_revision_and_encrypted_backup_restore(mongo_db, tmp_path):
    """
    Live MongoDB 7 integration verification for Track A:
    - P1.1 durable refresh-token family (>20 hops, concurrent grace, 1-hop grace, replay detection, purge, delete_cascade).
    - Quiz attempt monotonic revision & 409 optimistic concurrency conflict.
    - Encrypted bson_extended_json_enc_v2 backup, staged atomic renameCollection restore, and reconciliation.
    """
    import base64
    from scripts.backup_restore import backup_database, restore_database

    repos = build_mongo_repositories(mongo_db)
    now = datetime.now(timezone.utc)
    prefix = f"p1_int_{uuid.uuid4().hex[:6]}"
    batch = {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8}

    u = repos.users.upsert_on_login(
        sub=f"{prefix}_sub",
        email=f"{prefix}.25bcs10@sst.scaler.com",
        display_name="Mongo P11 User",
        avatar_url=None,
        batch_info=batch,
        is_special=False,
    )
    uid = u["user_id"]

    # 1. >20 rotations + concurrent grace + ancestor replay detection against real MongoDB 7 transactions
    repos.users.create_session(uid, f"{prefix}_t0", now + timedelta(days=7))
    cur = f"{prefix}_t0"
    for i in range(1, 23):
        nxt = f"{prefix}_t{i}"
        out, doc = repos.users.consume_refresh_session(cur, nxt, now + timedelta(days=7), grace_seconds=10)
        assert out == "rotated" and doc["rotation_count"] == i
        cur = nxt

    barrier = threading.Barrier(2)

    def _conc(idx: int):
        barrier.wait()
        return repos.users.consume_refresh_session(cur, f"{prefix}_conc_{idx}", now + timedelta(days=7), grace_seconds=10)

    with ThreadPoolExecutor(max_workers=2) as pool:
        c_res = list(pool.map(_conc, [1, 2]))
    assert sorted(r[0] for r in c_res) == ["grace", "rotated"]
    winner = next(r[1]["refresh_token_hash"] for r in c_res if r[0] == "rotated")

    # Oldest ancestor t0 (>20 hops ago) triggers replay detection and revokes winner
    assert repos.users.consume_refresh_session(f"{prefix}_t0", "evil", now + timedelta(days=7)) == ("reused", None)
    assert repos.users.get_active_session(winner) is None

    # 2. Quiz revision CAS
    saved1 = repos.quizzes.save_attempt(uid, "int-quiz-note", {"score": 1}, expected_revision=0)
    assert saved1["revision"] == 1
    saved2 = repos.quizzes.save_attempt(uid, "int-quiz-note", {"score": 2}, expected_revision=1)
    assert saved2["revision"] == 2
    with pytest.raises(RuntimeError, match="revision conflict"):
        repos.quizzes.save_attempt(uid, "int-quiz-note", {"score": 3}, expected_revision=1)

    # 3. Encrypted v2 backup + staged atomic renameCollection restore into isolated db
    enc_key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    bkp_dir = tmp_path / "mongo_enc_bkp"
    backup_database(
        mongo_db,
        bkp_dir,
        collections=[Collections.USERS, Collections.QUIZ_ATTEMPTS],
        encryption_key=enc_key,
    )
    restore_db_name = f"sst_ci_restore_{uuid.uuid4().hex[:8]}"
    restore_db = mongo_db.client[restore_db_name]
    try:
        res = restore_database(
            restore_db,
            bkp_dir,
            confirm=True,
            expected_db_name=restore_db_name,
            encryption_key=enc_key,
        )
        assert res["staged_atomic"] is True
        assert res["restored"][Collections.USERS] >= 1
        assert res["restored"][Collections.QUIZ_ATTEMPTS] >= 1
    finally:
        mongo_db.client.drop_database(restore_db_name)

    # 4. delete_cascade cleans sessions & refresh_token_history
    repos.users.delete_cascade(uid, u.get("_id"))
    assert mongo_db[Collections.SESSIONS].count_documents({"user_id": uid}) == 0
    assert mongo_db[Collections.REFRESH_TOKEN_HISTORY].count_documents({"user_id": uid}) == 0


def test_mongo_encrypted_backup_verify_staged_restore_and_reconciliation(mongo_db, tmp_path):
    """Full real-MongoDB encrypted backup -> verify -> staged restore -> reconciliation drill."""
    import base64
    import os
    from scripts.backup_restore import backup_database, restore_database, verify_backup

    repos = build_mongo_repositories(mongo_db)
    now = datetime.now(timezone.utc)
    u = repos.users.upsert_on_login(
        sub=f"bkp_rec_{uuid.uuid4().hex[:8]}",
        email="bkprec.25bcs200@sst.scaler.com",
        display_name="Backup Rec User",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    uid = u["user_id"]
    note_id = f"bkp-note-{uuid.uuid4().hex[:6]}"
    repos.notes.create(
        {
            "schema_version": 1,
            "note_id": note_id,
            "term": "Term 1",
            "term_number": 1,
            "subject_code": "CS",
            "topic_title": "Backup Restore Note",
            "summary": "Encrypted restore verification",
            "sections": [],
            "approval_status": "approved",
            "last_updated": now.isoformat(),
        }
    )
    comment = repos.comments.create(note_id, uid, "Drift score test", None, "published", [])
    mongo_db[Collections.COMMENTS].update_one(
        {"_id": comment["_id"]}, {"$set": {"upvoted_by": [uid], "downvoted_by": [], "score": 99}}
    )
    mongo_db[Collections.ANNOTATION_QUOTAS].update_one(
        {"_id": f"user:{uid}"},
        {"$set": {"kind": "user", "user_id": uid, "annotations_count": 42, "collections_count": 7}},
        upsert=True,
    )
    mongo_db[Collections.SESSIONS].insert_one(
        {
            "user_id": "deleted_ghost_user",
            "refresh_token_hash": f"orphan_{uuid.uuid4().hex}",
            "expires_at": now + timedelta(days=5),
            "absolute_expires_at": now + timedelta(days=30),
        }
    )

    enc_key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    bkp_dir = tmp_path / "full_mongo_enc_bkp"
    backup_database(mongo_db, bkp_dir, encryption_key=enc_key)
    verified = verify_backup(bkp_dir, encryption_key=enc_key)
    assert verified["verified"] is True

    restore_db_name = f"sst_ci_full_restore_{uuid.uuid4().hex[:8]}"
    restore_db = mongo_db.client[restore_db_name]
    try:
        res = restore_database(
            restore_db,
            bkp_dir,
            confirm=True,
            expected_db_name=restore_db_name,
            encryption_key=enc_key,
            ensure_indexes=True,
            reconcile=True,
        )
        assert res["staged_atomic"] is True
        assert res["indexes_applied"] is True
        rec = res["reconciliation"]
        assert rec["comment_scores_reconciled"] >= 1
        assert rec["annotation_quotas_reconciled"] >= 1
        assert rec["orphan_sessions_removed"] >= 1
        assert restore_db[Collections.COMMENTS].find_one({"_id": comment["_id"]})["score"] == 1
        assert restore_db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{uid}"})["annotations_count"] == 0
        assert restore_db[Collections.NOTES].find_one({"note_id": note_id}) is not None
        assert "note_id_1" in restore_db[Collections.NOTES].index_information()
    finally:
        mongo_db.client.drop_database(restore_db_name)











