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
