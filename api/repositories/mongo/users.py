"""MongoDB users & refresh sessions repository implementation."""
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from api.repositories.collections import Collections
from api.repositories.mongo.common import _id_query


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

    def _unique_username(self, email: str, exclude_id: Any = None, start_count: int = 0) -> str:
        base = re.sub(r"[^a-zA-Z0-9_]", "_", email.split("@")[0]).lower()[:24] or "student"
        candidate = base if start_count == 0 else f"{base}_{start_count}"
        count = max(1, start_count + 1)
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
        max_attempts = 10
        start_count = 0

        for _ in range(max_attempts):
            existing = self._col.find_one({"google_sub_id": sub})
            if not existing:
                username = self._unique_username(email, start_count=start_count)
                needs_setup = bool(is_special)
                try:
                    self._col.update_one(
                        {"google_sub_id": sub},
                        {
                            "$set": {
                                "email": email,
                                "display_name": display_name,
                                "status": "active",
                                "batch_year": batch_info.get("batch_year"),
                                "year_of_study": batch_info.get("year_of_study"),
                                "max_allowed_term": batch_info.get("max_allowed_term"),
                                "is_special": is_special,
                                "updated_at": now_iso,
                            },
                            "$setOnInsert": {
                                "google_sub_id": sub,
                                "username": username,
                                "active_term": 1,
                                "avatar_url": avatar_url,
                                "bio": None,
                                "created_at": now_iso,
                                "needs_profile_setup": needs_setup,
                            },
                        },
                        upsert=True,
                    )
                    doc = self._col.find_one({"google_sub_id": sub})
                    return self._normalize(doc)  # type: ignore[return-value]
                except DuplicateKeyError:
                    start_count += 1
                    continue

            if existing.get("status") == "deletion_pending":
                raise ValueError("Account deletion is in progress. Please try again shortly.")

            resolved_avatar = existing.get("avatar_url") or avatar_url
            set_fields: Dict[str, Any] = {
                "email": email,
                "display_name": display_name,
                "active_term": existing.get("active_term", 1),
                "avatar_url": resolved_avatar,
                "bio": existing.get("bio"),
                "status": "active",
                "batch_year": batch_info.get("batch_year"),
                "year_of_study": batch_info.get("year_of_study"),
                "max_allowed_term": batch_info.get("max_allowed_term"),
                "is_special": is_special,
                "updated_at": now_iso,
            }
            if not existing.get("username"):
                set_fields["username"] = self._unique_username(
                    email, existing["_id"], start_count=start_count
                )

            try:
                self._col.update_one({"_id": existing["_id"]}, {"$set": set_fields})
                doc = self._col.find_one({"_id": existing["_id"]})
                return self._normalize(doc)  # type: ignore[return-value]
            except DuplicateKeyError:
                start_count += 1
                continue

        raise ValueError("Username conflict during account registration. Please try again.")

    def update_profile(self, user_id: str, updates: Dict[str, Any]) -> dict:
        target = self._col.find_one(_id_query(user_id))
        if not target:
            raise KeyError(user_id)

        payload = dict(updates)
        if "username" in payload and payload["username"]:
            clean_uname = payload["username"].strip().lower()
            existing = self._col.find_one({"username": clean_uname})
            if existing and str(existing["_id"]) != str(target["_id"]):
                raise ValueError("Username is already taken. Please choose another.")
            payload["username"] = clean_uname

        payload["updated_at"] = datetime.now(timezone.utc).isoformat()
        try:
            self._col.update_one({"_id": target["_id"]}, {"$set": payload})
        except DuplicateKeyError as exc:
            raise ValueError("Username is already taken. Please choose another.") from exc
        return self._normalize(self._col.find_one({"_id": target["_id"]}))  # type: ignore[return-value]

    def delete_cascade(self, user_id: str, raw_id: Any = None) -> None:
        """
        Idempotent 3-phase account deletion:
        1. Tombstone user (`status='deletion_pending'`) + preserve authored comment IDs,
           then immediately revoke all sessions so the account cannot authenticate.
        2. Clean up all private collections, comment votes/reports, leaf comments,
           parent comment anonymization, and moderation audit log references.
        3. Delete the user document only after all cleanup stages succeed.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        user_query = {"_id": raw_id} if raw_id is not None else _id_query(user_id)
        comments_col = self._db[Collections.COMMENTS]
        logs_col = self._db[Collections.MODERATION_LOGS]

        authored_docs = list(comments_col.find({"user_id": user_id}, {"_id": 1}))
        authored_ids = [str(d["_id"]) for d in authored_docs]

        tombstone_update: Dict[str, Any] = {
            "$set": {
                "status": "deletion_pending",
                "deletion_started_at": now_iso,
                "updated_at": now_iso,
            }
        }
        if authored_ids:
            tombstone_update["$addToSet"] = {
                "deletion_authored_comment_ids": {"$each": authored_ids}
            }
        self._col.update_one(user_query, tombstone_update)
        self._sessions.delete_many({"user_id": user_id})

        tombstone_doc = self._col.find_one(user_query, {"deletion_authored_comment_ids": 1})
        all_authored_ids = sorted(
            set(authored_ids) | set((tombstone_doc or {}).get("deletion_authored_comment_ids") or [])
        )

        self._db[Collections.BOOKMARKS].delete_many({"user_id": user_id})
        self._db[Collections.QUIZ_ATTEMPTS].delete_many({"user_id": user_id})
        self._db[Collections.NOTIFICATIONS].delete_many({"user_id": user_id})
        self._db[Collections.ANNOTATIONS].delete_many({"user_id": user_id})
        self._db[Collections.ANNOTATION_COLLECTIONS].delete_many({"user_id": user_id})
        self._db[Collections.ANNOTATION_QUOTAS].delete_many({"user_id": user_id})

        comments_col.update_many(
            {
                "$or": [
                    {"upvoted_by": user_id},
                    {"downvoted_by": user_id},
                    {"reported_by": user_id},
                    {"report_history.user_id": user_id},
                ]
            },
            [
                {
                    "$set": {
                        "upvoted_by": {
                            "$filter": {
                                "input": {"$ifNull": ["$upvoted_by", []]},
                                "as": "uid",
                                "cond": {"$ne": ["$$uid", user_id]},
                            }
                        },
                        "downvoted_by": {
                            "$filter": {
                                "input": {"$ifNull": ["$downvoted_by", []]},
                                "as": "uid",
                                "cond": {"$ne": ["$$uid", user_id]},
                            }
                        },
                        "reported_by": {
                            "$filter": {
                                "input": {"$ifNull": ["$reported_by", []]},
                                "as": "uid",
                                "cond": {"$ne": ["$$uid", user_id]},
                            }
                        },
                        "report_history": {
                            "$filter": {
                                "input": {"$ifNull": ["$report_history", []]},
                                "as": "entry",
                                "cond": {"$ne": ["$$entry.user_id", user_id]},
                            }
                        },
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
        )

        while True:
            remaining = list(comments_col.find({"user_id": user_id}, {"_id": 1}))
            if not remaining:
                break
            rem_ids = [str(d["_id"]) for d in remaining]
            parent_ids = set(
                comments_col.distinct(
                    "parent_id",
                    {"parent_id": {"$in": rem_ids}, "status": {"$ne": "deleted"}},
                )
            )
            leaf_oids = [d["_id"] for d in remaining if str(d["_id"]) not in parent_ids]
            if not leaf_oids:
                break
            comments_col.delete_many({"_id": {"$in": leaf_oids}})

        now_iso = datetime.now(timezone.utc).isoformat()
        comments_col.update_many(
            {"user_id": user_id},
            {
                "$set": {
                    "user_id": "[deleted]",
                    "content": "[Deleted]",
                    "username": None,
                    "avatar_url": None,
                    "author_role": "student",
                    "updated_at": now_iso,
                }
            },
        )

        logs_col.update_many(
            {"moderator_id": user_id},
            {"$set": {"moderator_id": "[deleted]", "moderator_name": "Deleted User"}},
        )
        if all_authored_ids:
            logs_col.update_many(
                {"comment_id": {"$in": all_authored_ids}},
                {"$set": {"comment_content": "[Deleted]"}},
            )

        self._col.delete_one(user_query)

    def list_pending_deletions(self, limit: int = 50) -> list[dict]:
        safe_limit = max(1, min(int(limit), 500))
        cursor = (
            self._col.find(
                {"status": "deletion_pending"},
                {"_id": 1, "status": 1, "deletion_started_at": 1, "updated_at": 1},
            )
            .sort([("deletion_started_at", 1), ("_id", 1)])
            .limit(safe_limit)
        )
        return [self._normalize(doc) for doc in cursor if doc]  # type: ignore[misc]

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

    def rotate_session(self, old_hash: str, new_hash: str, new_expires: datetime) -> bool:
        outcome, _ = self.consume_refresh_session(
            old_hash, new_hash, new_expires, grace_seconds=0, revoke_on_replay=False
        )
        return outcome == "rotated"

    def consume_refresh_session(
        self,
        old_hash: str,
        new_hash: str,
        new_expires: datetime,
        grace_seconds: int = 10,
        revoke_on_replay: bool = True,
    ) -> Tuple[str, Optional[dict]]:
        now_utc = datetime.now(timezone.utc)
        grace_until = now_utc + timedelta(seconds=max(0, grace_seconds))
        rotated_doc = self._sessions.find_one_and_update(
            {
                "refresh_token_hash": old_hash,
                "revoked_at": None,
                "expires_at": {"$gt": now_utc},
            },
            {
                "$set": {
                    "refresh_token_hash": new_hash,
                    "previous_refresh_token_hash": old_hash,
                    "previous_token_expires_at": grace_until,
                    "last_used_at": now_utc,
                    "expires_at": new_expires,
                },
                "$push": {
                    "rotated_token_hashes": {
                        "$each": [old_hash],
                        "$slice": -20,
                    }
                },
            },
            return_document=ReturnDocument.AFTER,
        )
        if rotated_doc is not None:
            return "rotated", rotated_doc

        candidate_doc = self._sessions.find_one(
            {
                "$or": [
                    {"previous_refresh_token_hash": old_hash},
                    {"rotated_token_hashes": old_hash},
                    {"refresh_token_hash": old_hash, "revoked_at": {"$ne": None}},
                ]
            }
        )
        if candidate_doc is None:
            return "invalid", None

        if candidate_doc.get("revoked_at") is not None:
            return "reused", None

        sess_exp = candidate_doc.get("expires_at")
        if sess_exp is not None:
            if sess_exp.tzinfo is None:
                sess_exp = sess_exp.replace(tzinfo=timezone.utc)
            if sess_exp <= now_utc:
                return "invalid", None

        if (
            candidate_doc.get("previous_refresh_token_hash") == old_hash
            and grace_seconds > 0
        ):
            grace_exp = candidate_doc.get("previous_token_expires_at")
            if grace_exp is not None:
                if grace_exp.tzinfo is None:
                    grace_exp = grace_exp.replace(tzinfo=timezone.utc)
                if now_utc < grace_exp:
                    return "grace", candidate_doc

        # Replay of rotated/ancestor token outside grace window -> revoke entire session family
        if revoke_on_replay:
            self._sessions.update_one(
                {"_id": candidate_doc["_id"], "revoked_at": None},
                {"$set": {"revoked_at": now_utc}},
            )
        return "reused", None

    def revoke_session(self, refresh_hash: str) -> None:
        self._sessions.update_one(
            {
                "$or": [
                    {"refresh_token_hash": refresh_hash},
                    {"previous_refresh_token_hash": refresh_hash},
                    {"rotated_token_hashes": refresh_hash},
                ]
            },
            {"$set": {"revoked_at": datetime.now(timezone.utc)}},
        )
