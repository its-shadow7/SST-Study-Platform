"""Tests for scripts/backup_restore.py and structured logging redaction."""
from datetime import datetime, timezone
import logging
from pathlib import Path

from bson import ObjectId
import pytest

from api.core.logging_config import SensitiveDataFilter, redact_sensitive_text
from scripts.backup_restore import backup_database, restore_database, verify_backup


class _FakeCollection:
    def __init__(self, initial=None):
        self.docs = list(initial or [])

    def find(self, _query=None):
        return list(self.docs)

    def delete_many(self, _query=None):
        self.docs.clear()

    def insert_many(self, docs):
        self.docs.extend(docs)


class _FakeDB:
    def __init__(self, collections_data):
        self._cols = {k: _FakeCollection(v) for k, v in collections_data.items()}

    def __getitem__(self, name):
        if name not in self._cols:
            self._cols[name] = _FakeCollection()
        return self._cols[name]


def test_backup_verify_and_restore_roundtrip(tmp_path: Path):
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
        }
    )

    backup_dir = tmp_path / "backup_001"
    manifest = backup_database(source_db, backup_dir, collections=["notes", "users"])
    assert manifest["collections"]["notes"]["count"] == 1
    assert manifest["collections"]["users"]["count"] == 1

    verified = verify_backup(backup_dir)
    assert verified["verified"] is True
    assert verified["collections"] == {"notes": 1, "users": 1}

    target_db = _FakeDB({"notes": [{"note_id": "stale"}], "users": []})
    with pytest.raises(ValueError, match="--confirm"):
        restore_database(target_db, backup_dir, confirm=False)

    res = restore_database(target_db, backup_dir, drop_existing=True, confirm=True)
    assert res["restored"] == {"notes": 1, "users": 1}
    assert target_db["notes"].docs[0]["_id"] == oid
    assert target_db["notes"].docs[0]["note_id"] == "aml-l1"


def test_verify_backup_detects_tampered_file(tmp_path: Path):
    source_db = _FakeDB({"notes": [{"note_id": "n1"}]})
    backup_dir = tmp_path / "backup_tamper"
    backup_database(source_db, backup_dir, collections=["notes"])

    notes_file = backup_dir / "notes.json"
    notes_file.write_text('[{"note_id": "tampered"}]', encoding="utf-8")

    with pytest.raises(ValueError, match="Checksum mismatch"):
        verify_backup(backup_dir)


def test_logging_redaction_filter_scrubs_secrets():
    raw = (
        "Authorization: Bearer abc123.def456.ghi789 "
        "Cookie: sst_refresh=supersecretcookie "
        "uri=mongodb+srv://admin:SuperSecretPass@cluster0.mongodb.net/sst"
    )
    redacted = redact_sensitive_text(raw)
    assert "abc123.def456.ghi789" not in redacted
    assert "supersecretcookie" not in redacted
    assert "SuperSecretPass" not in redacted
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
