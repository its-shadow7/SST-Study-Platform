"""Regression tests for pending account deletion recovery, anonymization, and CSRF revocation."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from api.core.config import settings
from api.core.in_memory_store import InMemoryStore
from api.core import security
from api.repositories.memory import build_in_memory_repositories
from api.repositories.mongo.users import _MongoUsersRepo
from scripts.recover_pending_deletions import recover_pending_deletions

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_recover_pending_deletions_dry_run_idempotency_partial_failure_and_no_pii(capsys):
    store = InMemoryStore()
    repos = build_in_memory_repositories(store)

    u1 = repos.users.upsert_on_login(
        "rec_sub_1",
        "alice.secret.25bcs101@sst.scaler.com",
        "Alice Secret Name",
        None,
        {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        False,
    )
    u2 = repos.users.upsert_on_login(
        "rec_sub_2",
        "bob.secret.25bcs102@sst.scaler.com",
        "Bob Secret Name",
        None,
        {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        False,
    )
    u3 = repos.users.upsert_on_login(
        "rec_sub_3",
        "charlie.secret.25bcs103@sst.scaler.com",
        "Charlie Secret Name",
        None,
        {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        False,
    )

    for idx, u in enumerate((u1, u2, u3), start=1):
        store.users[u["user_id"]]["status"] = "deletion_pending"
        store.users[u["user_id"]]["deletion_started_at"] = f"2026-12-01T0{idx}:00:00+00:00"

    # 1. Dry-run makes zero mutations and leaks zero PII
    dry_summary = recover_pending_deletions(repos, confirm=False, limit=10)
    assert dry_summary["dry_run"] is True
    assert dry_summary["found"] == 3
    assert dry_summary["recovered"] == 0
    assert dry_summary["failed"] == 0
    assert dry_summary["backlog_may_remain"] is False
    assert all(u["user_id"] in store.users for u in (u1, u2, u3))

    out_dry = capsys.readouterr().out
    assert "alice.secret" not in out_dry
    assert "Alice Secret Name" not in out_dry

    # 2. Partial failure isolates failing account and recovers the remaining accounts
    real_delete = repos.users.delete_cascade

    def _flaky_delete(user_id: str, raw_id=None):
        if user_id == u2["user_id"]:
            raise RuntimeError("transient_mongo_write_error")
        return real_delete(user_id, raw_id=raw_id)

    repos.users.delete_cascade = _flaky_delete  # type: ignore[method-assign]
    partial = recover_pending_deletions(repos, confirm=True, limit=3)
    captured = capsys.readouterr()
    assert partial["found"] == 3
    assert partial["recovered"] == 2
    assert partial["failed"] == 1
    assert partial["backlog_may_remain"] is True
    assert u1["user_id"] not in store.users
    assert u3["user_id"] not in store.users
    assert u2["user_id"] in store.users
    assert "Backlog may remain" in captured.err
    assert "bob.secret" not in captured.err
    assert "Bob Secret Name" not in captured.err

    # 3. Retry after transient error is idempotent and clears remaining pending account
    repos.users.delete_cascade = real_delete  # type: ignore[method-assign]
    retry = recover_pending_deletions(repos, confirm=True, limit=10)
    assert retry["found"] == 1
    assert retry["recovered"] == 1
    assert retry["failed"] == 0
    assert u2["user_id"] not in store.users

    # 4. Third run is a clean idempotent no-op
    noop = recover_pending_deletions(repos, confirm=True, limit=10)
    assert noop["found"] == 0 and noop["recovered"] == 0 and noop["failed"] == 0


def test_deletion_preserves_started_at_scrubs_moderation_fields_and_revokes_csrf(monkeypatch):
    store = InMemoryStore()
    repos = build_in_memory_repositories(store)

    author = repos.users.upsert_on_login(
        "anon_sub_1",
        "delauthor.25bcs104@sst.scaler.com",
        "Delete Author",
        None,
        {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        False,
    )
    replier = repos.users.upsert_on_login(
        "replier_sub_1",
        "replier.25bcs105@sst.scaler.com",
        "Replier",
        None,
        {"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        False,
    )

    # Set original deletion_started_at and verify retry does not overwrite it
    original_ts = "2026-11-15T01:02:03+00:00"
    store.users[author["user_id"]]["status"] = "deletion_pending"
    store.users[author["user_id"]]["deletion_started_at"] = original_ts

    # Create a reported parent comment with an active reply
    parent = store.add_comment("cn-t5-l01", author["user_id"], "Flagged parent", status="reported")
    parent["reported_by"] = [replier["user_id"]]
    parent["report_history"] = [{"user_id": replier["user_id"], "reason": "Spam", "reported_at": original_ts}]
    parent["moderation_reasons"] = ["Spam"]
    store.add_comment("cn-t5-l01", replier["user_id"], "Child reply", parent_id=parent["id"], status="published")

    # Seed two in-memory CSRF tokens for the author
    security._csrf_store.clear()
    tok1 = security.generate_csrf_token("anon_sub_1")
    tok2 = security.generate_csrf_token("anon_sub_1")
    other_tok = security.generate_csrf_token("replier_sub_1")

    # Simulate partial failure right after Phase 1? Verify preservation directly via Mongo mock too:
    store.delete_user(author["user_id"])

    # CSRF tokens for deleted user are revoked, unrelated user's token stays valid
    assert tok1 not in security._csrf_store
    assert tok2 not in security._csrf_store
    assert other_tok in security._csrf_store

    # Parent comment stub is anonymized and removed from moderation queue
    stub = store.comments[parent["id"]]
    assert stub["user_id"] == "[deleted]"
    assert stub["content"] == "[Deleted]"
    assert stub["reported_by"] == []
    assert stub["report_history"] == []
    assert stub["moderation_reasons"] == []
    assert stub["status"] == "published"
    assert store.get_moderation_queue() == []

    # Verify MongoDB _MongoUsersRepo.delete_cascade preserves existing deletion_started_at
    fake_users_col = MagicMock()
    fake_users_col.find_one.side_effect = [
        {"_id": "u_m1", "deletion_started_at": original_ts, "google_sub_id": "sub_m1"},
        {"_id": "u_m1", "deletion_authored_comment_ids": [], "google_sub_id": "sub_m1"},
    ]
    fake_empty_col = MagicMock()
    fake_empty_col.find.return_value = []
    fake_db = MagicMock()
    fake_db.__getitem__.side_effect = lambda name: fake_users_col if name == "users" else fake_empty_col

    repo = _MongoUsersRepo(fake_db)
    repo.delete_cascade("u_m1")
    tombstone_call_args = fake_users_col.update_one.call_args[0][1]
    assert "deletion_started_at" not in tombstone_call_args["$set"]


def test_recover_pending_deletions_cli_limits_and_missing_mongo():
    # Rejects out-of-range limit
    bad_limit = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "recover_pending_deletions.py"), "--limit", "501"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert bad_limit.returncode != 0

    zero_limit = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "recover_pending_deletions.py"), "--limit", "0"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert zero_limit.returncode != 0

    # Refuses missing MONGODB_URI cleanly without falling back to memory
    import os

    env = dict(os.environ)
    env["MONGODB_URI"] = " "
    no_mongo = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "recover_pending_deletions.py")],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert no_mongo.returncode == 1
    assert "MONGODB_URI" in no_mongo.stderr
    assert settings.MONGODB_DB_NAME  # sanity import check
