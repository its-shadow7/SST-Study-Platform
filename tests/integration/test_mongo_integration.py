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
        list(pool.map(_vote_worker, [(u["user_id"], act) for u, act in zip(registered, actions)]))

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





