"""MongoDB comments, moderation, and notifications repository implementations."""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from pymongo import ReturnDocument

from api.repositories.collections import Collections
from api.repositories.mongo.common import _author_lookup_stages, _id_query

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

        doc = self._col.find_one_and_update(
            id_filter,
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
        target = self._col.find_one(query)
        if not target:
            return None
        if not is_privileged and str(target.get("user_id")) != str(user_id):
            raise PermissionError("You can only delete your own comments.")

        has_children = self._col.count_documents({"parent_id": comment_id, "status": {"$ne": "deleted"}}) > 0
        if has_children:
            now_iso = datetime.now(timezone.utc).isoformat()
            self._col.update_one(query, {"$set": {"content": "[Deleted]", "updated_at": now_iso}})
            return "redacted"
        self._col.delete_one(query)
        return "deleted"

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

        # Step 1: Atomically record reporter & history only if user hasn't reported yet
        updated = self._col.find_one_and_update(
            {**query, "reported_by": {"$ne": user_id}},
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
            if not existing:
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
                {**query, "status": {"$ne": "quarantined"}},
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
            {"$sort": {"updated_at": -1, "created_at": -1}},
            *_author_lookup_stages(),
        ]
        return list(self._col.aggregate(pipeline))

    def resolve_moderation(self, comment_id: str, action: str) -> dict:
        query = _id_query(comment_id)
        now_iso = datetime.now(timezone.utc).isoformat()
        if action == "approve":
            update = {
                "$set": {
                    "status": "published",
                    "reported_by": [],
                    "report_history": [],
                    "moderation_reasons": [],
                    "updated_at": now_iso,
                }
            }
        elif action == "delete":
            update = {
                "$set": {
                    "status": "deleted",
                    "content": "[Deleted]",
                    "updated_at": now_iso,
                }
            }
        else:
            raise ValueError(action)

        updated = self._col.find_one_and_update(query, update, return_document=ReturnDocument.AFTER)
        if not updated:
            raise KeyError(comment_id)
        updated["id"] = str(updated["_id"])
        return updated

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
        for doc in self._logs.find().sort("created_at", -1).limit(limit):
            doc["id"] = str(doc.get("_id") or doc.get("id"))
            doc.pop("_id", None)
            logs.append(doc)
        return logs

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
                            "let": {"nid": "$_clean_note_id"},
                            "pipeline": [
                                {
                                    "$match": {
                                        "$expr": {
                                            "$eq": [
                                                {
                                                    "$toLower": {
                                                        "$trim": {
                                                            "input": {"$ifNull": ["$note_id", ""]}
                                                        }
                                                    }
                                                },
                                                "$$nid",
                                            ]
                                        }
                                    }
                                },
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
