"""Tests for scripts/backup_restore.py and structured logging redaction."""
import base64
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import subprocess
import sys

from bson import ObjectId
import pytest

from api.core.collections import Collections
from api.core.config import settings
from api.core.logging_config import SensitiveDataFilter, redact_sensitive_text
from scripts.backup_restore import (
    DEFAULT_COLLECTIONS,
    FORMAT_ENCRYPTED_V2,
    backup_database,
    reconcile_restored_database,
    restore_database,
    verify_backup,
)


class _FakeCollection:
    def __init__(self, initial=None):
        self.docs = list(initial or [])
        self.indexes = []

    def find_one(self, query=None, projection=None):
        if not query:
            return dict(self.docs[0]) if self.docs else None
        for d in self.docs:
            if all(d.get(k) == v for k, v in query.items()):
                return dict(d)
        return None

    def find(self, _query=None):
        return list(self.docs)

    def delete_one(self, query):
        for i, d in enumerate(self.docs):
            if all(d.get(k) == v for k, v in query.items()):
                self.docs.pop(i)
                return

    def delete_many(self, _query=None):
        self.docs.clear()

    def insert_many(self, docs):
        self.docs.extend(docs)

    def insert_one(self, doc):
        self.docs.append(doc)

    def replace_one(self, flt, doc, upsert=False):
        for idx, existing in enumerate(self.docs):
            if existing.get("_id") == flt.get("_id"):
                self.docs[idx] = doc
                return
        if upsert:
            self.docs.append(doc)

    def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))

    def index_information(self):
        return {"_id_": {"key": [("_id", 1)]}}


class _FakeDB:
    def __init__(self, collections_data, name="sst_study_test"):
        self.name = name
        self._cols = {k: _FakeCollection(v) for k, v in collections_data.items()}

    def __getitem__(self, name):
        if name not in self._cols:
            self._cols[name] = _FakeCollection()
        return self._cols[name]


def test_backup_verify_and_restore_roundtrip_and_safety_guards(tmp_path: Path):
    oid = ObjectId()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)
    source_db = _FakeDB(
        {
            "notes": [
                {"_id": oid, "note_id": "aml-l1", "title": "AML Lecture 1", "created_at": now}
            ],
            "users": [
                {"_id": ObjectId(), "email": "student@sst.scaler.com", "role": "student"}
            ],
        },
        name="sst_study_source",
    )

    backup_dir = tmp_path / "backup_001"
    manifest = backup_database(
        source_db, backup_dir, collections=["notes", "users"], allow_plaintext=True
    )
    assert manifest["collections"]["notes"]["count"] == 1
    assert manifest["collections"]["users"]["count"] == 1
    assert "_id_" in manifest["collections"]["notes"]["indexes"]

    verified = verify_backup(backup_dir)
    assert verified["verified"] is True
    assert verified["collections"] == {"notes": 1, "users": 1}

    # Refuses without --confirm or matching target_db or on non-empty DB without allow_non_empty
    non_empty_target = _FakeDB({"notes": [{"note_id": "stale"}], "users": []}, name="sst_study_restore_test")
    with pytest.raises(ValueError, match="--confirm"):
        restore_database(non_empty_target, backup_dir, confirm=False)
    with pytest.raises(ValueError, match="Target database mismatch"):
        restore_database(non_empty_target, backup_dir, confirm=True, expected_db_name="other_db")
    with pytest.raises(ValueError, match="Target database is not empty"):
        restore_database(
            non_empty_target,
            backup_dir,
            confirm=True,
            expected_db_name="sst_study_restore_test",
            allow_non_empty=False,
        )

    # Empty disposable DB succeeds and recreates indexes
    empty_target = _FakeDB({"notes": [], "users": []}, name="sst_study_restore_test")
    res = restore_database(
        empty_target,
        backup_dir,
        drop_existing=True,
        confirm=True,
        expected_db_name="sst_study_restore_test",
    )
    assert res["restored"] == {"notes": 1, "users": 1}
    assert res["indexes_applied"] is True
    assert len(empty_target["notes"].indexes) >= 2
    assert empty_target["notes"].docs[0]["_id"] == oid
    assert empty_target["notes"].docs[0]["note_id"] == "aml-l1"

    # --no-drop merges via replace_one upsert without DuplicateKey crash
    merge_res = restore_database(
        empty_target,
        backup_dir,
        drop_existing=False,
        confirm=True,
        expected_db_name="sst_study_restore_test",
        allow_non_empty=True,
    )
    assert merge_res["restored"] == {"notes": 1, "users": 1}
    assert len(empty_target["notes"].docs) == 1


def test_verify_backup_detects_tampered_file(tmp_path: Path):
    source_db = _FakeDB({"notes": [{"note_id": "n1"}]})
    backup_dir = tmp_path / "backup_tamper"
    backup_database(source_db, backup_dir, collections=["notes"], allow_plaintext=True)

    notes_file = backup_dir / "notes.json"
    notes_file.write_text('[{"note_id": "tampered"}]', encoding="utf-8")

    with pytest.raises(ValueError, match="Checksum mismatch"):
        verify_backup(backup_dir)


def test_backup_restore_cli_runs_directly_without_pythonpath():
    proc = subprocess.run(
        [sys.executable, "scripts/backup_restore.py", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--target-db" in proc.stdout or "restore" in proc.stdout


def test_logging_redaction_filter_scrubs_secrets_and_json_and_capability_urls():
    raw = (
        "Authorization: Bearer abc123.def456.ghi789 "
        "Basic dXNlcjpzZWNyZXRwYXNz "
        "Signature=0123456789abcdef0123456789abcdef "
        "Cookie: access_token=tok111; refresh_token=tok222 "
        '{"csrf_token": "csrf333", "password": "pw@with:special"} '
        "X-Smoke-Secret: smoke444 X-Debug-Timing: timing555 "
        "GET https://content.example/c/eyJuIjoiYTEifQ.SIG789/lectures/l1/index.html "
        "GET https://content.example/c/capNoTrailingSlash123 "
        "uri=mongodb+srv://admin:Super@SecretPass@cluster0.mongodb.net/sst "
        "redis=rediss://:upstashSecretPass@us1.upstash.io:6379 "
        "openai=sk-proj-secret1234567890abcdef"
    )
    redacted = redact_sensitive_text(raw)
    for leaked in (
        "abc123.def456.ghi789",
        "dXNlcjpzZWNyZXRwYXNz",
        "0123456789abcdef0123456789abcdef",
        "tok111",
        "tok222",
        "csrf333",
        "pw@with:special",
        "smoke444",
        "timing555",
        "eyJuIjoiYTEifQ.SIG789",
        "capNoTrailingSlash123",
        "Super@SecretPass",
        "upstashSecretPass",
        "sk-proj-secret1234567890abcdef",
    ):
        assert leaked not in redacted
    assert "[REDACTED]" in redacted

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="token=%s",
        args=("secret_tok_123",),
        exc_info=None,
    )
    SensitiveDataFilter().filter(record)
    assert "secret_tok_123" not in record.getMessage()


def test_encrypted_v2_backup_tamper_guards_and_key_modes(tmp_path: Path, monkeypatch):
    assert Collections.REFRESH_TOKEN_HISTORY in DEFAULT_COLLECTIONS

    oid = ObjectId()
    now = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    source_db = _FakeDB(
        {
            Collections.USERS: [{"_id": oid, "email": "alice.25bcs1@sst.scaler.com", "status": "active"}],
            Collections.NOTES: [{"_id": ObjectId(), "note_id": "cn-t5-l01", "topic_title": "Secret Notes"}],
            Collections.SESSIONS: [{"_id": "s1", "user_id": str(oid), "expires_at": now + timedelta(days=7)}],
            Collections.REFRESH_TOKEN_HISTORY: [
                {"_id": "h1", "session_id": "s1", "user_id": str(oid), "expires_at": now + timedelta(days=30)}
            ],
        },
        name="sst_src",
    )

    # 1. Plaintext refused by default, and refused in production even with allow_plaintext=True
    with pytest.raises(ValueError, match="allow_plaintext"):
        backup_database(source_db, tmp_path / "refused_default", collections=["notes"])
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(ValueError, match="refused in production"):
        backup_database(source_db, tmp_path / "refused_prod", collections=["notes"], allow_plaintext=True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")

    # 2. 32B base64url key via key_file (plus POSIX 0o600 permission check)
    raw_key = os.urandom(32)
    b64_key = base64.urlsafe_b64encode(raw_key).rstrip(b"=").decode("ascii")
    key_file = tmp_path / "backup.key"
    key_file.write_text(b64_key, encoding="utf-8")

    # Simulate non-Windows permissive mode failure inside isolated monkeypatch context
    real_stat = os.stat
    with monkeypatch.context() as mp:
        mp.setattr(os, "name", "posix")
        mp.setattr(
            os,
            "stat",
            lambda p, *a, **kw: (
                os.stat_result((0o100644, 0, 0, 0, 0, 0, 32, 0, 0, 0))
                if Path(p) == key_file and kw.get("follow_symlinks", True)
                else real_stat(p, *a, **kw)
            ),
        )
        with pytest.raises(ValueError, match="0o600"):
            backup_database(source_db, tmp_path / "bad_perm", key_file=key_file)

    if os.name != "nt":
        os.chmod(key_file, 0o600)

    enc_dir = tmp_path / "enc_key_backup"
    manifest = backup_database(
        source_db,
        enc_dir,
        collections=[Collections.USERS, Collections.NOTES, Collections.SESSIONS, Collections.REFRESH_TOKEN_HISTORY],
        key_file=key_file,
    )
    assert manifest["format"] == FORMAT_ENCRYPTED_V2
    assert "manifest_hmac" in manifest
    # Encrypted ciphertext must NOT leak plaintext strings
    notes_cipher = (enc_dir / "notes.json.enc").read_bytes()
    assert b"Secret Notes" not in notes_cipher

    ver = verify_backup(enc_dir, encryption_key=b64_key)
    assert ver["verified"] is True
    assert ver["format"] == FORMAT_ENCRYPTED_V2
    assert ver["collections"] == {"users": 1, "notes": 1, "sessions": 1, "refresh_token_history": 1}

    # Wrong key fails HMAC check
    wrong_key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    with pytest.raises(ValueError, match="HMAC"):
        verify_backup(enc_dir, encryption_key=wrong_key)

    # Tampered manifest metadata fails HMAC check
    m_path = enc_dir / "manifest.json"
    orig_m_text = m_path.read_text(encoding="utf-8")
    tampered_m = json.loads(orig_m_text)
    tampered_m["source_db"] = "evil_db"
    m_path.write_text(json.dumps(tampered_m), encoding="utf-8")
    with pytest.raises(ValueError, match="HMAC"):
        verify_backup(enc_dir, encryption_key=b64_key)
    m_path.write_text(orig_m_text, encoding="utf-8")

    # Tampered ciphertext fails checksum/GCM check
    n_path = enc_dir / "notes.json.enc"
    orig_n_bytes = n_path.read_bytes()
    n_path.write_bytes(orig_n_bytes[:-1] + bytes([orig_n_bytes[-1] ^ 0xFF]))
    with pytest.raises(ValueError, match="Checksum mismatch"):
        verify_backup(enc_dir, encryption_key=b64_key)
    n_path.write_bytes(orig_n_bytes)

    # Swapping encrypted payload between collections fails checksum/AAD check
    u_path = enc_dir / "users.json.enc"
    u_bytes = u_path.read_bytes()
    n_path.write_bytes(u_bytes)
    with pytest.raises(ValueError):
        verify_backup(enc_dir, encryption_key=b64_key)
    n_path.write_bytes(orig_n_bytes)

    # 3. Dry-run and exclude_sessions on restore
    target_db = _FakeDB({}, name="sst_restore")
    dry = restore_database(
        target_db,
        enc_dir,
        expected_db_name="sst_restore",
        encryption_key=b64_key,
        dry_run=True,
        exclude_sessions=True,
    )
    assert dry["dry_run"] is True
    assert set(dry["would_restore"].keys()) == {"users", "notes"}
    assert target_db["notes"].docs == []

    # Production restore refused without allow_production=True
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(ValueError, match="allow_production"):
        restore_database(
            target_db,
            enc_dir,
            confirm=True,
            expected_db_name="sst_restore",
            encryption_key=b64_key,
        )
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")

    # Real encrypted restore excluding sessions succeeds
    restored = restore_database(
        target_db,
        enc_dir,
        confirm=True,
        expected_db_name="sst_restore",
        encryption_key=b64_key,
        exclude_sessions=True,
    )
    assert restored["restored"] == {"users": 1, "notes": 1}
    assert target_db[Collections.NOTES].docs[0]["note_id"] == "cn-t5-l01"
    assert target_db[Collections.SESSIONS].docs == []

    # 4. Scrypt passphrase backup + restore roundtrip
    pass_dir = tmp_path / "pass_backup"
    backup_database(source_db, pass_dir, collections=[Collections.NOTES], passphrase="correct-horse-battery-staple")
    pass_target = _FakeDB({}, name="sst_pass_target")
    pass_res = restore_database(
        pass_target,
        pass_dir,
        confirm=True,
        expected_db_name="sst_pass_target",
        passphrase="correct-horse-battery-staple",
    )
    assert pass_res["restored"] == {"notes": 1}
    with pytest.raises(ValueError, match="HMAC"):
        verify_backup(pass_dir, passphrase="wrong-passphrase")


def test_reconcile_restored_database_and_staged_rename(tmp_path: Path):
    now = datetime.now(timezone.utc)
    u_active = "u_active_1"
    # Build DB with drifted quotas, dangling collection_id, drifted comment score, and orphan/expired sessions
    db = _FakeDB(
        {
            Collections.USERS: [{"_id": u_active, "status": "active"}],
            Collections.ANNOTATIONS: [
                {"_id": "a1", "user_id": u_active, "lecture_id": "lec-1", "collection_id": "col_ok"},
                {"_id": "a2", "user_id": u_active, "lecture_id": "lec-1", "collection_id": "col_missing"},
            ],
            Collections.ANNOTATION_COLLECTIONS: [{"_id": "col_ok", "user_id": u_active, "name": "Keep"}],
            Collections.ANNOTATION_QUOTAS: [
                {"_id": f"user:{u_active}", "kind": "user", "user_id": u_active, "annotations_count": 99, "collections_count": 99},
                {"_id": f"lec:{u_active}:lec-ghost", "kind": "lecture", "user_id": u_active, "lecture_id": "lec-ghost", "annotations_count": 5},
            ],
            Collections.COMMENTS: [
                {"_id": "c1", "upvoted_by": ["u1", "u2"], "downvoted_by": ["u3"], "score": 999},
            ],
            Collections.SESSIONS: [
                {"_id": "s_ok", "user_id": u_active, "expires_at": now + timedelta(days=5)},
                {"_id": "s_orphan", "user_id": "u_deleted", "expires_at": now + timedelta(days=5)},
                {"_id": "s_exp", "user_id": u_active, "expires_at": now - timedelta(seconds=10)},
            ],
            Collections.REFRESH_TOKEN_HISTORY: [
                {"_id": "h_ok", "session_id": "s_ok", "user_id": u_active, "expires_at": now + timedelta(days=10)},
                {"_id": "h_orphan", "session_id": "s_exp", "user_id": u_active, "expires_at": now + timedelta(days=10)},
            ],
        },
        name="reconcile_test",
    )

    summary = reconcile_restored_database(db)
    assert summary["orphan_annotation_collections_cleared"] == 1
    assert summary["annotation_quotas_reconciled"] >= 3
    assert summary["comment_scores_reconciled"] == 1
    assert summary["orphan_sessions_removed"] == 2
    assert summary["orphan_history_removed"] == 1

    a2 = db[Collections.ANNOTATIONS].find_one({"_id": "a2"})
    assert a2["collection_id"] is None
    uq = db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"user:{u_active}"})
    assert uq["annotations_count"] == 2 and uq["collections_count"] == 1
    lq = db[Collections.ANNOTATION_QUOTAS].find_one({"_id": f"lec:{u_active}:lec-1"})
    assert lq["annotations_count"] == 2
    assert db[Collections.COMMENTS].find_one({"_id": "c1"})["score"] == 1
    assert [s["_id"] for s in db[Collections.SESSIONS].find({})] == ["s_ok"]
    assert [h["_id"] for h in db[Collections.REFRESH_TOKEN_HISTORY].find({})] == ["h_ok"]

    # Staged atomic restore via client.admin.command("renameCollection", ...)
    class _Admin:
        def __init__(self, fake_db):
            self._db = fake_db
            self.renames = []

        def command(self, cmd, src, to, dropTarget=False):
            assert cmd == "renameCollection"
            assert dropTarget is True
            src_col = src.split(".", 1)[1]
            dst_col = to.split(".", 1)[1]
            self.renames.append((src_col, dst_col))
            self._db._cols[dst_col] = self._db._cols.pop(src_col)
            return {"ok": 1}

    class _StagedDB(_FakeDB):
        def __init__(self, initial, name):
            super().__init__(initial, name=name)
            self.client = type("C", (), {"admin": _Admin(self)})()

        def create_collection(self, col_name):
            self._cols[col_name] = _FakeCollection()

        def drop_collection(self, col_name):
            self._cols.pop(col_name, None)

    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    bkp_dir = tmp_path / "staged_bkp"
    backup_database(db, bkp_dir, collections=[Collections.NOTES, Collections.USERS], encryption_key=key)

    staged_target = _StagedDB(
        {Collections.USERS: [{"_id": "stale", "status": "active"}], Collections.NOTES: []},
        name="staged_target",
    )
    res_staged = restore_database(
        staged_target,
        bkp_dir,
        confirm=True,
        expected_db_name="staged_target",
        allow_non_empty=True,
        encryption_key=key,
    )
    assert res_staged["staged_atomic"] is True
    assert len(staged_target.client.admin.renames) == 2
    assert [u["_id"] for u in staged_target[Collections.USERS].docs] == [u_active]


def test_backup_rejects_unsafe_scrypt_params_staged_pre_swap_indexes_and_disabled_user(tmp_path):
    """Rejects forged Scrypt KDF bounds before derivation, indexes staging pre-swap, and purges disabled sessions."""
    from scripts.backup_restore import _derive_master_key, reconcile_restored_database

    with pytest.raises(ValueError, match="Unsafe Scrypt"):
        _derive_master_key(
            "passphrase",
            "secret",
            {"salt_b64": base64.urlsafe_b64encode(b"0" * 16).decode("ascii"), "n": 2**24, "r": 8, "p": 1},
        )
    with pytest.raises(ValueError, match="Unsafe Scrypt"):
        _derive_master_key(
            "passphrase",
            "secret",
            {"salt_b64": base64.urlsafe_b64encode(b"0" * 16).decode("ascii"), "n": 2**15, "r": 64, "p": 1},
        )

    # Reconciliation removes sessions for disabled users as well as deletion_pending users
    rec_db = _FakeDB(
        {
            Collections.USERS: [{"_id": "u_dis", "status": "disabled"}],
            Collections.SESSIONS: [{"_id": "s_dis", "user_id": "u_dis"}],
            Collections.REFRESH_TOKEN_HISTORY: [],
            Collections.ANNOTATIONS: [],
            Collections.ANNOTATION_COLLECTIONS: [],
            Collections.ANNOTATION_QUOTAS: [],
            Collections.COMMENTS: [],
        }
    )
    reconcile_restored_database(rec_db)
    assert rec_db[Collections.SESSIONS].docs == []

    # Verify staging collections receive indexes before renameCollection swaps live collections
    events = []

    class _TrackedCollection(_FakeCollection):
        def __init__(self, col_name, docs=None):
            super().__init__(docs)
            self._name = col_name

        def create_index(self, *args, **kwargs):
            events.append(("create_index", self._name))
            return super().create_index(*args, **kwargs)

    class _TrackedAdmin:
        def __init__(self, fake_db):
            self._db = fake_db

        def command(self, cmd, src, to, dropTarget=False):
            src_col = src.split(".", 1)[1]
            dst_col = to.split(".", 1)[1]
            events.append(("rename", src_col, dst_col))
            self._db._cols[dst_col] = self._db._cols.pop(src_col)
            return {"ok": 1}

    class _TrackedStagedDB(_FakeDB):
        def __init__(self, initial, name):
            super().__init__(initial, name=name)
            self._cols = {k: _TrackedCollection(k, v) for k, v in initial.items()}
            self.client = type("C", (), {"admin": _TrackedAdmin(self)})()

        def __getitem__(self, col_name):
            if col_name not in self._cols:
                self._cols[col_name] = _TrackedCollection(col_name)
            return self._cols[col_name]

        def create_collection(self, col_name):
            self._cols[col_name] = _TrackedCollection(col_name)

        def drop_collection(self, col_name):
            self._cols.pop(col_name, None)

    src_db = _FakeDB({Collections.USERS: [{"_id": "u1", "status": "active", "google_sub_id": "g1"}]})
    enc_dir = tmp_path / "tracked_enc"
    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    backup_database(src_db, enc_dir, collections=[Collections.USERS], encryption_key=key)

    dst_db = _TrackedStagedDB({Collections.USERS: []}, name="tracked_dst")
    restore_database(dst_db, enc_dir, confirm=True, expected_db_name="tracked_dst", encryption_key=key)
    first_stage_idx = next(i for i, e in enumerate(events) if e[0] == "create_index" and e[1].startswith("__restore_stage_"))
    first_rename = next(i for i, e in enumerate(events) if e[0] == "rename")
    assert first_stage_idx < first_rename


def test_staged_restore_does_not_wipe_live_collection_on_staging_error(tmp_path: Path):
    """Staging insert/index failure must raise without falling back to destructive delete_many."""
    src_db = _FakeDB({Collections.USERS: [{"_id": "u_new", "status": "active"}]})
    enc_dir = tmp_path / "stage_err_bkp"
    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    backup_database(src_db, enc_dir, collections=[Collections.USERS], encryption_key=key)

    class _FailingStageDB(_FakeDB):
        def __init__(self, initial, name):
            super().__init__(initial, name=name)
            self.client = type("C", (), {"admin": object()})()

        def __getitem__(self, col_name):
            if col_name.startswith("__restore_stage_"):
                bad = _FakeCollection()
                bad.insert_many = lambda _docs: (_ for _ in ()).throw(RuntimeError("staging write failed"))
                return bad
            return super().__getitem__(col_name)

        def create_collection(self, col_name):
            self._cols[col_name] = _FakeCollection()

        def drop_collection(self, col_name):
            self._cols.pop(col_name, None)

    live_target = _FailingStageDB(
        {Collections.USERS: [{"_id": "u_keep_safe", "status": "active"}]},
        name="live_safe",
    )
    with pytest.raises(RuntimeError, match="staging write failed"):
        restore_database(
            live_target,
            enc_dir,
            confirm=True,
            expected_db_name="live_safe",
            allow_non_empty=True,
            encryption_key=key,
        )
    # Existing live data must remain untouched!
    assert [u["_id"] for u in live_target[Collections.USERS].docs] == ["u_keep_safe"]


def test_prune_backups_and_s3_upload_guards(tmp_path: Path):
    from scripts.backup_restore import prune_backups, upload_backup_to_s3

    root = tmp_path / "backups"
    root.mkdir()
    now = datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
    # Create 4 cryptographically valid dated backups (2 old, 2 recent) plus 1 unrelated folder
    import hashlib

    empty_sha = hashlib.sha256(b"[]").hexdigest()
    for name, days_ago in (("b1", 60), ("b2", 45), ("b3", 10), ("b4", 2)):
        d = root / name
        d.mkdir()
        ts = (now - timedelta(days=days_ago)).isoformat()
        (d / "notes.json").write_text("[]", encoding="utf-8")
        (d / "manifest.json").write_text(
            json.dumps(
                {
                    "created_at": ts,
                    "format": "bson_extended_json_v1",
                    "collections": {
                        "notes": {"filename": "notes.json", "count": 0, "sha256": empty_sha}
                    },
                }
            ),
            encoding="utf-8",
        )
    (root / "ignore_me").mkdir()

    # Dry run keeps everything on disk while reporting b1 as prunable when min_keep=3
    dry = prune_backups(root, keep_days=30, min_keep=3, confirm=False, now_utc=now)
    assert dry["found"] == 4
    assert dry["pruned"] == ["b1"]
    assert (root / "b1").exists()

    # Confirmed prune deletes only b1 and keeps ignore_me untouched
    applied = prune_backups(root, keep_days=30, min_keep=3, confirm=True, now_utc=now)
    assert applied["pruned"] == ["b1"]
    assert not (root / "b1").exists()
    assert (root / "b2").exists()
    assert (root / "ignore_me").exists()

    # upload_backup_to_s3 refuses plaintext v1 and uploads encrypted v2
    src_db = _FakeDB({Collections.NOTES: [{"note_id": "n1"}]})
    plain_dir = tmp_path / "plain_bkp"
    backup_database(src_db, plain_dir, collections=[Collections.NOTES], allow_plaintext=True)
    with pytest.raises(ValueError, match="unencrypted"):
        upload_backup_to_s3(plain_dir, storage=object())

    enc_dir = tmp_path / "enc_s3_bkp"
    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    backup_database(src_db, enc_dir, collections=[Collections.NOTES], encryption_key=key)

    uploaded = []

    class _FakeStorage:
        def put_object(self, key_name, data, content_type="application/octet-stream"):
            uploaded.append((key_name, len(data), content_type))

    res = upload_backup_to_s3(enc_dir, prefix="db-backups/test-run", storage=_FakeStorage())
    assert res["uploaded_count"] == 2
    assert {k for k, _, _ in uploaded} == {
        "db-backups/test-run/notes.json.enc",
        "db-backups/test-run/manifest.json",
    }


def test_seed_db_force_preserves_html_package_and_clean_db_guards(monkeypatch):
    from scripts.seed_db import build_seed_update_spec
    from scripts import clean_db

    spec_force = build_seed_update_spec(
        {
            "note_id": "cml-t5-l01",
            "topic_title": "Updated Title",
            "content_format": "legacy_json",
            "html_package": None,
            "schema_version": 1,
        },
        force_overwrite=True,
    )
    assert "topic_title" in spec_force["$set"]
    for protected in ("content_format", "html_package", "schema_version"):
        assert protected not in spec_force["$set"]
        assert protected in spec_force["$setOnInsert"]

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert clean_db.clean_database(dry_run=False, confirm=True, allow_production=False) == 1
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(clean_db, "get_mongo_db", lambda: None)
    assert clean_db.clean_database(dry_run=True) == 1


def test_upload_backup_to_s3_real_init_prefix_https_and_partial_cleanup(tmp_path: Path, monkeypatch):
    from api.storage.s3 import S3CompatibleStorage
    from scripts.backup_restore import upload_backup_to_s3

    src_db = _FakeDB({Collections.NOTES: [{"note_id": "n1"}], Collections.USERS: [{"_id": "u1"}]})
    enc_dir = tmp_path / "enc_s3_real"
    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    backup_database(src_db, enc_dir, collections=[Collections.NOTES, Collections.USERS], encryption_key=key)

    # 1. Production rejects non-HTTPS BACKUP_S3_ENDPOINT
    monkeypatch.setenv("BACKUP_S3_ENDPOINT", "http://insecure.example")
    monkeypatch.setenv("BACKUP_S3_BUCKET", "bkt")
    monkeypatch.setenv("BACKUP_S3_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("BACKUP_S3_SECRET_ACCESS_KEY", "sk")
    monkeypatch.setenv("BACKUP_S3_REGION", "auto")
    monkeypatch.setenv("BACKUP_S3_PREFIX", "custom-prefix/prod")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    with pytest.raises(ValueError, match="https://"):
        upload_backup_to_s3(enc_dir)

    # 2. Exercises real S3CompatibleStorage.__init__(endpoint_url=...) and BACKUP_S3_PREFIX
    monkeypatch.setenv("BACKUP_S3_ENDPOINT", "https://r2.example.invalid")
    put_calls = []
    monkeypatch.setattr(
        S3CompatibleStorage,
        "put_object",
        lambda self, key_name, data, content_type="application/octet-stream": put_calls.append(
            (self._endpoint, key_name, content_type)
        ),
    )
    res = upload_backup_to_s3(enc_dir)
    assert res["uploaded_count"] == 3
    assert res["prefix"].startswith("custom-prefix/prod/")
    assert all(ep == "https://r2.example.invalid" for ep, _, _ in put_calls)

    # 3. Mid-upload failure cleans up already-uploaded objects via delete_object and re-raises
    deleted = []
    attempts = {"count": 0}

    class _PartialFailStorage:
        def put_object(self, key_name, _data, content_type="application/octet-stream"):
            attempts["count"] += 1
            if attempts["count"] == 2:
                raise RuntimeError("mid-upload network reset")

        def delete_object(self, key_name):
            deleted.append(key_name)

    with pytest.raises(RuntimeError, match="mid-upload network reset"):
        upload_backup_to_s3(enc_dir, prefix="db-backups/fail-case", storage=_PartialFailStorage())
    assert len(deleted) == 1
    assert deleted[0].startswith("db-backups/fail-case/")


def test_restore_refuses_destructive_fallback_on_non_empty_rename_failure(tmp_path: Path):
    from pymongo.errors import OperationFailure

    src_db = _FakeDB({Collections.USERS: [{"_id": "u_new", "status": "active"}]})
    enc_dir = tmp_path / "rename_fail_bkp"
    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    backup_database(src_db, enc_dir, collections=[Collections.USERS], encryption_key=key)

    for err in (
        OperationFailure("Atlas storage quota exceeded", code=8000),
        OperationFailure("not authorized on admin to execute command", code=13),
    ):

        class _RenameFailAdmin:
            def __init__(self, to_raise):
                self._to_raise = to_raise

            def command(self, *_args, **_kwargs):
                raise self._to_raise

        class _RenameFailDB(_FakeDB):
            def __init__(self, initial, name, to_raise):
                super().__init__(initial, name=name)
                self.dropped = []
                self.client = type("C", (), {"admin": _RenameFailAdmin(to_raise)})()

            def create_collection(self, col_name):
                self._cols[col_name] = _FakeCollection()

            def drop_collection(self, col_name):
                self.dropped.append(col_name)
                self._cols.pop(col_name, None)

        live_target = _RenameFailDB(
            {Collections.USERS: [{"_id": "u_live_preserved", "status": "active"}]},
            name="live_rename_safe",
            to_raise=err,
        )
        with pytest.raises(RuntimeError, match="refusing unsafe fallback"):
            restore_database(
                live_target,
                enc_dir,
                confirm=True,
                expected_db_name="live_rename_safe",
                allow_non_empty=True,
                encryption_key=key,
            )
        assert [u["_id"] for u in live_target[Collections.USERS].docs] == ["u_live_preserved"]
        assert any(name.startswith("__restore_stage_") for name in live_target.dropped)


def test_interrupted_backup_retention_safety_and_restore_retry(tmp_path: Path):
    from scripts.backup_restore import prune_backups

    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    src_db = _FakeDB(
        {
            Collections.USERS: [{"_id": "u1", "status": "active", "google_sub_id": "g1"}],
            Collections.NOTES: [{"note_id": "n1", "topic_title": "Lecture 1"}],
        }
    )

    # 1. Existing valid backup destination is immutable; overwriting refuses cleanly without mutation
    target_dir = tmp_path / "overwrite_bkp"
    backup_database(src_db, target_dir, collections=[Collections.USERS], encryption_key=key)
    assert (target_dir / "manifest.json").exists()

    class _InterruptingDB(_FakeDB):
        def __getitem__(self, col_name):
            if col_name == Collections.NOTES:
                bad = _FakeCollection()
                bad.find = lambda _q=None: (_ for _ in ()).throw(RuntimeError("disk full mid-export"))
                return bad
            return super().__getitem__(col_name)

    with pytest.raises(FileExistsError, match="immutable"):
        backup_database(
            _InterruptingDB(
                {
                    Collections.USERS: [{"_id": "u2", "status": "active"}],
                    Collections.NOTES: [],
                }
            ),
            target_dir,
            collections=[Collections.USERS, Collections.NOTES],
            encryption_key=key,
        )
    # Failing export to a fresh sibling destination cleans up temp dir and preserves original backup
    failed_fresh = tmp_path / "overwrite_bkp_retry"
    with pytest.raises(RuntimeError, match="disk full mid-export"):
        backup_database(
            _InterruptingDB(
                {
                    Collections.USERS: [{"_id": "u2", "status": "active"}],
                    Collections.NOTES: [],
                }
            ),
            failed_fresh,
            collections=[Collections.USERS, Collections.NOTES],
            encryption_key=key,
        )
    assert not failed_fresh.exists()
    assert not any(p.name.startswith(f".{failed_fresh.name}.") for p in tmp_path.iterdir())
    assert verify_backup(target_dir, encryption_key=key)["verified"] is True
    assert not any(p.name.startswith(f".{target_dir.name}.") for p in tmp_path.iterdir())
    preserved_db = _FakeDB({}, name="preserved_check")
    restore_database(
        preserved_db,
        target_dir,
        confirm=True,
        expected_db_name="preserved_check",
        encryption_key=key,
    )
    assert [u["_id"] for u in preserved_db[Collections.USERS].docs] == ["u1"]

    # 2. Retention ignores corrupt/incomplete newer backups and keeps the last usable backup
    retention_root = tmp_path / "retention_root"
    retention_root.mkdir()
    now = datetime.now(timezone.utc)
    old_valid = _make_dated_encrypted_backup(
        retention_root,
        "b_old_valid",
        src_db,
        key,
        now - timedelta(days=90),
    )

    # Corrupt dir 1: manifest references missing .enc file
    missing_enc = retention_root / "b_new_missing_enc"
    missing_enc.mkdir()
    (missing_enc / "manifest.json").write_text(
        json.dumps(
            {
                "created_at": (now - timedelta(days=1)).isoformat(),
                "format": "bson_extended_json_enc_v2",
                "kdf": {"algorithm": "raw_key_32b"},
                "manifest_hmac": "deadbeef",
                "collections": {"users": {"filename": "users.json.enc", "count": 1}},
            }
        ),
        encoding="utf-8",
    )
    # Corrupt dir 2: missing manifest.json
    (retention_root / "b_new_no_manifest").mkdir()
    # Corrupt dir 3: empty collections dict
    empty_cols = retention_root / "b_new_empty_cols"
    empty_cols.mkdir()
    (empty_cols / "manifest.json").write_text(
        json.dumps(
            {
                "created_at": (now - timedelta(days=2)).isoformat(),
                "format": "bson_extended_json_enc_v2",
                "kdf": {"algorithm": "raw_key_32b"},
                "manifest_hmac": "deadbeef",
                "collections": {},
            }
        ),
        encoding="utf-8",
    )

    pruned = prune_backups(
        retention_root,
        keep_days=30,
        min_keep=1,
        confirm=True,
        now_utc=now,
        encryption_key=key,
    )
    assert pruned["found"] == 1
    assert pruned["kept"] == ["b_old_valid"]
    assert pruned["pruned"] == []
    assert pruned["skipped_invalid"] == ["b_new_empty_cols", "b_new_missing_enc"]
    assert old_valid.exists()

    # 3. Restore retry succeeds cleanly after a transient staging failure
    retry_bkp = tmp_path / "retry_bkp"
    backup_database(src_db, retry_bkp, collections=[Collections.USERS], encryption_key=key)

    class _RetryableAdmin:
        def __init__(self, fake_db):
            self._db = fake_db

        def command(self, _cmd, src, to, dropTarget=False):
            src_col = src.split(".", 1)[1]
            dst_col = to.split(".", 1)[1]
            self._db._cols[dst_col] = self._db._cols.pop(src_col)
            return {"ok": 1}

    class _FlakyOnceStageDB(_FakeDB):
        def __init__(self, initial, name):
            super().__init__(initial, name=name)
            self.fail_next_stage = True
            self.client = type("C", (), {"admin": _RetryableAdmin(self)})()

        def __getitem__(self, col_name):
            if col_name.startswith("__restore_stage_") and self.fail_next_stage:
                self.fail_next_stage = False
                bad = _FakeCollection()
                bad.insert_many = lambda _docs: (_ for _ in ()).throw(RuntimeError("transient stage fault"))
                return bad
            return super().__getitem__(col_name)

        def create_collection(self, col_name):
            self._cols[col_name] = _FakeCollection()

        def drop_collection(self, col_name):
            self._cols.pop(col_name, None)

    target_db = _FlakyOnceStageDB(
        {Collections.USERS: [{"_id": "u_orig", "status": "active"}]},
        name="retry_target",
    )
    with pytest.raises(RuntimeError, match="transient stage fault"):
        restore_database(
            target_db,
            retry_bkp,
            confirm=True,
            expected_db_name="retry_target",
            allow_non_empty=True,
            encryption_key=key,
        )
    assert [u["_id"] for u in target_db[Collections.USERS].docs] == ["u_orig"]

    retry_res = restore_database(
        target_db,
        retry_bkp,
        confirm=True,
        expected_db_name="retry_target",
        allow_non_empty=True,
        encryption_key=key,
    )
    assert retry_res["verified"] is True
    assert retry_res["staged_atomic"] is True
    assert [u["_id"] for u in target_db[Collections.USERS].docs] == ["u1"]
    assert not any(name.startswith("__restore_stage_") for name in target_db._cols.keys())


def _make_dated_encrypted_backup(root: Path, name: str, src_db, key: str, created_at: datetime) -> Path:
    from scripts.backup_restore import _compute_manifest_hmac, _derive_master_key, _hkdf_subkey, _b64url_decode

    bdir = root / name
    backup_database(src_db, bdir, collections=[Collections.USERS], encryption_key=key)
    mpath = bdir / "manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    manifest["created_at"] = created_at.isoformat()
    body = {k: v for k, v in manifest.items() if k != "manifest_hmac"}
    kdf = body["kdf"]
    salt = _b64url_decode(str(kdf.get("hkdf_salt_b64") or kdf["salt_b64"]))
    master = _derive_master_key("key", _b64url_decode(key), kdf)
    hmac_key = _hkdf_subkey(master, salt, b"sst-backup-v2-manifest-hmac")
    manifest["manifest_hmac"] = _compute_manifest_hmac(body, hmac_key)
    mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return bdir


def test_prune_backups_cryptographic_verification_and_fail_closed(tmp_path: Path, monkeypatch):
    from scripts.backup_restore import prune_backups

    monkeypatch.delenv("BACKUP_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("BACKUP_ENCRYPTION_PASSPHRASE", raising=False)
    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    wrong_key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    src_db = _FakeDB({Collections.USERS: [{"_id": "u_keep", "status": "active", "google_sub_id": "g1"}]})
    now = datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc)

    root = tmp_path / "crypto_prune"
    root.mkdir()
    valid_old = _make_dated_encrypted_backup(root, "b_valid_old", src_db, key, now - timedelta(days=90))

    # 1. Corrupted manifest HMAC
    bad_hmac = _make_dated_encrypted_backup(root, "b_bad_hmac", src_db, key, now - timedelta(days=1))
    m_hmac = json.loads((bad_hmac / "manifest.json").read_text(encoding="utf-8"))
    m_hmac["manifest_hmac"] = "0" * len(m_hmac["manifest_hmac"])
    (bad_hmac / "manifest.json").write_text(json.dumps(m_hmac), encoding="utf-8")

    # 2. Corrupted ciphertext byte inside .json.enc
    bad_ct = _make_dated_encrypted_backup(root, "b_bad_ct", src_db, key, now - timedelta(days=2))
    enc_ct = bad_ct / "users.json.enc"
    ct_bytes = bytearray(enc_ct.read_bytes())
    ct_bytes[-1] ^= 0xFF
    enc_ct.write_bytes(bytes(ct_bytes))

    # 3. Truncated encrypted file (missing GCM auth tag)
    bad_trunc = _make_dated_encrypted_backup(root, "b_bad_trunc", src_db, key, now - timedelta(days=3))
    enc_trunc = bad_trunc / "users.json.enc"
    enc_trunc.write_bytes(enc_trunc.read_bytes()[:20])

    # 4. Missing collection .json.enc file
    bad_missing = _make_dated_encrypted_backup(root, "b_bad_missing", src_db, key, now - timedelta(days=4))
    (bad_missing / "users.json.enc").unlink()

    # 5. Interrupted backup (partial .enc without manifest.json)
    interrupted = root / "b_interrupted"
    interrupted.mkdir()
    (interrupted / "users.json.enc").write_bytes(b"SSTBKP02partial")

    # Missing encryption key MUST fail closed before deleting anything
    with pytest.raises(ValueError, match="Encryption key or passphrase is required"):
        prune_backups(root, keep_days=30, min_keep=1, confirm=True, now_utc=now)
    assert valid_old.exists()

    # Wrong encryption key rejects every encrypted backup and deletes nothing
    wrong_res = prune_backups(
        root, keep_days=30, min_keep=1, confirm=True, now_utc=now, encryption_key=wrong_key
    )
    assert wrong_res["found"] == 0
    assert wrong_res["pruned"] == []
    assert valid_old.exists()

    # Valid key skips all 5 invalid/interrupted dirs and KEEPS the last verified usable backup
    res = prune_backups(
        root, keep_days=30, min_keep=1, confirm=True, now_utc=now, encryption_key=key
    )
    assert res["found"] == 1
    assert res["kept"] == ["b_valid_old"]
    assert res["pruned"] == []
    assert res["skipped_invalid"] == [
        "b_bad_ct",
        "b_bad_hmac",
        "b_bad_missing",
        "b_bad_trunc",
        "b_interrupted",
    ]
    assert valid_old.exists()

    # Fewer valid backups than min_keep -> zero deletions even when both are older than keep_days
    valid_old_2 = _make_dated_encrypted_backup(root, "b_valid_old_2", src_db, key, now - timedelta(days=60))
    res_min_keep = prune_backups(
        root, keep_days=30, min_keep=3, confirm=True, now_utc=now, encryption_key=key
    )
    assert res_min_keep["found"] == 2
    assert res_min_keep["pruned"] == []
    assert set(res_min_keep["kept"]) == {"b_valid_old", "b_valid_old_2"}
    assert valid_old.exists() and valid_old_2.exists()

    # Retrying onto the existing interrupted dir refuses; retrying to a fresh destination succeeds
    with pytest.raises(FileExistsError, match="immutable"):
        backup_database(src_db, interrupted, collections=[Collections.USERS], encryption_key=key)
    fresh_retry = root / "b_fresh_retry"
    backup_database(src_db, fresh_retry, collections=[Collections.USERS], encryption_key=key)
    assert verify_backup(fresh_retry, encryption_key=key)["verified"] is True
    for _ in range(2):
        res_retry = prune_backups(
            root, keep_days=30, min_keep=1, confirm=True, now_utc=now, encryption_key=key
        )
        assert res_retry["kept"] == ["b_fresh_retry"]
        assert fresh_retry.exists()
        assert interrupted.exists()


def test_immutable_backup_publication_refuses_overwrite_and_handles_races(tmp_path: Path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from scripts import backup_restore

    key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    v1_db = _FakeDB(
        {
            Collections.USERS: [{"_id": "u_v1", "status": "active", "google_sub_id": "g1"}],
            Collections.NOTES: [{"note_id": "n_v1", "topic_title": "Original"}],
        }
    )
    v2_db = _FakeDB(
        {
            Collections.USERS: [{"_id": "u_v2", "status": "active", "google_sub_id": "g2"}],
            Collections.NOTES: [{"note_id": "n_v2", "topic_title": "Updated"}],
        }
    )

    # 1. Successful publication creates a complete verified backup with zero leftover temp dirs
    target_dir = tmp_path / "immutable_bkp"
    backup_database(
        v1_db,
        target_dir,
        collections=[Collections.USERS, Collections.NOTES],
        encryption_key=key,
    )
    orig_manifest = (target_dir / "manifest.json").read_text(encoding="utf-8")
    assert verify_backup(target_dir, encryption_key=key)["verified"] is True
    assert not any(p.name.startswith(".immutable_bkp.") for p in tmp_path.iterdir())

    # 2. Existing valid backup is never overwritten across repeated invocations
    for _ in range(3):
        with pytest.raises(FileExistsError, match="immutable"):
            backup_database(
                v2_db,
                target_dir,
                collections=[Collections.USERS, Collections.NOTES],
                encryption_key=key,
            )
    assert (target_dir / "manifest.json").read_text(encoding="utf-8") == orig_manifest
    assert not any(p.name.startswith(".immutable_bkp.") for p in tmp_path.iterdir())
    check_v1 = _FakeDB({}, name="check_v1")
    restore_database(check_v1, target_dir, confirm=True, expected_db_name="check_v1", encryption_key=key)
    assert [u["_id"] for u in check_v1[Collections.USERS].docs] == ["u_v1"]
    assert [n["note_id"] for n in check_v1[Collections.NOTES].docs] == ["n_v1"]

    # 3. Existing invalid destinations (corrupt dir, empty dir, regular file) are never overwritten
    corrupt_dir = tmp_path / "corrupt_dest"
    corrupt_dir.mkdir()
    partial_file = corrupt_dir / "users.json.enc"
    partial_file.write_bytes(b"partial-data")
    with pytest.raises(FileExistsError, match="immutable"):
        backup_database(v2_db, corrupt_dir, collections=[Collections.USERS], encryption_key=key)
    assert partial_file.read_bytes() == b"partial-data"
    assert not (corrupt_dir / "manifest.json").exists()

    empty_dir = tmp_path / "empty_dest"
    empty_dir.mkdir()
    with pytest.raises(FileExistsError, match="immutable"):
        backup_database(v2_db, empty_dir, collections=[Collections.USERS], encryption_key=key)
    assert list(empty_dir.iterdir()) == []

    reg_file = tmp_path / "file_dest"
    reg_file.write_text("keep me", encoding="utf-8")
    with pytest.raises(FileExistsError, match="immutable"):
        backup_database(v2_db, reg_file, collections=[Collections.USERS], encryption_key=key)
    assert reg_file.read_text(encoding="utf-8") == "keep me"

    # 4. Failed exports (mid-export error and pre-publish verify error) preserve previous backups
    class _FailSecondColDB(_FakeDB):
        def __getitem__(self, col_name):
            if col_name == Collections.NOTES:
                bad = _FakeCollection()
                bad.find = lambda _q=None: (_ for _ in ()).throw(RuntimeError("export crash"))
                return bad
            return super().__getitem__(col_name)

    fresh_fail = tmp_path / "fresh_fail"
    with pytest.raises(RuntimeError, match="export crash"):
        backup_database(
            _FailSecondColDB({Collections.USERS: [{"_id": "u_tmp"}], Collections.NOTES: []}),
            fresh_fail,
            collections=[Collections.USERS, Collections.NOTES],
            encryption_key=key,
        )
    assert not fresh_fail.exists()
    assert not any(p.name.startswith(".fresh_fail.") for p in tmp_path.iterdir())

    fresh_verify_fail = tmp_path / "fresh_verify_fail"
    orig_verify = backup_restore._verify_and_load_backup
    monkeypatch.setattr(
        backup_restore,
        "_verify_and_load_backup",
        lambda *_a, **_kw: (_ for _ in ()).throw(ValueError("simulated verify failure")),
    )
    with pytest.raises(ValueError, match="simulated verify failure"):
        backup_database(
            v2_db,
            fresh_verify_fail,
            collections=[Collections.USERS, Collections.NOTES],
            encryption_key=key,
        )
    monkeypatch.setattr(backup_restore, "_verify_and_load_backup", orig_verify)
    assert not fresh_verify_fail.exists()
    assert not any(p.name.startswith(".fresh_verify_fail.") for p in tmp_path.iterdir())
    assert (target_dir / "manifest.json").read_text(encoding="utf-8") == orig_manifest
    assert verify_backup(target_dir, encryption_key=key)["verified"] is True

    # 5. Concurrent attempts racing on the same non-existent destination: exactly 1 succeeds, 1 refuses
    race_dir = tmp_path / "race_bkp"
    barrier = threading.Barrier(2)

    class _BarrierDB(_FakeDB):
        def __getitem__(self, col_name):
            col = super().__getitem__(col_name)
            orig_find = col.find

            def _synced_find(q=None):
                res = orig_find(q)
                barrier.wait(timeout=5)
                return res

            synced = _FakeCollection()
            synced.find = _synced_find
            return synced

    def _run_race(label: str):
        db_obj = _BarrierDB(
            {Collections.USERS: [{"_id": label, "status": "active", "google_sub_id": f"g_{label}"}]}
        )
        try:
            backup_database(db_obj, race_dir, collections=[Collections.USERS], encryption_key=key)
            return ("ok", label)
        except FileExistsError:
            return ("exists", label)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(_run_race, ("winner_a", "winner_b")))

    ok_outcomes = [o for o in outcomes if o[0] == "ok"]
    exists_outcomes = [o for o in outcomes if o[0] == "exists"]
    assert len(ok_outcomes) == 1
    assert len(exists_outcomes) == 1
    assert verify_backup(race_dir, encryption_key=key)["verified"] is True
    assert not any(p.name.startswith(".race_bkp.") for p in tmp_path.iterdir())
    race_check = _FakeDB({}, name="race_check")
    restore_database(race_check, race_dir, confirm=True, expected_db_name="race_check", encryption_key=key)
    assert [u["_id"] for u in race_check[Collections.USERS].docs] == [ok_outcomes[0][1]]
