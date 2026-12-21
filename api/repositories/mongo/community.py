"""MongoDB comments, moderation, and notifications repository implementations."""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from bson import ObjectId
from pymongo import ReturnDocument

from api.core.config import settings
from api.repositories.collections import Collections
from api.repositories.mongo.common import (
    _author_lookup_stages,
    _id_query,
    is_transactions_unsupported_error,
)
from api.repositories.pagination import (
    decode_comment_cursor,
    decode_keyset_cursor,
    encode_comment_cursor,
    encode_keyset_cursor,
)

logger = logging.getLogger("api.repositories.mongo")


class _MongoCommentsRepo:
    def __init__(self, db):
        self._db = db
        self._col = db[Collections.COMMENTS]
        self._logs = db[Collections.MODERATION_LOGS]

    def list_for_note(self, note_id: str, sort: str = "top") -> List[dict]:
        sort_stage = (
            {"$sort": {"score": -1, "created_at": -1}}
            if sort == "top"
            else {"$sort": {"created_at": -1}}
        )
        pipeline = [
            {
                "$match": {
                    "note_id": note_id,
                    "$or": [
                        {"status": {"$in": ["published", "reported"]}},
                        {"status": {"$exists": False}},
                    ],
                }
            },
            sort_stage,
            *_author_lookup_stages(),
        ]
        return list(self._col.aggregate(pipeline))

    @staticmethod
    def _raw_cursor_id(raw_id: str) -> Any:
        try:
            return ObjectId(raw_id)
        except Exception:
            return raw_id

    @staticmethod
    def _visible_status_filter() -> dict:
        return {
            "$or": [
                {"status": {"$in": ["published", "reported"]}},
                {"status": {"$exists": False}},
            ]
        }

    def _fetch_bounded_replies(
        self, note_id: str, parent_ids: List[str], per_parent_limit: int
    ) -> Tuple[List[dict], Dict[str, int], Dict[str, int]]:
        """
        Fetches up to `per_parent_limit` direct replies per parent_id and returns
        (reply_docs_with_authors, total_count_by_parent, loaded_count_by_parent).
        """
        if not parent_ids or per_parent_limit <= 0:
            return [], {}, {}

        pipeline = [
            {
                "$match": {
                    "note_id": note_id,
                    "parent_id": {"$in": parent_ids},
                    **self._visible_status_filter(),
                }
            },
            {
                "$group": {
                    "_id": "$parent_id",
                    "total_count": {"$sum": 1},
                    "items": {
                        "$topN": {
                            "n": per_parent_limit,
                            "sortBy": {"created_at": 1, "_id": 1},
                            "output": "$$ROOT",
                        }
                    },
                }
            },
            {"$unwind": "$items"},
            {
                "$replaceRoot": {
                    "newRoot": {
                        "$mergeObjects": [
                            "$items",
                            {"_parent_total_count": "$total_count"},
                        ]
                    }
                }
            },
            {"$sort": {"created_at": 1, "_id": 1}},
            *_author_lookup_stages(extra_project={"_parent_total_count": 1}),
        ]
        reply_docs = list(self._col.aggregate(pipeline))
        total_by_parent: Dict[str, int] = {}
        loaded_by_parent: Dict[str, int] = {}
        for doc in reply_docs:
            pid = str(doc.get("parent_id") or "")
            ptotal = doc.pop("_parent_total_count", None)
            if pid:
                if ptotal is not None:
                    total_by_parent[pid] = int(ptotal)
                loaded_by_parent[pid] = loaded_by_parent.get(pid, 0) + 1
        return reply_docs, total_by_parent, loaded_by_parent

    def _enrich_reply_counts(
        self,
        note_id: str,
        docs: List[dict],
        loaded_by_parent: Dict[str, int],
        extra_ids: Optional[List[str]] = None,
        known_totals: Optional[Dict[str, int]] = None,
    ) -> None:
        """Annotates comments with direct `reply_count` and `has_more_replies` flags."""
        counts_map: Dict[str, int] = dict(known_totals or {})
        all_ids = list({d["id"] for d in docs} | set(extra_ids or []))
        missing_ids = [cid for cid in all_ids if cid not in counts_map]
        if missing_ids:
            counts_rows = list(
                self._col.aggregate(
                    [
                        {
                            "$match": {
                                "note_id": note_id,
                                "parent_id": {"$in": missing_ids},
                                **self._visible_status_filter(),
                            }
                        },
                        {"$group": {"_id": "$parent_id", "count": {"$sum": 1}}},
                    ]
                )
            )
            for r in counts_rows:
                counts_map[str(r["_id"])] = int(r.get("count", 0))
        for doc in docs:
            cid = doc["id"]
            total = counts_map.get(cid, 0)
            loaded = loaded_by_parent.get(cid, 0)
            doc["reply_count"] = total
            doc["has_more_replies"] = total > loaded

    def list_for_note_paginated(
        self,
        note_id: str,
        sort: str = "top",
        limit: int = 20,
        cursor: Optional[str] = None,
        reply_preview_limit: int = 3,
        target_comment_id: Optional[str] = None,
    ) -> Tuple[List[dict], Optional[str], bool]:
        base_match: Dict[str, Any] = {
            "note_id": note_id,
            "parent_id": None,
            **self._visible_status_filter(),
        }
        if cursor:
            c_data = decode_comment_cursor(cursor, sort)
            c_at = c_data["c"]
            c_oid = self._raw_cursor_id(c_data["id"])
            if sort == "top":
                sc = c_data["sc"]
                cursor_cond = {
                    "$or": [
                        {"score": {"$lt": sc}},
                        {"score": sc, "created_at": {"$lt": c_at}},
                        {"score": sc, "created_at": c_at, "_id": {"$lt": c_oid}},
                    ]
                }
            else:
                cursor_cond = {
                    "$or": [
                        {"created_at": {"$lt": c_at}},
                        {"created_at": c_at, "_id": {"$lt": c_oid}},
                    ]
                }
            match_stage: Dict[str, Any] = {"$and": [base_match, cursor_cond]}
        else:
            match_stage = base_match

        sort_stage = (
            {"$sort": {"score": -1, "created_at": -1, "_id": -1}}
            if sort == "top"
            else {"$sort": {"created_at": -1, "_id": -1}}
        )
        roots = list(
            self._col.aggregate(
                [
                    {"$match": match_stage},
                    sort_stage,
                    {"$limit": limit + 1},
                    *_author_lookup_stages(),
                ]
            )
        )
        has_more = len(roots) > limit
        page_roots = roots[:limit]
        next_cursor = encode_comment_cursor(sort, page_roots[-1]) if has_more and page_roots else None

        root_ids = [r["id"] for r in page_roots]
        lvl1_replies, total_map, loaded_map = self._fetch_bounded_replies(
            note_id, root_ids, reply_preview_limit
        )
        lvl1_ids = [r["id"] for r in lvl1_replies]
        lvl2_replies, total_map_2, loaded_map_2 = self._fetch_bounded_replies(
            note_id, lvl1_ids, min(reply_preview_limit, 2)
        )
        loaded_map.update(loaded_map_2)
        total_map.update(total_map_2)

        combined: List[dict] = []
        seen_ids: Set[str] = set()
        for doc in (*page_roots, *lvl1_replies, *lvl2_replies):
            if doc["id"] not in seen_ids:
                seen_ids.add(doc["id"])
                combined.append(doc)

        # Deep-link support: ensure target comment and its ancestor chain are present on page 1
        if not cursor and target_comment_id and target_comment_id not in seen_ids:
            chain_raw: List[dict] = []
            visited: Set[str] = set()
            curr_id: Optional[str] = target_comment_id
            for _ in range(20):
                if not curr_id or curr_id in seen_ids or curr_id in visited:
                    break
                visited.add(curr_id)
                found = self._col.find_one(_id_query(curr_id))
                if not found or found.get("note_id") != note_id:
                    chain_raw.clear()
                    break
                st = found.get("status", "published")
                if st not in ("published", "reported"):
                    chain_raw.clear()
                    break
                chain_raw.append(found)
                curr_id = found.get("parent_id")

            if chain_raw:
                chain_oids = [d["_id"] for d in chain_raw]
                enriched = list(
                    self._col.aggregate(
                        [
                            {"$match": {"_id": {"$in": chain_oids}}},
                            {"$sort": {"created_at": 1, "_id": 1}},
                            *_author_lookup_stages(),
                        ]
                    )
                )
                for doc in enriched:
                    if doc["id"] not in seen_ids:
                        seen_ids.add(doc["id"])
                        combined.append(doc)
                        pid = doc.get("parent_id")
                        if pid:
                            loaded_map[pid] = loaded_map.get(pid, 0) + 1

        # Pre-seed 0 for roots and lvl1 parents that were queried (so empty reply sets skip extra aggregation)
        known_totals: Dict[str, int] = {pid: 0 for pid in (*root_ids, *lvl1_ids)}
        known_totals.update(total_map)
        self._enrich_reply_counts(note_id, combined, loaded_map, known_totals=known_totals)
        return combined, next_cursor, has_more

    def list_replies_paginated(
        self,
        note_id: str,
        parent_id: str,
        limit: int = 20,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], Optional[str], bool]:
        base_match: Dict[str, Any] = {
            "note_id": note_id,
            "parent_id": parent_id,
            **self._visible_status_filter(),
        }
        if cursor:
            c_data = decode_comment_cursor(cursor, "replies")
            c_at = c_data["c"]
            c_oid = self._raw_cursor_id(c_data["id"])
            cursor_cond = {
                "$or": [
                    {"created_at": {"$gt": c_at}},
                    {"created_at": c_at, "_id": {"$gt": c_oid}},
                ]
            }
            match_stage: Dict[str, Any] = {"$and": [base_match, cursor_cond]}
        else:
            match_stage = base_match

        rows = list(
            self._col.aggregate(
                [
                    {"$match": match_stage},
                    {"$sort": {"created_at": 1, "_id": 1}},
                    {"$limit": limit + 1},
                    *_author_lookup_stages(),
                ]
            )
        )
        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = encode_comment_cursor("replies", page[-1]) if has_more and page else None
        self._enrich_reply_counts(note_id, page, {})
        return page, next_cursor, has_more

    def get_by_id(self, comment_id: str) -> Optional[dict]:
        doc = self._col.find_one(_id_query(comment_id))
        if not doc:
            return None
        doc["id"] = str(doc["_id"])
        return doc

    def create(
        self,
        note_id: str,
        user_id: str,
        content: str,
        parent_id: Optional[str],
        status: str,
        moderation_reasons: List[str],
    ) -> dict:
        now_iso = datetime.now(timezone.utc).isoformat()
        doc = {
            "note_id": note_id,
            "user_id": user_id,
            "content": content,
            "parent_id": parent_id,
            "score": 0,
            "upvoted_by": [],
            "downvoted_by": [],
            "status": status,
            "moderation_reasons": moderation_reasons,
            "reported_by": [],
            "report_history": [],
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        res = self._col.insert_one(doc)
        doc["id"] = str(res.inserted_id)
        return doc

    def vote(self, comment_id: str, user_id: str, action: str) -> Optional[Tuple[Optional[str], int]]:
        id_filter = _id_query(comment_id)
        now_iso = datetime.now(timezone.utc).isoformat()
        upvotes_arr = {"$ifNull": ["$upvoted_by", []]}
        downvotes_arr = {"$ifNull": ["$downvoted_by", []]}
        remove_from_up = {
            "$filter": {
                "input": upvotes_arr,
                "as": "uid",
                "cond": {"$ne": ["$$uid", user_id]},
            }
        }
        remove_from_down = {
            "$filter": {
                "input": downvotes_arr,
                "as": "uid",
                "cond": {"$ne": ["$$uid", user_id]},
            }
        }

        if action == "upvote":
            next_up = {
                "$cond": [
                    {"$in": [user_id, upvotes_arr]},
                    remove_from_up,
                    {"$setUnion": [upvotes_arr, [user_id]]},
                ]
            }
            next_down = remove_from_down
        else:
            next_down = {
                "$cond": [
                    {"$in": [user_id, downvotes_arr]},
                    remove_from_down,
                    {"$setUnion": [downvotes_arr, [user_id]]},
                ]
            }
            next_up = remove_from_up

        vote_filter = {"$and": [id_filter, self._visible_status_filter()]}
        doc = self._col.find_one_and_update(
            vote_filter,
            [
                {
                    "$set": {
                        "upvoted_by": next_up,
                        "downvoted_by": next_down,
                        "updated_at": now_iso,
                    }
                },
                {
                    "$set": {
                        "score": {
                            "$subtract": [
                                {"$size": "$upvoted_by"},
                                {"$size": "$downvoted_by"},
                            ]
                        }
                    }
                },
            ],
            return_document=ReturnDocument.AFTER,
        )
        if not doc:
            return None
        if user_id in doc.get("upvoted_by", []):
            resulting_vote: Optional[str] = "upvote"
        elif user_id in doc.get("downvoted_by", []):
            resulting_vote = "downvote"
        else:
            resulting_vote = None
        return (resulting_vote, doc.get("score", 0))

    def delete(self, comment_id: str, user_id: str, is_privileged: bool = False) -> Optional[str]:
        query = _id_query(comment_id)

        def _tx(session=None) -> Optional[str]:
            target = self._col.find_one(query, session=session)
            if not target:
                return None
            if not is_privileged and str(target.get("user_id")) != str(user_id):
                raise PermissionError("You can only delete your own comments.")

            has_children = (
                self._col.count_documents(
                    {"parent_id": comment_id, "status": {"$ne": "deleted"}},
                    session=session,
                )
                > 0
            )
            now_iso = datetime.now(timezone.utc).isoformat()
            if has_children:
                self._col.update_one(
                    query,
                    {"$set": {"content": "[Deleted]", "updated_at": now_iso}},
                    session=session,
                )
                return "redacted"
            self._col.delete_one(query, session=session)
            return "deleted"

        client = getattr(self._db, "client", None)
        start_session = getattr(client, "start_session", None)
        if callable(start_session):
            try:
                with start_session() as mongo_session:
                    return mongo_session.with_transaction(_tx)
            except Exception as exc:
                if is_transactions_unsupported_error(exc):
                    raise RuntimeError(
                        "MongoDB multi-document transactions are required for race-safe comment "
                        "deletion. Configure MongoDB as a replica set (e.g., Atlas or single-node "
                        "--replSet rs0)."
                    ) from exc
                raise
        if settings.is_production:
            raise RuntimeError(
                "MongoDB multi-document transactions are required for race-safe comment "
                "deletion in production."
            )
        return _tx(None)

    def report(
        self,
        comment_id: str,
        user_id: str,
        reason: str,
        threshold: int,
        window_hours: int,
    ) -> Tuple[dict, bool]:
        query = _id_query(comment_id)
        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()
        new_entry = {"user_id": user_id, "reason": reason, "reported_at": now_iso}

        # Step 1: Atomically record reporter & history only if visible & user hasn't reported yet.
        # Use $and so `_id_query`'s `$or` and `_visible_status_filter`'s `$or` never overwrite each other.
        updated = self._col.find_one_and_update(
            {
                "$and": [
                    query,
                    {"reported_by": {"$ne": user_id}},
                    self._visible_status_filter(),
                ]
            },
            {
                "$addToSet": {
                    "reported_by": user_id,
                    "moderation_reasons": reason,
                },
                "$push": {"report_history": new_entry},
                "$set": {"updated_at": now_iso},
            },
            return_document=ReturnDocument.AFTER,
        )
        if updated is None:
            existing = self._col.find_one(query)
            if not existing or existing.get("status", "published") not in ("published", "reported"):
                raise KeyError(comment_id)
            existing["id"] = str(existing["_id"])
            return existing, False

        # Step 2: Evaluate auto-quarantine threshold from the post-write report_history
        window_threshold = now_utc - timedelta(hours=window_hours)
        recent_unique = set()
        for r in updated.get("report_history", []):
            rep_str = r.get("reported_at")
            rep_user = r.get("user_id")
            if not rep_str or not rep_user:
                continue
            try:
                rep_dt = datetime.fromisoformat(rep_str)
                if rep_dt.tzinfo is None:
                    rep_dt = rep_dt.replace(tzinfo=timezone.utc)
                if rep_dt >= window_threshold:
                    recent_unique.add(rep_user)
            except Exception:
                pass

        # Step 3: Atomically transition status; only the winning worker reports newly_quarantined=True
        newly_quarantined = False
        if len(recent_unique) >= threshold:
            quarantine_reason = f"auto_quarantine: {len(recent_unique)} distinct reports within {window_hours}h"
            promoted = self._col.find_one_and_update(
                {**query, "status": {"$in": ["published", "reported"]}},
                {
                    "$set": {"status": "quarantined", "updated_at": now_iso},
                    "$addToSet": {"moderation_reasons": quarantine_reason},
                },
                return_document=ReturnDocument.AFTER,
            )
            if promoted is not None:
                updated = promoted
                newly_quarantined = True
            else:
                latest = self._col.find_one(query)
                if latest is not None:
                    updated = latest
        else:
            reported_doc = self._col.find_one_and_update(
                {**query, "status": "published"},
                {"$set": {"status": "reported", "updated_at": now_iso}},
                return_document=ReturnDocument.AFTER,
            )
            if reported_doc is not None:
                updated = reported_doc

        updated["id"] = str(updated["_id"])
        return updated, newly_quarantined

    def list_moderation_queue(self) -> List[dict]:
        pipeline = [
            {"$match": {"status": {"$in": ["quarantined", "reported"]}}},
            {"$sort": {"updated_at": -1, "created_at": -1, "_id": -1}},
            *_author_lookup_stages(),
        ]
        return list(self._col.aggregate(pipeline))

    def list_moderation_queue_paginated(
        self,
        status: Optional[str] = None,
        limit: int = 25,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], int, Optional[str], bool]:
        statuses = [status] if status in ("reported", "quarantined") else ["quarantined", "reported"]
        base_match: Dict[str, Any] = {"status": {"$in": statuses}}
        total = int(self._col.count_documents(base_match))
        safe_limit = max(1, min(limit, 100))

        match_stage: Dict[str, Any] = dict(base_match)
        if cursor:
            c_data = decode_keyset_cursor(cursor, f"modq:{status or 'all'}")
            u_at = c_data.get("u")
            c_at = c_data.get("c")
            c_id = c_data.get("id")
            if (u_at is not None and not isinstance(u_at, str)) or not isinstance(c_at, str) or not isinstance(c_id, str) or not c_id:
                raise ValueError("Invalid moderation queue cursor.")
            raw_id = self._raw_cursor_id(c_id)
            if u_at is None:
                match_stage["$or"] = [
                    {"updated_at": None, "created_at": {"$lt": c_at}},
                    {"updated_at": None, "created_at": c_at, "_id": {"$lt": raw_id}},
                ]
            else:
                match_stage["$or"] = [
                    {"updated_at": {"$lt": u_at}},
                    {"updated_at": u_at, "created_at": {"$lt": c_at}},
                    {"updated_at": u_at, "created_at": c_at, "_id": {"$lt": raw_id}},
                    {"updated_at": None},
                ]

        pipeline = [
            {"$match": match_stage},
            {"$sort": {"updated_at": -1, "created_at": -1, "_id": -1}},
            {"$limit": safe_limit + 1},
            *_author_lookup_stages(),
        ]
        docs = list(self._col.aggregate(pipeline))
        has_more = len(docs) > safe_limit
        page = docs[:safe_limit]
        next_cursor = (
            encode_keyset_cursor(
                f"modq:{status or 'all'}",
                {
                    "u": page[-1].get("updated_at") if page[-1].get("updated_at") is not None else None,
                    "c": str(page[-1].get("created_at") or ""),
                    "id": str(page[-1].get("id") or page[-1].get("_id") or ""),
                },
            )
            if has_more and page
            else None
        )
        return page, total, next_cursor, has_more

    def resolve_moderation(self, comment_id: str, action: str) -> Optional[dict]:
        query = _id_query(comment_id)
        now_iso = datetime.now(timezone.utc).isoformat()
        if action not in ("approve", "delete"):
            raise ValueError(action)

        if action == "approve":
            # Single-document atomic CAS update — safe without a multi-document transaction.
            cas_query = {**query, "status": {"$in": ["reported", "quarantined"]}}
            update = {
                "$set": {
                    "status": "published",
                    "reported_by": [],
                    "report_history": [],
                    "moderation_reasons": [],
                    "updated_at": now_iso,
                }
            }
            updated = self._col.find_one_and_update(
                cas_query, update, return_document=ReturnDocument.AFTER
            )
            if updated is None:
                if not self._col.find_one(query, {"_id": 1}):
                    raise KeyError(comment_id)
                return None
            updated["id"] = str(updated["_id"])
            return updated

        def _tx_delete(session=None) -> Optional[dict]:
            has_children = (
                self._col.count_documents(
                    {"parent_id": comment_id, "status": {"$ne": "deleted"}},
                    session=session,
                )
                > 0
            )
            cas_query = {
                **query,
                "status": {"$in": ["reported", "quarantined", "published"]},
                "moderated_deleted": {"$ne": True},
            }
            if has_children:
                update = {
                    "$set": {
                        "status": "published",
                        "content": "[Deleted]",
                        "reported_by": [],
                        "report_history": [],
                        "moderation_reasons": [],
                        "moderated_deleted": True,
                        "updated_at": now_iso,
                    }
                }
            else:
                update = {
                    "$set": {
                        "status": "deleted",
                        "content": "[Deleted]",
                        "reported_by": [],
                        "report_history": [],
                        "moderation_reasons": [],
                        "updated_at": now_iso,
                    }
                }

            updated = self._col.find_one_and_update(
                cas_query, update, return_document=ReturnDocument.AFTER, session=session
            )
            if updated is None:
                if not self._col.find_one(query, {"_id": 1}, session=session):
                    raise KeyError(comment_id)
                return None
            updated["id"] = str(updated["_id"])
            return updated

        client = getattr(self._db, "client", None)
        start_session = getattr(client, "start_session", None)
        if callable(start_session):
            try:
                with start_session() as mongo_session:
                    return mongo_session.with_transaction(_tx_delete)
            except Exception as exc:
                if is_transactions_unsupported_error(exc):
                    raise RuntimeError(
                        "MongoDB multi-document transactions are required for atomic moderation "
                        "deletion. Configure MongoDB as a replica set (e.g., Atlas or single-node "
                        "--replSet rs0)."
                    ) from exc
                raise
        if settings.is_production:
            raise RuntimeError(
                "MongoDB multi-document transactions are required for atomic moderation "
                "deletion in production."
            )
        return _tx_delete(None)

    def add_audit_log(
        self,
        action: str,
        comment_id: str,
        moderator_id: str,
        moderator_name: str,
        moderator_role: str,
        note_id: Optional[str] = None,
        comment_content: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        now_iso = datetime.now(timezone.utc).isoformat()
        doc = {
            "action": action,
            "comment_id": comment_id,
            "note_id": note_id,
            "comment_content": (comment_content[:150]) if comment_content else None,
            "moderator_id": moderator_id,
            "moderator_name": moderator_name,
            "moderator_role": moderator_role,
            "reason": reason,
            "created_at": now_iso,
        }
        try:
            res = self._logs.insert_one(doc)
            doc["id"] = str(res.inserted_id)
        except Exception as exc:
            logger.warning("Failed to insert moderation audit log: %s", exc)
            doc["id"] = f"audit_{comment_id}"
        doc.pop("_id", None)
        return doc

    def list_audit_logs(self, limit: int = 50) -> List[dict]:
        logs = []
        for doc in self._logs.find().sort([("created_at", -1), ("_id", -1)]).limit(limit):
            doc["id"] = str(doc.get("_id") or doc.get("id"))
            doc.pop("_id", None)
            logs.append(doc)
        return logs

    def list_audit_logs_paginated(
        self,
        limit: int = 50,
        cursor: Optional[str] = None,
    ) -> Tuple[List[dict], int, Optional[str], bool]:
        total = int(self._logs.count_documents({}))
        safe_limit = max(1, min(limit, 100))
        query: Dict[str, Any] = {}
        if cursor:
            c_data = decode_keyset_cursor(cursor, "modlog")
            c_at = c_data.get("c")
            c_id = c_data.get("id")
            if not isinstance(c_at, str) or not c_at or not isinstance(c_id, str) or not c_id:
                raise ValueError("Invalid audit log cursor.")
            raw_id = self._raw_cursor_id(c_id)
            query["$or"] = [
                {"created_at": {"$lt": c_at}},
                {"created_at": c_at, "_id": {"$lt": raw_id}},
            ]

        docs = list(
            self._logs.find(query)
            .sort([("created_at", -1), ("_id", -1)])
            .limit(safe_limit + 1)
        )
        has_more = len(docs) > safe_limit
        page = []
        for doc in docs[:safe_limit]:
            doc["id"] = str(doc.get("_id") or doc.get("id"))
            doc.pop("_id", None)
            page.append(doc)
        next_cursor = (
            encode_keyset_cursor("modlog", {"c": page[-1]["created_at"], "id": page[-1]["id"]})
            if has_more and page
            else None
        )
        return page, total, next_cursor, has_more

    def get_user_comment_stats(
        self,
        user_id: str,
        accessible_note_ids: Optional[Set[str]] = None,
        published_note_ids: Optional[Set[str]] = None,
        viewer_max_term: Optional[int] = None,
        viewer_is_elevated: bool = False,
    ) -> Tuple[int, int, List[dict]]:
        """
        Aggregates published comment totals, upvotes, and top-5 viewer-accessible
        recent comments inside MongoDB via a single pipeline ($lookup + $facet).
        """
        pipeline: List[dict] = [
            {"$match": {"user_id": user_id, "status": "published"}},
            {"$sort": {"created_at": -1}},
            {
                "$addFields": {
                    "_clean_note_id": {
                        "$toLower": {"$trim": {"input": {"$ifNull": ["$note_id", ""]}}}
                    }
                }
            },
        ]

        if published_note_ids is None or accessible_note_ids is None:
            pipeline.extend(
                [
                    {
                        "$lookup": {
                            "from": Collections.NOTES,
                            "localField": "_clean_note_id",
                            "foreignField": "note_id",
                            "pipeline": [
                                {
                                    "$project": {
                                        "_id": 0,
                                        "note_id": 1,
                                        "approval_status": 1,
                                        "term_number": 1,
                                    }
                                },
                            ],
                            "as": "_note_docs",
                        }
                    },
                    {"$set": {"_note": {"$arrayElemAt": ["$_note_docs", 0]}}},
                ]
            )

        if published_note_ids is not None:
            pub_match: dict = {
                "$match": {
                    "_clean_note_id": {"$in": [nid.strip().lower() for nid in published_note_ids]}
                }
            }
        else:
            pub_match = {"$match": {"_note.approval_status": "approved"}}

        if accessible_note_ids is not None:
            recent_match_stages: List[dict] = [
                {
                    "$match": {
                        "_clean_note_id": {
                            "$in": [nid.strip().lower() for nid in accessible_note_ids]
                        }
                    }
                }
            ]
        else:
            recent_filter: dict = {"_note": {"$ne": None}}
            if not viewer_is_elevated:
                recent_filter["_note.approval_status"] = "approved"
            if viewer_max_term is not None and not viewer_is_elevated:
                recent_filter["$expr"] = {
                    "$lte": [{"$ifNull": ["$_note.term_number", 1]}, viewer_max_term]
                }
            recent_match_stages = [{"$match": recent_filter}]

        pipeline.append(
            {
                "$facet": {
                    "totals": [
                        pub_match,
                        {
                            "$group": {
                                "_id": None,
                                "total_comments": {"$sum": 1},
                                "total_upvotes": {"$sum": {"$ifNull": ["$score", 0]}},
                            }
                        },
                    ],
                    "recent": [
                        *recent_match_stages,
                        {"$limit": 5},
                        {
                            "$project": {
                                "_id": 0,
                                "id": {"$toString": "$_id"},
                                "note_id": {"$ifNull": ["$note_id", "general"]},
                                "content": {
                                    "$substrCP": [{"$ifNull": ["$content", ""]}, 0, 120]
                                },
                                "score": {"$ifNull": ["$score", 0]},
                                "created_at": {"$ifNull": ["$created_at", ""]},
                            }
                        },
                    ],
                }
            }
        )

        facet_results = list(self._col.aggregate(pipeline))
        if not facet_results:
            return 0, 0, []
        facet = facet_results[0]
        totals_list = facet.get("totals") or []
        totals = totals_list[0] if totals_list else {}
        return (
            int(totals.get("total_comments", 0)),
            int(totals.get("total_upvotes", 0)),
            list(facet.get("recent") or []),
        )


class _MongoNotificationsRepo:
    def __init__(self, db):
        self._col = db[Collections.NOTIFICATIONS]

    def create(
        self,
        user_id: str,
        notif_type: str,
        title: str,
        message: str,
        link: Optional[str] = None,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            self._col.insert_one({
                "user_id": user_id,
                "type": notif_type,
                "title": title,
                "message": message,
                "link": link,
                "read": False,
                "created_at": now_iso,
            })
        except Exception as exc:
            logger.warning("Failed to save notification: %s", exc)

    def create_many(self, notifications: List[dict]) -> None:
        if not notifications:
            return
        now_iso = datetime.now(timezone.utc).isoformat()
        docs = [
            {
                "user_id": item["user_id"],
                "type": item["notif_type"],
                "title": item["title"],
                "message": item["message"],
                "link": item.get("link"),
                "read": False,
                "created_at": now_iso,
            }
            for item in notifications
        ]
        try:
            self._col.insert_many(docs, ordered=False)
        except Exception as exc:
            logger.warning("Failed to batch-save notifications: %s", exc)

    def list_for_user(self, user_id: str, limit: int = 20) -> Tuple[List[dict], int]:
        items = []
        for doc in self._col.find({"user_id": user_id}).sort("created_at", -1).limit(limit):
            doc["id"] = str(doc.get("_id") or doc.get("id"))
            doc.pop("_id", None)
            items.append(doc)
        unread = self._col.count_documents({"user_id": user_id, "read": False})
        return items, unread

    def mark_read(self, notif_id: str, user_id: str) -> bool:
        query = _id_query(notif_id)
        query["user_id"] = user_id
        res = self._col.update_one(query, {"$set": {"read": True}})
        return res.matched_count > 0

    def mark_all_read(self, user_id: str) -> int:
        res = self._col.update_many({"user_id": user_id, "read": False}, {"$set": {"read": True}})
        return res.modified_count
