"""MongoDB backup, SHA-256 verification, and restore CLI using bson.json_util."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Dict, Iterable, List, Optional

from bson import json_util

# Ensure project root is importable when invoked directly (`python scripts/backup_restore.py ...`)
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from api.core.collections import Collections
from api.core.database import ensure_mongo_indexes


DEFAULT_COLLECTIONS: List[str] = [
    Collections.USERS,
    Collections.SESSIONS,
    Collections.BOOKMARKS,
    Collections.NOTES,
    Collections.COMMENTS,
    Collections.NOTIFICATIONS,
    Collections.QUIZ_ATTEMPTS,
    Collections.ANNOTATIONS,
    Collections.ANNOTATION_COLLECTIONS,
    Collections.ANNOTATION_QUOTAS,
    Collections.MODERATION_LOGS,
]
_ALLOWED_COLLECTIONS = frozenset(DEFAULT_COLLECTIONS)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_contained_backup_file(backup_dir: Path, filename: str) -> Path:
    if not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
        raise ValueError(f"Invalid backup filename: {filename!r}")
    root_real = backup_dir.resolve()
    candidate = backup_dir / filename
    if candidate.is_symlink():
        raise ValueError(f"Symlink rejected in backup directory: {filename}")
    target = candidate.resolve()
    if not target.is_relative_to(root_real) or not target.is_file():
        raise FileNotFoundError(f"Missing collection backup file: {filename}")
    return target


def backup_database(
    db,
    output_dir: Path,
    collections: Optional[Iterable[str]] = None,
) -> dict:
    """Export collections as Extended JSON (.json) plus SHA-256 manifest.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    target_collections = list(DEFAULT_COLLECTIONS if collections is None else collections)
    files_manifest: Dict[str, dict] = {}

    for col_name in target_collections:
        col = db[col_name]
        docs = list(col.find({}))
        out_file = output_dir / f"{col_name}.json"
        out_file.write_text(json_util.dumps(docs, indent=2), encoding="utf-8")
        index_meta: List[str] = []
        if hasattr(col, "index_information"):
            try:
                index_meta = sorted(col.index_information().keys())
            except Exception:
                index_meta = []
        files_manifest[col_name] = {
            "filename": out_file.name,
            "count": len(docs),
            "sha256": _sha256_file(out_file),
            "indexes": index_meta,
        }

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "format": "bson_extended_json_v1",
        "source_db": getattr(db, "name", None),
        "collections": files_manifest,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def verify_backup(
    backup_dir: Path,
    *,
    allow_unlisted_collections: bool = False,
) -> dict:
    """Verify backup manifest, symlink containment, and SHA-256 checksums for all collection files."""
    manifest_path = backup_dir / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Symlink rejected for manifest.json")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing manifest.json in {backup_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    collections = manifest.get("collections")
    if not isinstance(collections, dict) or not collections:
        raise ValueError("Invalid manifest: missing collections map")

    verified_counts: Dict[str, int] = {}
    for col_name, entry in collections.items():
        if not allow_unlisted_collections and col_name not in _ALLOWED_COLLECTIONS:
            raise ValueError(f"Collection not permitted in backup manifest: {col_name}")
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid manifest entry for {col_name}")
        filename = entry.get("filename")
        expected_sha = entry.get("sha256")
        expected_count = entry.get("count")
        if not filename or not expected_sha:
            raise ValueError(f"Invalid manifest entry for {col_name}")
        target = _resolve_contained_backup_file(backup_dir, str(filename))
        actual_sha = _sha256_file(target)
        if actual_sha != expected_sha:
            raise ValueError(
                f"Checksum mismatch for {col_name}: expected {expected_sha}, got {actual_sha}"
            )
        docs = json_util.loads(target.read_text(encoding="utf-8"))
        if not isinstance(docs, list) or len(docs) != expected_count:
            raise ValueError(f"Document count mismatch for {col_name}")
        verified_counts[col_name] = len(docs)

    return {"verified": True, "collections": verified_counts}


def restore_database(
    db,
    backup_dir: Path,
    *,
    drop_existing: bool = True,
    confirm: bool = False,
    expected_db_name: Optional[str] = None,
    allow_non_empty: bool = False,
    ensure_indexes: bool = True,
    allow_unlisted_collections: bool = False,
) -> dict:
    """Verify backup integrity, pre-load all payloads, restore collections, and re-apply indexes."""
    if not confirm:
        raise ValueError("Restore refused: pass confirm=True / --confirm to modify target database")

    actual_db_name = getattr(db, "name", None)
    if expected_db_name is not None and actual_db_name != expected_db_name:
        raise ValueError(
            f"Target database mismatch: expected '{expected_db_name}', got '{actual_db_name}'."
        )

    verified = verify_backup(
        backup_dir,
        allow_unlisted_collections=allow_unlisted_collections,
    )
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))

    # Parse and validate all collection files in memory BEFORE mutating the target database.
    parsed_collections: Dict[str, List[dict]] = {}
    for col_name, entry in manifest["collections"].items():
        target = _resolve_contained_backup_file(backup_dir, str(entry["filename"]))
        docs = json_util.loads(target.read_text(encoding="utf-8"))
        if not isinstance(docs, list):
            raise ValueError(f"Corrupt payload for collection {col_name}: expected list")
        parsed_collections[col_name] = docs

    if not allow_non_empty:
        non_empty = []
        for col_name in parsed_collections:
            col = db[col_name]
            has_doc = (
                col.find_one({}, {"_id": 1}) is not None
                if hasattr(col, "find_one")
                else any(True for _ in col.find({}))
            )
            if has_doc:
                non_empty.append(col_name)
        if non_empty:
            raise ValueError(
                "Target database is not empty ("
                + ", ".join(non_empty)
                + "); pass allow_non_empty=True / --allow-non-empty to overwrite or merge."
            )

    restored: Dict[str, int] = {}
    for col_name, docs in parsed_collections.items():
        col = db[col_name]
        if drop_existing:
            col.delete_many({})
            if docs:
                col.insert_many(docs)
        else:
            for doc in docs:
                if isinstance(doc, dict) and "_id" in doc:
                    col.replace_one({"_id": doc["_id"]}, doc, upsert=True)
                else:
                    col.insert_one(doc)
        restored[col_name] = len(docs)

    indexes_applied = False
    if ensure_indexes:
        ensure_mongo_indexes(db)
        indexes_applied = True

    return {
        "verified": verified["verified"],
        "target_db": actual_db_name,
        "indexes_applied": indexes_applied,
        "restored": restored,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="SST Study Platform MongoDB Backup & Restore CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="Export collections to backup directory")
    p_backup.add_argument("--out", required=True, help="Output directory")

    p_verify = sub.add_parser("verify", help="Verify backup checksums and counts")
    p_verify.add_argument("--dir", required=True, help="Backup directory")

    p_restore = sub.add_parser("restore", help="Verify and restore collections")
    p_restore.add_argument("--dir", required=True, help="Backup directory")
    p_restore.add_argument(
        "--target-db",
        required=True,
        help="Expected target MongoDB database name (safety check against accidental writes)",
    )
    p_restore.add_argument("--confirm", action="store_true", help="Confirm destructive restore")
    p_restore.add_argument(
        "--allow-non-empty",
        action="store_true",
        help="Allow restoring into a target database that already contains documents",
    )
    p_restore.add_argument("--no-drop", action="store_true", help="Upsert documents instead of dropping first")

    args = parser.parse_args()
    if args.command == "verify":
        result = verify_backup(Path(args.dir))
        print(json.dumps(result, indent=2))
        return 0

    from api.core.database import get_mongo_db

    db = get_mongo_db()
    if db is None:
        raise RuntimeError("MONGODB_URI is not configured; cannot access MongoDB.")

    if args.command == "backup":
        manifest = backup_database(db, Path(args.out))
        print(json.dumps({"status": "ok", "collections": manifest["collections"]}, indent=2))
        return 0

    if args.command == "restore":
        result = restore_database(
            db,
            Path(args.dir),
            drop_existing=not args.no_drop,
            confirm=args.confirm,
            expected_db_name=args.target_db,
            allow_non_empty=args.allow_non_empty,
            ensure_indexes=True,
        )
        print(json.dumps(result, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
