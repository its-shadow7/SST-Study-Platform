#!/usr/bin/env python3
"""
Initialize or reconcile MongoDB `annotation_quotas` counter documents from
existing `annotations` and `annotation_collections` records.

Default mode is dry-run; pass --confirm to write updates.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from api.core.collections import Collections
from api.core.database import get_mongo_db


def sync_annotation_quotas(db, *, confirm: bool = False) -> Dict[str, Any]:
    """
    Compare actual annotation/collection counts against `annotation_quotas`
    and optionally reconcile them inside a MongoDB transaction.
    """
    annotations_col = db[Collections.ANNOTATIONS]
    collections_col = db[Collections.ANNOTATION_COLLECTIONS]
    quotas_col = db[Collections.ANNOTATION_QUOTAS]

    def _compute_and_apply(session=None) -> Dict[str, Any]:
        user_ann_counts: Dict[str, int] = {}
        lecture_ann_counts: Dict[Tuple[str, str], int] = {}
        user_col_counts: Dict[str, int] = {}

        for row in annotations_col.aggregate(
            [{"$group": {"_id": "$user_id", "count": {"$sum": 1}}}],
            session=session,
        ):
            if row.get("_id"):
                user_ann_counts[str(row["_id"])] = int(row["count"])

        for row in annotations_col.aggregate(
            [
                {
                    "$group": {
                        "_id": {"user_id": "$user_id", "lecture_id": "$lecture_id"},
                        "count": {"$sum": 1},
                    }
                }
            ],
            session=session,
        ):
            key = row.get("_id") or {}
            if key.get("user_id") and key.get("lecture_id"):
                lecture_ann_counts[(str(key["user_id"]), str(key["lecture_id"]))] = int(row["count"])

        for row in collections_col.aggregate(
            [{"$group": {"_id": "$user_id", "count": {"$sum": 1}}}],
            session=session,
        ):
            if row.get("_id"):
                user_col_counts[str(row["_id"])] = int(row["count"])

        existing_docs = {
            str(doc["_id"]): doc
            for doc in quotas_col.find({}, session=session)
        }

        all_user_ids = sorted(set(user_ann_counts) | set(user_col_counts))
        user_updates = 0
        lecture_updates = 0
        now_iso = datetime.now(timezone.utc).isoformat()

        for uid in all_user_ids:
            qid = f"user:{uid}"
            expected_ann = user_ann_counts.get(uid, 0)
            expected_col = user_col_counts.get(uid, 0)
            cur = existing_docs.get(qid)
            if (
                cur is None
                or int(cur.get("annotations_count", -1)) != expected_ann
                or int(cur.get("collections_count", -1)) != expected_col
            ):
                user_updates += 1
                if confirm:
                    quotas_col.update_one(
                        {"_id": qid},
                        {
                            "$set": {
                                "kind": "user",
                                "user_id": uid,
                                "annotations_count": expected_ann,
                                "collections_count": expected_col,
                                "updated_at": now_iso,
                            }
                        },
                        upsert=True,
                        session=session,
                    )

        for (uid, lid), expected_cnt in sorted(lecture_ann_counts.items()):
            qid = f"lec:{uid}:{lid}"
            cur = existing_docs.get(qid)
            if cur is None or int(cur.get("annotations_count", -1)) != expected_cnt:
                lecture_updates += 1
                if confirm:
                    quotas_col.update_one(
                        {"_id": qid},
                        {
                            "$set": {
                                "kind": "lecture",
                                "user_id": uid,
                                "lecture_id": lid,
                                "annotations_count": expected_cnt,
                                "updated_at": now_iso,
                            }
                        },
                        upsert=True,
                        session=session,
                    )

        return {
            "dry_run": not confirm,
            "users_checked": len(all_user_ids),
            "lectures_checked": len(lecture_ann_counts),
            "user_docs_needing_sync": user_updates,
            "lecture_docs_needing_sync": lecture_updates,
        }

    if confirm:
        with db.client.start_session() as session:
            return session.with_transaction(_compute_and_apply)
    return _compute_and_apply(session=None)


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile MongoDB annotation_quotas counters.")
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Apply counter updates (omit for dry-run).",
    )
    args = parser.parse_args()

    db = get_mongo_db()
    if db is None:
        print("ERROR: MONGODB_URI is not configured or MongoDB is unavailable.", file=sys.stderr)
        return 1

    summary = sync_annotation_quotas(db, confirm=args.confirm)
    mode = "APPLIED" if not summary["dry_run"] else "DRY-RUN"
    print(
        f"[{mode}] users_checked={summary['users_checked']} "
        f"lectures_checked={summary['lectures_checked']} "
        f"user_docs_needing_sync={summary['user_docs_needing_sync']} "
        f"lecture_docs_needing_sync={summary['lecture_docs_needing_sync']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
