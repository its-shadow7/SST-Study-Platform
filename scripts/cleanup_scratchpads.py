"""
One-time cleanup script for the obsolete MongoDB `scratchpads` collection.

This script is NEVER executed automatically on application startup or deployment.
By default it runs in safe dry-run mode, reporting affected record counts and
printing the exact `mongodump` command to back up the collection first.

Usage:
    # Dry-run (default) — inspects count only, modifies nothing
    python scripts/cleanup_scratchpads.py
    python scripts/cleanup_scratchpads.py --dry-run

    # Destructive drop — requires explicit --confirm-drop flag
    python scripts/cleanup_scratchpads.py --confirm-drop
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv
from pymongo import MongoClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

SCRATCHPADS_COLLECTION = "scratchpads"


def cleanup_scratchpads(db: Any, confirm_drop: bool = False) -> Dict[str, Any]:
    """
    Inspect or drop the obsolete `scratchpads` collection.

    Args:
        db: A PyMongo database (or compatible test double).
        confirm_drop: Must be explicitly True to drop the collection.

    Returns:
        Summary dictionary with collection existence, document count, and action taken.
    """
    existing_collections = set(db.list_collection_names())
    exists = SCRATCHPADS_COLLECTION in existing_collections
    count = int(db[SCRATCHPADS_COLLECTION].count_documents({})) if exists else 0

    if not exists:
        return {
            "collection": SCRATCHPADS_COLLECTION,
            "exists": False,
            "document_count": 0,
            "action": "noop_missing",
        }

    if not confirm_drop:
        return {
            "collection": SCRATCHPADS_COLLECTION,
            "exists": True,
            "document_count": count,
            "action": "dry_run",
        }

    db.drop_collection(SCRATCHPADS_COLLECTION)
    return {
        "collection": SCRATCHPADS_COLLECTION,
        "exists": True,
        "document_count": count,
        "action": "dropped",
    }


def _print_backup_instructions(db_name: str) -> None:
    print("\nBackup instructions before running with --confirm-drop:")
    print(
        f'  mongodump --uri="$MONGODB_URI" --db="{db_name}" '
        f'--collection="{SCRATCHPADS_COLLECTION}" --out="./backup-scratchpads"'
    )


def main() -> int:
    load_dotenv(ROOT_DIR / ".env")

    parser = argparse.ArgumentParser(
        description="One-time cleanup for the obsolete MongoDB `scratchpads` collection."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect and report affected record count without modifying MongoDB (default).",
    )
    parser.add_argument(
        "--confirm-drop",
        action="store_true",
        help="Explicitly drop the `scratchpads` collection after reporting its count.",
    )
    args = parser.parse_args()

    if args.dry_run and args.confirm_drop:
        print("Error: --dry-run and --confirm-drop cannot be combined.", file=sys.stderr)
        return 2

    mongodb_uri = (os.getenv("MONGODB_URI") or "").strip()
    if not mongodb_uri:
        print("Error: MONGODB_URI is not configured.", file=sys.stderr)
        return 1

    db_name = (os.getenv("MONGODB_DB_NAME") or "sst_study").strip() or "sst_study"
    client = MongoClient(mongodb_uri, serverSelectionTimeoutMS=5000)
    try:
        db = client[db_name]
        result = cleanup_scratchpads(db, confirm_drop=args.confirm_drop)
    finally:
        client.close()

    print(f"Database: {db_name}")
    print(f"Collection: {result['collection']} (exists={result['exists']})")
    print(f"Records affected: {result['document_count']}")
    print(f"Action: {result['action']}")

    if result["action"] == "dry_run":
        _print_backup_instructions(db_name)
        print("\nDry-run complete. Re-run with --confirm-drop to remove the collection.")
    elif result["action"] == "dropped":
        print(f"\nDropped collection '{SCRATCHPADS_COLLECTION}' ({result['document_count']} documents).")
    else:
        print(f"\nCollection '{SCRATCHPADS_COLLECTION}' does not exist; nothing to remove.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
