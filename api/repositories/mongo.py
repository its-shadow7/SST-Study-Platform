"""MongoDB Atlas repository adapter implementing RepositoryBundle."""
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from bson import ObjectId
from pymongo import ReturnDocument

from api.core.database import in_memory_store
from api.repositories.base import RepositoryBundle
from api.repositories.collections import Collections
from api.schemas.note import extract_term_number

logger = logging.getLogger("api.repositories.mongo")


def _id_query(raw_id: str) -> Dict[str, Any]:
    """Matches either MongoDB ObjectId or string _id safely."""
    try:
        oid = ObjectId(raw_id)
        return {"$or": [{"_id": oid}, {"_id": raw_id}]}
    except Exception:
        return {"_id": raw_id}


def _author_lookup_stages() -> List[dict]:
    """Shared MongoDB aggregation stages joining author username, avatar, and role."""
    return [
        {
            "$lookup": {
                "from": Collections.USERS,
                "let": {"c_user_id": "$user_id"},
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$or": [
                                    {"$eq": [{"$toString": "$_id"}, "$$c_user_id"]},
                                    {"$eq": ["$_id", "$$c_user_id"]},
                                ]
                            }
                        }
                    },
                    {"$project": {"_id": 0, "username": 1, "avatar_url": 1, "role": 1}},
                ],
                "as": "author",
            }
        },
        {
            "$unwind": {
                "path": "$author",
                "preserveNullAndEmptyArrays": True,
            }
        },
        {
            "$project": {
                "_id": 0,
                "id": {"$toString": "$_id"},
                "note_id": 1,
                "user_id": 1,
                "content": 1,
                "parent_id": 1,
                "score": {"$ifNull": ["$score", 0]},
                "upvoted_by": {"$ifNull": ["$upvoted_by", []]},
                "downvoted_by": {"$ifNull": ["$downvoted_by", []]},
                "status": {"$ifNull": ["$status", "published"]},
                "moderation_reasons": {"$ifNull": ["$moderation_reasons", []]},
                "reported_by": {"$ifNull": ["$reported_by", []]},
                "created_at": 1,
                "updated_at": 1,
                "username": "$author.username",
                "avatar_url": "$author.avatar_url",
                "author_role": {"$ifNull": ["$author.role", "student"]},
            }
        },
    ]


class _MongoUsersRepo:
    def __init__(self, db):
        self._db = db
        self._col = db[Collections.USERS]
        self._sessions = db[Collections.SESSIONS]

    def _normalize(self, doc: Optional[dict]) -> Optional[dict]:
        if not doc:
            return None
        doc["user_id"] = str(doc["_id"])
        return doc

    def get_by_sub(self, google_sub: str) -> Optional[dict]:
        return self._normalize(self._col.find_one({"google_sub_id": google_sub}))

    def get_by_id(self, user_id: str) -> Optional[dict]:
        return self._normalize(self._col.find_one(_id_query(user_id)))

    def get_by_username(self, username: str) -> Optional[dict]:
        return self._normalize(self._col.find_one({"username": username.strip().lower()}))

    def _unique_username(self, email: str, exclude_id: Any = None) -> str:
        base = re.sub(r"[^a-zA-Z0-9_]", "_", email.split("@")[0]).lower()[:24]
        candidate = base
        count = 1
        while True:
            query: Dict[str, Any] = {"username": candidate}
            if exclude_id is not None:
                query["_id"] = {"$ne": exclude_id}
            if not self._col.find_one(query):
                return candidate
            candidate = f"{base}_{count}"
            count += 1

    def upsert_on_login(
        self,
        sub: str,
        email: str,
        display_name: str,
        avatar_url: Optional[str],
        batch_info: Dict[str, Any],
        is_special: bool,
    ) -> dict:
        now_iso = datetime.now(timezone.utc).isoformat()
        existing = self._col.find_one({"google_sub_id": sub})
        is_first_login = existing is None
        needs_setup = is_special and is_first_login

        if not existing:
            username = self._unique_username(email)
            active_term = 1
            resolved_avatar = avatar_url
            bio = None
        else:
            username = existing.get("username") or self._unique_username(email, existing["_id"])
            active_term = existing.get("active_term", 1)
            resolved_avatar = existing.get("avatar_url") or avatar_url
            bio = existing.get("bio")
            needs_setup = existing.get("needs_profile_setup", False)

        self._col.update_one(
            {"google_sub_id": sub},
            {
                "$set": {
                    "email": email,
                    "display_name": display_name,
                    "username": username,
                    "active_term": active_term,
                    "avatar_url": resolved_avatar,
                    "bio": bio,
                    "status": "active",
                    "batch_year": batch_info.get("batch_year"),
                    "year_of_study": batch_info.get("year_of_study"),
                    "max_allowed_term": batch_info.get("max_allowed_term"),
                    "is_special": is_special,
                    "updated_at": now_iso,
                },
                "$setOnInsert": {
                    "google_sub_id": sub,
                    "created_at": now_iso,
                    "needs_profile_setup": needs_setup,
                },
            },
            upsert=True,
        )
        doc = self._col.find_one({"google_sub_id": sub})
        return self._normalize(doc)  # type: ignore[return-value]

    def update_profile(self, user_id: str, updates: Dict[str, Any]) -> dict:
        target = self._col.find_one(_id_query(user_id))
        if not target:
            raise KeyError(user_id)

        if "username" in updates and updates["username"]:
            clean_uname = updates["username"].strip().lower()
            existing = self._col.find_one({"username": clean_uname})
            if existing and str(existing["_id"]) != str(target["_id"]):
                raise ValueError("Username is already taken. Please choose another.")
            updates["username"] = clean_uname

        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._col.update_one({"_id": target["_id"]}, {"$set": updates})
        return self._normalize(self._col.find_one({"_id": target["_id"]}))  # type: ignore[return-value]

    def delete_cascade(self, user_id: str, raw_id: Any = None) -> None:
        self._db[Collections.BOOKMARKS].delete_many({"user_id": user_id})
        self._db[Collections.SCRATCHPADS].delete_many({"user_id": user_id})
        self._db[Collections.QUIZ_ATTEMPTS].delete_many({"user_id": user_id})
        self._sessions.delete_many({"user_id": user_id})
        if raw_id is not None:
            self._col.delete_one({"_id": raw_id})
        else:
            self._col.delete_one(_id_query(user_id))

    def create_session(self, user_id: str, refresh_hash: str, expires_at: datetime) -> None:
        now_utc = datetime.now(timezone.utc)
        self._sessions.insert_one({
            "user_id": user_id,
            "refresh_token_hash": refresh_hash,
            "created_at": now_utc,
            "last_used_at": now_utc,
            "expires_at": expires_at,
            "revoked_at": None,
        })

    def get_active_session(self, refresh_hash: str) -> Optional[dict]:
        session = self._sessions.find_one({"refresh_token_hash": refresh_hash, "revoked_at": None})
        if not session:
            return None
        sess_exp = session.get("expires_at")
        if sess_exp:
            if sess_exp.tzinfo is None:
                sess_exp = sess_exp.replace(tzinfo=timezone.utc)
            if sess_exp < datetime.now(timezone.utc):
                return None
        return session

    def rotate_session(self, old_hash: str, new_hash: str, new_expires: datetime) -> None:
        now_utc = datetime.now(timezone.utc)
        self._sessions.update_one(
            {"refresh_token_hash": old_hash, "revoked_at": None},
            {"$set": {"refresh_token_hash": new_hash, "last_used_at": now_utc, "expires_at": new_expires}},
        )

    def revoke_session(self, refresh_hash: str) -> None:
        self._sessions.update_one(
            {"refresh_token_hash": refresh_hash},
            {"$set": {"revoked_at": datetime.now(timezone.utc)}},
        )


class _MongoBookmarksRepo:
    def __init__(self, db):
        self._col = db[Collections.BOOKMARKS]

    def list_for_user(self, user_id: str) -> List[dict]:
        return [
            {"note_id": doc["note_id"], "created_at": doc.get("created_at", "")}
            for doc in self._col.find({"user_id": user_id}).sort("created_at", -1)
        ]

    def add(self, user_id: str, note_id: str) -> bool:
        now_str = datetime.now(timezone.utc).isoformat()
        res = self._col.update_one(
            {"user_id": user_id, "note_id": note_id},
            {"$setOnInsert": {"user_id": user_id, "note_id": note_id, "created_at": now_str}},
            upsert=True,
        )
        return bool(res.upserted_id)

    def remove(self, user_id: str, note_id: str) -> None:
        self._col.delete_one({"user_id": user_id, "note_id": note_id})


class _MongoNotesRepo:
    def __init__(self, db):
        self._col = db[Collections.NOTES]

    def list_notes(
        self,
        max_allowed_term: Optional[int] = None,
        include_drafts: bool = False,
        legacy_published_only: bool = False,
    ) -> List[dict]:
        if legacy_published_only:
            docs = list(self._col.find({"status": "published"}, {"_id": 0}))
            return docs

        query: Dict[str, Any] = {}
        if not include_drafts:
            query["approval_status"] = "approved"
        if max_allowed_term is not None:
            query["term_number"] = {"$lte": max_allowed_term}

        cursor = self._col.find(
            query, {"_id": 0, "sections": 0, "quiz": 0}
        ).sort([("term_number", 1), ("subject_code", 1), ("note_id", 1)])

        notes_list: List[dict] = []
        for doc in cursor:
            if not doc.get("term_number"):
                doc["term_number"] = extract_term_number(doc.get("term", ""))
            notes_list.append(doc)

        # Include fixture-seeded in-memory notes not yet present in MongoDB
        seen = {n["note_id"] for n in notes_list}
        for item in in_memory_store.list_notes(
            max_allowed_term=max_allowed_term,
            include_drafts=include_drafts,
        ):
            if item["note_id"] not in seen:
                notes_list.append(item)

        return notes_list

    def get_by_id(self, note_id: str) -> Optional[dict]:
        doc = self._col.find_one({"note_id": note_id}, {"_id": 0})
        if doc:
            return doc
        fallback = in_memory_store.get_note(note_id)
        return dict(fallback) if fallback else None

    def exists(self, note_id: str) -> bool:
        return self._col.count_documents({"note_id": note_id}) > 0 or in_memory_store.get_note(note_id) is not None

    def create(self, note_data: dict) -> dict:
        note_id = note_data["note_id"]
        if self._col.find_one({"note_id": note_id}):
            raise KeyError(note_id)
        payload = dict(note_data)
        self._col.insert_one(payload)
        payload.pop("_id", None)
        in_memory_store.save_note(dict(payload))
        return payload

    def upsert(self, note_id: str, note_data: dict) -> dict:
        payload = dict(note_data)
        payload["note_id"] = note_id
        self._col.update_one({"note_id": note_id}, {"$set": payload}, upsert=True)
        payload.pop("_id", None)
        in_memory_store.save_note(dict(payload))
        return payload

    def delete(self, note_id: str) -> bool:
        res = self._col.delete_one({"note_id": note_id})
        mem_deleted = in_memory_store.delete_note(note_id)
        return res.deleted_count > 0 or mem_deleted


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
        if action == "upvote":
            doc = self._col.find_one_and_update(
                {**id_filter, "upvoted_by": user_id},
                {"$pull": {"upvoted_by": user_id}, "$inc": {"score": -1}},
                return_document=ReturnDocument.AFTER,
            )
            if doc:
                return (None, doc.get("score", 0))
            doc = self._col.find_one_and_update(
                {**id_filter, "downvoted_by": user_id},
                {"$pull": {"downvoted_by": user_id}, "$addToSet": {"upvoted_by": user_id}, "$inc": {"score": 2}},
                return_document=ReturnDocument.AFTER,
            )
            if doc:
                return ("upvote", doc.get("score", 0))
            doc = self._col.find_one_and_update(
                {**id_filter, "upvoted_by": {"$ne": user_id}, "downvoted_by": {"$ne": user_id}},
                {"$addToSet": {"upvoted_by": user_id}, "$inc": {"score": 1}},
                return_document=ReturnDocument.AFTER,
            )
            if doc:
                return ("upvote", doc.get("score", 0))
            return None

        doc = self._col.find_one_and_update(
            {**id_filter, "downvoted_by": user_id},
            {"$pull": {"downvoted_by": user_id}, "$inc": {"score": 1}},
            return_document=ReturnDocument.AFTER,
        )
        if doc:
            return (None, doc.get("score", 0))
        doc = self._col.find_one_and_update(
            {**id_filter, "upvoted_by": user_id},
            {"$pull": {"upvoted_by": user_id}, "$addToSet": {"downvoted_by": user_id}, "$inc": {"score": -2}},
            return_document=ReturnDocument.AFTER,
        )
        if doc:
            return ("downvote", doc.get("score", 0))
        doc = self._col.find_one_and_update(
            {**id_filter, "upvoted_by": {"$ne": user_id}, "downvoted_by": {"$ne": user_id}},
            {"$addToSet": {"downvoted_by": user_id}, "$inc": {"score": -1}},
            return_document=ReturnDocument.AFTER,
        )
        if doc:
            return ("downvote", doc.get("score", 0))
        return None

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
        target = self._col.find_one(query)
        if not target:
            raise KeyError(comment_id)

        reported_by = list(target.get("reported_by", []))
        report_history = list(target.get("report_history", []))
        was_quarantined = target.get("status") == "quarantined"

        if user_id in reported_by:
            target["id"] = str(target["_id"])
            return target, False

        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()
        window_threshold = now_utc - timedelta(hours=window_hours)

        new_entry = {"user_id": user_id, "reason": reason, "reported_at": now_iso}
        report_history.append(new_entry)

        recent_unique = set()
        for r in report_history:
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

        is_quarantined = len(recent_unique) >= threshold
        reasons_to_add = [reason]
        update_set: Dict[str, Any] = {"updated_at": now_iso}

        if is_quarantined:
            update_set["status"] = "quarantined"
            quarantine_reason = f"auto_quarantine: {len(recent_unique)} distinct reports within {window_hours}h"
            reasons_to_add.append(quarantine_reason)
        elif target.get("status", "published") == "published":
            update_set["status"] = "reported"

        updated = self._col.find_one_and_update(
            query,
            {
                "$addToSet": {
                    "reported_by": user_id,
                    "moderation_reasons": {"$each": reasons_to_add},
                },
                "$push": {"report_history": new_entry},
                "$set": update_set,
            },
            return_document=ReturnDocument.AFTER,
        )
        updated["id"] = str(updated["_id"])
        newly_quarantined = (not was_quarantined) and is_quarantined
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

    def get_user_comment_stats(self, user_id: str) -> Tuple[int, int, List[dict]]:
        comments = list(
            self._col.find({"user_id": user_id, "status": "published"}).sort("created_at", -1)
        )
        total_comments = len(comments)
        total_upvotes = sum(c.get("score", 0) for c in comments)
        recent = [
            {
                "id": str(c["_id"]),
                "note_id": c.get("note_id", "general"),
                "content": c.get("content", "")[:120],
                "score": c.get("score", 0),
                "created_at": c.get("created_at", ""),
            }
            for c in comments[:5]
        ]
        return total_comments, total_upvotes, recent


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


class _MongoQuizzesRepo:
    def __init__(self, db):
        self._col = db[Collections.QUIZ_ATTEMPTS]

    def get_attempt(self, user_id: str, note_id: str) -> Optional[dict]:
        return self._col.find_one({"user_id": user_id, "note_id": note_id})

    def save_attempt(self, user_id: str, note_id: str, data: dict) -> dict:
        self._col.update_one(
            {"user_id": user_id, "note_id": note_id},
            {"$set": data},
            upsert=True,
        )
        return data

    def delete_attempt(self, user_id: str, note_id: str) -> bool:
        res = self._col.delete_one({"user_id": user_id, "note_id": note_id})
        return res.deleted_count > 0

    def get_user_stats(self, user_id: str) -> dict:
        attempts = list(self._col.find({"user_id": user_id}))
        total_attempted = len(attempts)
        total_completed = sum(1 for a in attempts if a.get("is_completed"))
        total_questions = sum(a.get("total_questions", 0) for a in attempts)
        total_correct = sum(a.get("score", 0) for a in attempts)
        accuracy = round((total_correct / total_questions) * 100) if total_questions > 0 else 0
        return {
            "quizzes_attempted": total_attempted,
            "quizzes_completed": total_completed,
            "total_questions_answered": total_questions,
            "total_correct": total_correct,
            "accuracy": accuracy,
        }


class _MongoScratchpadsRepo:
    def __init__(self, db):
        self._col = db[Collections.SCRATCHPADS]

    def get(self, user_id: str, note_id: str) -> Optional[dict]:
        doc = self._col.find_one({"user_id": user_id, "note_id": note_id})
        if not doc:
            return None
        return {
            "id": str(doc["_id"]),
            "user_id": doc.get("user_id", user_id),
            "note_id": doc.get("note_id", note_id),
            "content": doc.get("content", ""),
            "updated_at": doc.get("updated_at"),
        }

    def upsert(self, user_id: str, note_id: str, content: str) -> dict:
        now_dt = datetime.now(timezone.utc)
        res = self._col.find_one_and_update(
            {"user_id": user_id, "note_id": note_id},
            {
                "$set": {"content": content, "updated_at": now_dt},
                "$setOnInsert": {"user_id": user_id, "note_id": note_id, "created_at": now_dt},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return {
            "id": str(res["_id"]),
            "user_id": res["user_id"],
            "note_id": res["note_id"],
            "content": res.get("content", ""),
            "updated_at": res.get("updated_at"),
        }

    def list_note_ids_for_user(self, user_id: str) -> List[str]:
        cursor = self._col.find(
            {"user_id": user_id, "content": {"$nin": ["", None]}},
            {"note_id": 1, "_id": 0},
        )
        return sorted({doc["note_id"] for doc in cursor if doc.get("note_id")})


def build_mongo_repositories(db) -> RepositoryBundle:
    """Builds a RepositoryBundle backed by the provided PyMongo database."""
    return RepositoryBundle(
        users=_MongoUsersRepo(db),
        bookmarks=_MongoBookmarksRepo(db),
        notes=_MongoNotesRepo(db),
        comments=_MongoCommentsRepo(db),
        notifications=_MongoNotificationsRepo(db),
        quizzes=_MongoQuizzesRepo(db),
        scratchpads=_MongoScratchpadsRepo(db),
    )
