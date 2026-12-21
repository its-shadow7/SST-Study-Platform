#!/usr/bin/env python3
"""
Initialize or reconcile MongoDB `annotation_quotas` counter documents from
existing `annotations`, `annotation_collections`, and `annotation_quotas` records.

Handles stale orphan quota documents whose underlying records were deleted,
reconciling them to 0 using per-user transactions to avoid interfering with
concurrent application writes.

Default mode is dry-run; pass --confirm to write updates.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Set, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pymongo.errors import ConfigurationError, OperationFailure

from api.core.collections import Collections
from api.core.database import get_mongo_db, verify_mongo_connection
from api.repositories.mongo.common import is_transactions_unsupported_error


def sync_annotation_quotas(db, *, confirm: bool = False) -> Dict[str, Any]:
    """
    Compare actual annotation/collection counts against `annotation_quotas`
    (including orphan/stale quota docs with no remaining records) and optionally
    reconcile them per user inside MongoDB transactions.
    """
    annotations_col = db[Collections.ANNOTATIONS]
    collections_col = db[Collections.ANNOTATION_COLLECTIONS]
    quotas_col = db[Collections.ANNOTATION_QUOTAS]

    user_ann_counts: Dict[str, int] = {}
    lecture_ann_counts: Dict[Tuple[str, str], int] = {}
    user_col_counts: Dict[str, int] = {}

    for row in annotations_col.aggregate([{"$group": {"_id": "$user_id", "count": {"$sum": 1}}}]):
        if row.get("_id"):
            user_ann_counts[str(row["_id"])] = int(row["count"])

    for row in annotations_col.aggregate(
        [{"$group": {"_id": {"user_id": "$user_id", "lecture_id": "$lecture_id"}, "count": {"$sum": 1}}}]
    ):
        key = row.get("_id") or {}
        if key.get("user_id") and key.get("lecture_id"):
            lecture_ann_counts[(str(key["user_id"]), str(key["lecture_id"]))] = int(row["count"])

    for row in collections_col.aggregate([{"$group": {"_id": "$user_id", "count": {"$sum": 1}}}]):
        if row.get("_id"):
            user_col_counts[str(row["_id"])] = int(row["count"])

    existing_docs = {str(doc["_id"]): doc for doc in quotas_col.find({})}

    quota_user_ids: Set[str] = {
        str(doc["user_id"])
        for doc in existing_docs.values()
        if doc.get("user_id")
    }
    quota_lecture_keys: Set[Tuple[str, str]] = {
        (str(doc["user_id"]), str(doc["lecture_id"]))
        for doc in existing_docs.values()
        if doc.get("kind") == "lecture" and doc.get("user_id") and doc.get("lecture_id")
    }

    all_user_ids = sorted(set(user_ann_counts) | set(user_col_counts) | quota_user_ids)
    all_lecture_keys = sorted(set(lecture_ann_counts) | quota_lecture_keys)

    lectures_by_user: Dict[str, Set[str]] = {}
    for uid, lid in all_lecture_keys:
        lectures_by_user.setdefault(uid, set()).add(lid)

    user_updates = 0
    lecture_updates = 0
    stale_user_docs = 0
    stale_lecture_docs = 0

    if not confirm:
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
                if expected_ann == 0 and expected_col == 0 and cur is not None:
                    stale_user_docs += 1

        for uid, lid in all_lecture_keys:
            qid = f"lec:{uid}:{lid}"
            expected_cnt = lecture_ann_counts.get((uid, lid), 0)
            cur = existing_docs.get(qid)
            if cur is None or int(cur.get("annotations_count", -1)) != expected_cnt:
                lecture_updates += 1
                if expected_cnt == 0 and cur is not None:
                    stale_lecture_docs += 1

        return {
            "dry_run": True,
            "users_checked": len(all_user_ids),
            "lectures_checked": len(all_lecture_keys),
            "user_docs_needing_sync": user_updates,
            "lecture_docs_needing_sync": lecture_updates,
            "stale_user_docs_reconciled": stale_user_docs,
            "stale_lecture_docs_reconciled": stale_lecture_docs,
        }

    # Apply per-user inside isolated transactions so concurrent writes for other users are never blocked
    for uid in all_user_ids:
        lecture_ids = sorted(lectures_by_user.get(uid, set()))

        def _reconcile_user(session, _uid=uid, _lids=lecture_ids) -> Tuple[int, int, int, int]:
            now_iso = datetime.now(timezone.utc).isoformat()
            u_upd = 0
            l_upd = 0
            s_u = 0
            s_l = 0

            actual_ann = int(annotations_col.count_documents({"user_id": _uid}, session=session))
            actual_col = int(collections_col.count_documents({"user_id": _uid}, session=session))
            u_qid = f"user:{_uid}"
            cur_u = quotas_col.find_one({"_id": u_qid}, session=session)
            if actual_ann == 0 and actual_col == 0 and cur_u is None:
                return 0, 0, 0, 0
            if (
                cur_u is None
                or int(cur_u.get("annotations_count", -1)) != actual_ann
                or int(cur_u.get("collections_count", -1)) != actual_col
            ):
                u_upd += 1
                if actual_ann == 0 and actual_col == 0 and cur_u is not None:
                    s_u += 1
                quotas_col.update_one(
                    {"_id": u_qid},
                    {
                        "$set": {
                            "kind": "user",
                            "user_id": _uid,
                            "annotations_count": actual_ann,
                            "collections_count": actual_col,
                            "updated_at": now_iso,
                        }
                    },
                    upsert=True,
                    session=session,
                )

            lec_counts: Dict[str, int] = {}
            for row in annotations_col.aggregate(
                [
                    {"$match": {"user_id": _uid}},
                    {"$group": {"_id": "$lecture_id", "count": {"$sum": 1}}},
                ],
                session=session,
            ):
                if row.get("_id"):
                    lec_counts[str(row["_id"])] = int(row["count"])

            all_u_lids = sorted(set(_lids) | set(lec_counts))
            for lid in all_u_lids:
                actual_l = lec_counts.get(lid, 0)
                l_qid = f"lec:{_uid}:{lid}"
                cur_l = quotas_col.find_one({"_id": l_qid}, session=session)
                if cur_l is None or int(cur_l.get("annotations_count", -1)) != actual_l:
                    l_upd += 1
                    if actual_l == 0 and cur_l is not None:
                        s_l += 1
                    quotas_col.update_one(
                        {"_id": l_qid},
                        {
                            "$set": {
                                "kind": "lecture",
                                "user_id": _uid,
                                "lecture_id": lid,
                                "annotations_count": actual_l,
                                "updated_at": now_iso,
                            }
                        },
                        upsert=True,
                        session=session,
                    )

            return u_upd, l_upd, s_u, s_l

        try:
            with db.client.start_session() as session:
                du, dl, dsu, dsl = session.with_transaction(_reconcile_user)
                user_updates += du
                lecture_updates += dl
                stale_user_docs += dsu
                stale_lecture_docs += dsl
        except (OperationFailure, ConfigurationError) as exc:
            if is_transactions_unsupported_error(exc):
                raise RuntimeError(
                    "sync_annotation_quotas requires a MongoDB replica set with transaction support."
                ) from exc
            raise

    return {
        "dry_run": False,
        "users_checked": len(all_user_ids),
        "lectures_checked": len(all_lecture_keys),
        "user_docs_needing_sync": user_updates,
        "lecture_docs_needing_sync": lecture_updates,
        "stale_user_docs_reconciled": stale_user_docs,
        "stale_lecture_docs_reconciled": stale_lecture_docs,
    }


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
    try:
        verify_mongo_connection()
    except Exception as exc:
        print(f"ERROR: MongoDB connectivity check failed ({type(exc).__name__}).", file=sys.stderr)
        return 1

    try:
        summary = sync_annotation_quotas(db, confirm=args.confirm)
    except Exception as exc:
        print(f"ERROR: Quota reconciliation failed: {exc}", file=sys.stderr)
        return 1
    mode = "APPLIED" if not summary["dry_run"] else "DRY-RUN"
    print(
        f"[{mode}] users_checked={summary['users_checked']} "
        f"lectures_checked={summary['lectures_checked']} "
        f"user_docs_needing_sync={summary['user_docs_needing_sync']} "
        f"lecture_docs_needing_sync={summary['lecture_docs_needing_sync']} "
        f"stale_user_docs_reconciled={summary['stale_user_docs_reconciled']} "
        f"stale_lecture_docs_reconciled={summary['stale_lecture_docs_reconciled']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
