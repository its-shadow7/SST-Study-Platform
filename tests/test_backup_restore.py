"""Tests for scripts/backup_restore.py and structured logging redaction."""
from datetime import datetime, timezone
import logging
from pathlib import Path
import subprocess
import sys

from bson import ObjectId
import pytest

from api.core.logging_config import SensitiveDataFilter, redact_sensitive_text
from scripts.backup_restore import backup_database, restore_database, verify_backup


class _FakeCollection:
    def __init__(self, initial=None):
        self.docs = list(initial or [])
        self.indexes = []

    def find(self, _query=None):
        return list(self.docs)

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
    manifest = backup_database(source_db, backup_dir, collections=["notes", "users"])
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
    backup_database(source_db, backup_dir, collections=["notes"])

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
        "Cookie: access_token=tok111; refresh_token=tok222 "
        '{"csrf_token": "csrf333", "password": "pw@with:special"} '
        "X-Smoke-Secret: smoke444 X-Debug-Timing: timing555 "
        "GET https://content.example/c/eyJuIjoiYTEifQ.SIG789/lectures/l1/index.html "
        "uri=mongodb+srv://admin:Super@SecretPass@cluster0.mongodb.net/sst"
    )
    redacted = redact_sensitive_text(raw)
    for leaked in (
        "abc123.def456.ghi789",
        "tok111",
        "tok222",
        "csrf333",
        "pw@with:special",
        "smoke444",
        "timing555",
        "eyJuIjoiYTEifQ.SIG789",
        "Super@SecretPass",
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
