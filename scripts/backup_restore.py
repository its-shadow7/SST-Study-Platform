"""MongoDB backup, SHA-256 verification, and restore CLI using bson.json_util."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from bson import json_util

from api.core.collections import Collections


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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_database(
    db,
    output_dir: Path,
    collections: Optional[Iterable[str]] = None,
) -> dict:
    """Export collections as Extended JSON (.json) plus SHA-256 manifest.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    target_collections = list(collections or DEFAULT_COLLECTIONS)
    files_manifest: Dict[str, dict] = {}

    for col_name in target_collections:
        docs = list(db[col_name].find({}))
        out_file = output_dir / f"{col_name}.json"
        out_file.write_text(json_util.dumps(docs, indent=2), encoding="utf-8")
        files_manifest[col_name] = {
            "filename": out_file.name,
            "count": len(docs),
            "sha256": _sha256_file(out_file),
        }

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "format": "bson_extended_json_v1",
        "collections": files_manifest,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def verify_backup(backup_dir: Path) -> dict:
    """Verify backup manifest and SHA-256 checksums for all collection files."""
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing manifest.json in {backup_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    collections = manifest.get("collections")
    if not isinstance(collections, dict) or not collections:
        raise ValueError("Invalid manifest: missing collections map")

    verified_counts: Dict[str, int] = {}
    for col_name, entry in collections.items():
        filename = entry.get("filename")
        expected_sha = entry.get("sha256")
        expected_count = entry.get("count")
        if not filename or not expected_sha:
            raise ValueError(f"Invalid manifest entry for {col_name}")
        target = (backup_dir / filename).resolve()
        if not target.is_relative_to(backup_dir.resolve()) or not target.is_file():
            raise FileNotFoundError(f"Missing collection backup file: {filename}")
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
) -> dict:
    """Verify backup integrity and restore collections into MongoDB."""
    if not confirm:
        raise ValueError("Restore refused: pass confirm=True / --confirm to modify target database")

    verified = verify_backup(backup_dir)
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    restored: Dict[str, int] = {}

    for col_name, entry in manifest["collections"].items():
        target = backup_dir / entry["filename"]
        docs = json_util.loads(target.read_text(encoding="utf-8"))
        col = db[col_name]
        if drop_existing:
            col.delete_many({})
        if docs:
            col.insert_many(docs)
        restored[col_name] = len(docs)

    return {"verified": verified["verified"], "restored": restored}


def main() -> int:
    parser = argparse.ArgumentParser(description="SST Study Platform MongoDB Backup & Restore CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="Export collections to backup directory")
    p_backup.add_argument("--out", required=True, help="Output directory")

    p_verify = sub.add_parser("verify", help="Verify backup checksums and counts")
    p_verify.add_argument("--dir", required=True, help="Backup directory")

    p_restore = sub.add_parser("restore", help="Verify and restore collections")
    p_restore.add_argument("--dir", required=True, help="Backup directory")
    p_restore.add_argument("--confirm", action="store_true", help="Confirm destructive restore")
    p_restore.add_argument("--no-drop", action="store_true", help="Do not clear existing docs first")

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
        )
        print(json.dumps(result, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
