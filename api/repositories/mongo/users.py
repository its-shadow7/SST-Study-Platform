"""MongoDB users & refresh sessions repository implementation."""
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from api.core.config import settings
from api.repositories.collections import Collections
from api.repositories.mongo.common import _id_query, is_transactions_unsupported_error


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _resolve_effective_abs(doc: dict, now_utc: datetime) -> datetime:
    abs_exp = _as_utc(doc.get("absolute_expires_at"))
    if abs_exp is not None:
        return abs_exp
    abs_days = max(1, int(getattr(settings, "ABSOLUTE_SESSION_EXPIRE_DAYS", 30)))
    created_at = _as_utc(doc.get("created_at"))
    base = created_at if created_at is not None else now_utc
    return base + timedelta(days=abs_days)


class _MongoUsersRepo:
    def __init__(self, db):
        self._db = db
        self._col = db[Collections.USERS]
        self._sessions = db[Collections.SESSIONS]
        self._token_history = db[Collections.REFRESH_TOKEN_HISTORY]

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
                                "batch_year": batch_info.get("batch_year"),
                                "year_of_study": batch_info.get("year_of_study"),
                                "max_allowed_term": batch_info.get("max_allowed_term"),
                                "is_special": is_special,
                                "updated_at": now_iso,
                            },
                            "$setOnInsert": {
                                "google_sub_id": sub,
                                "username": username,
                                "role": "admin" if is_special else "student",
                                "token_version": 0,
                                "status": "active",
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
            if existing.get("status", "active") != "active":
                raise PermissionError("Account is disabled. Please contact an administrator.")

            resolved_avatar = existing.get("avatar_url") or avatar_url
            set_fields: Dict[str, Any] = {
                "email": email,
                "display_name": display_name,
                "active_term": existing.get("active_term", 1),
                "avatar_url": resolved_avatar,
                "bio": existing.get("bio"),
                "batch_year": batch_info.get("batch_year"),
                "year_of_study": batch_info.get("year_of_study"),
                "max_allowed_term": batch_info.get("max_allowed_term"),
                "is_special": is_special,
                "updated_at": now_iso,
            }
            if is_special:
                set_fields["role"] = "admin"
            elif not existing.get("role"):
                set_fields["role"] = "student"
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

        protected_fields = {
            "_id",
            "role",
            "token_version",
            "status",
            "is_special",
            "google_sub_id",
            "email",
        }
        payload = {k: v for k, v in updates.items() if k not in protected_fields}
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

        existing_tombstone = self._col.find_one(
            user_query, {"deletion_started_at": 1, "google_sub_id": 1}
        )
        tombstone_set: Dict[str, Any] = {
            "status": "deletion_pending",
            "updated_at": now_iso,
        }
        if not (existing_tombstone or {}).get("deletion_started_at"):
            tombstone_set["deletion_started_at"] = now_iso
        tombstone_update: Dict[str, Any] = {"$set": tombstone_set}
        if authored_ids:
            tombstone_update["$addToSet"] = {
                "deletion_authored_comment_ids": {"$each": authored_ids}
            }
        self._col.update_one(user_query, tombstone_update)
        self._sessions.delete_many({"user_id": user_id})
        self._token_history.delete_many({"user_id": user_id})

        tombstone_doc = self._col.find_one(
            user_query, {"deletion_authored_comment_ids": 1, "google_sub_id": 1}
        )
        google_sub_id = (tombstone_doc or existing_tombstone or {}).get("google_sub_id")
        if google_sub_id:
            from api.core.security import revoke_all_csrf_tokens_for_sub

            self._db[Collections.CSRF_TOKENS].delete_many({"sub": google_sub_id})
            revoke_all_csrf_tokens_for_sub(str(google_sub_id), best_effort=True)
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
                    "reported_by": [],
                    "report_history": [],
                    "moderation_reasons": [],
                    "updated_at": now_iso,
                }
            },
        )
        if remaining:
            comments_col.update_many(
                {
                    "user_id": "[deleted]",
                    "_id": {"$in": [d["_id"] for d in remaining]},
                    "status": {"$in": ["reported", "quarantined"]},
                },
                {"$set": {"status": "published"}},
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

    def create_session(
        self,
        user_id: str,
        refresh_hash: str,
        expires_at: datetime,
        absolute_expires_at: Optional[datetime] = None,
    ) -> None:
        now_utc = datetime.now(timezone.utc)
        exp_utc = _as_utc(expires_at) or now_utc
        if absolute_expires_at is not None:
            abs_exp = _as_utc(absolute_expires_at) or exp_utc
        else:
            abs_days = max(1, int(getattr(settings, "ABSOLUTE_SESSION_EXPIRE_DAYS", 30)))
            abs_exp = now_utc + timedelta(days=abs_days)
        clamped_exp = min(exp_utc, abs_exp)
        self._sessions.insert_one({
            "user_id": user_id,
            "family_id": uuid.uuid4().hex,
            "refresh_token_hash": refresh_hash,
            "created_at": now_utc,
            "last_used_at": now_utc,
            "expires_at": clamped_exp,
            "absolute_expires_at": abs_exp,
            "rotation_count": 0,
            "revoked_at": None,
            "revocation_reason": None,
        })

    def get_active_session(self, refresh_hash: str) -> Optional[dict]:
        session = self._sessions.find_one({"refresh_token_hash": refresh_hash, "revoked_at": None})
        if not session:
            return None
        now_utc = datetime.now(timezone.utc)
        sess_exp = _as_utc(session.get("expires_at"))
        if sess_exp is not None and sess_exp <= now_utc:
            return None
        effective_abs = _resolve_effective_abs(session, now_utc)
        if effective_abs <= now_utc:
            return None
        return session

    def get_session_by_any_token_hash(self, refresh_hash: str) -> Optional[dict]:
        session = self._sessions.find_one(
            {
                "$or": [
                    {"refresh_token_hash": refresh_hash},
                    {"previous_refresh_token_hash": refresh_hash},
                ]
            }
        )
        if session is not None:
            return session
        hist = self._token_history.find_one({"token_hash": refresh_hash})
        if hist is not None:
            return self._sessions.find_one({"_id": hist["session_id"]})
        return self._sessions.find_one({"rotated_token_hashes": refresh_hash})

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
        new_expires_utc = _as_utc(new_expires) or datetime.now(timezone.utc)

        def _run(mongo_session) -> Tuple[str, Optional[dict]]:
            now_utc = datetime.now(timezone.utc)
            grace_until = now_utc + timedelta(seconds=max(0, grace_seconds))

            active_doc = self._sessions.find_one(
                {"refresh_token_hash": old_hash}, session=mongo_session
            )
            if active_doc is not None:
                if active_doc.get("revoked_at") is not None:
                    return "reused", None
                sess_exp = _as_utc(active_doc.get("expires_at"))
                effective_abs = _resolve_effective_abs(active_doc, now_utc)
                if (sess_exp is not None and sess_exp <= now_utc) or effective_abs <= now_utc:
                    return "invalid", None

                clamped_expires = min(new_expires_utc, effective_abs)
                family_id = active_doc.get("family_id") or uuid.uuid4().hex
                rotated_doc = self._sessions.find_one_and_update(
                    {
                        "_id": active_doc["_id"],
                        "refresh_token_hash": old_hash,
                        "revoked_at": None,
                        "$or": [
                            {"expires_at": {"$gt": now_utc}},
                            {"expires_at": None},
                            {"expires_at": {"$exists": False}},
                        ],
                    },
                    {
                        "$set": {
                            "family_id": family_id,
                            "refresh_token_hash": new_hash,
                            "previous_refresh_token_hash": old_hash,
                            "previous_token_expires_at": grace_until,
                            "last_used_at": now_utc,
                            "expires_at": clamped_expires,
                            "absolute_expires_at": effective_abs,
                            "revocation_reason": active_doc.get("revocation_reason"),
                        },
                        "$inc": {"rotation_count": 1},
                    },
                    session=mongo_session,
                    return_document=ReturnDocument.AFTER,
                )
                if rotated_doc is not None:
                    self._token_history.insert_one(
                        {
                            "token_hash": old_hash,
                            "session_id": rotated_doc["_id"],
                            "family_id": family_id,
                            "user_id": rotated_doc["user_id"],
                            "rotated_at": now_utc,
                            "grace_expires_at": grace_until,
                            "replaced_by_hash": new_hash,
                            "expires_at": effective_abs,
                        },
                        session=mongo_session,
                    )
                    return "rotated", rotated_doc

                # Lost CAS race outside transactions: re-inspect current session state
                curr_doc = self._sessions.find_one(
                    {"_id": active_doc["_id"]}, session=mongo_session
                )
                if curr_doc is not None and curr_doc.get("revoked_at") is not None:
                    return "reused", None

            # Fallback 1: check current hash in sessions (e.g. if revoked/expired)
            curr_by_hash = self._sessions.find_one(
                {"refresh_token_hash": old_hash}, session=mongo_session
            )
            if curr_by_hash is not None:
                if curr_by_hash.get("revoked_at") is not None:
                    return "reused", None
                return "invalid", None

            # Fallback 2: check durable refresh_token_history
            hist = self._token_history.find_one({"token_hash": old_hash}, session=mongo_session)
            if hist is not None:
                sess = self._sessions.find_one({"_id": hist["session_id"]}, session=mongo_session)
                if sess is None:
                    return "invalid", None
                if sess.get("revoked_at") is not None:
                    return "reused", None
                sess_exp = _as_utc(sess.get("expires_at"))
                effective_abs = _resolve_effective_abs(sess, now_utc)
                if (sess_exp is not None and sess_exp <= now_utc) or effective_abs <= now_utc:
                    return "invalid", None

                hist_grace = _as_utc(hist.get("grace_expires_at"))
                sess_prev_grace = _as_utc(sess.get("previous_token_expires_at"))
                if hist_grace is not None and sess_prev_grace is not None:
                    effective_grace = min(hist_grace, sess_prev_grace)
                else:
                    effective_grace = hist_grace or sess_prev_grace

                if (
                    grace_seconds > 0
                    and hist.get("replaced_by_hash") == sess.get("refresh_token_hash")
                    and effective_grace is not None
                    and now_utc < effective_grace
                ):
                    return "grace", sess

                if revoke_on_replay:
                    self._sessions.update_one(
                        {"_id": sess["_id"], "revoked_at": None},
                        {
                            "$set": {
                                "revoked_at": now_utc,
                                "revocation_reason": "replay_detected",
                            }
                        },
                        session=mongo_session,
                    )
                return "reused", None

            # Fallback 3: read-only legacy fallback for pre-migration sessions without history docs
            candidate_doc = self._sessions.find_one(
                {"previous_refresh_token_hash": old_hash},
                session=mongo_session,
            )
            if candidate_doc is None:
                candidate_doc = self._sessions.find_one(
                    {"rotated_token_hashes": old_hash},
                    session=mongo_session,
                )
            if candidate_doc is None:
                return "invalid", None
            if candidate_doc.get("revoked_at") is not None:
                return "reused", None

            sess_exp = _as_utc(candidate_doc.get("expires_at"))
            effective_abs = _resolve_effective_abs(candidate_doc, now_utc)
            if (sess_exp is not None and sess_exp <= now_utc) or effective_abs <= now_utc:
                return "invalid", None

            if (
                candidate_doc.get("previous_refresh_token_hash") == old_hash
                and grace_seconds > 0
            ):
                grace_exp = _as_utc(candidate_doc.get("previous_token_expires_at"))
                if grace_exp is not None and now_utc < grace_exp:
                    return "grace", candidate_doc

            if revoke_on_replay:
                self._sessions.update_one(
                    {"_id": candidate_doc["_id"], "revoked_at": None},
                    {
                        "$set": {
                            "revoked_at": now_utc,
                            "revocation_reason": "replay_detected",
                        }
                    },
                    session=mongo_session,
                )
            return "reused", None

        client = getattr(self._db, "client", None)
        start_session = getattr(client, "start_session", None)
        if callable(start_session):
            try:
                with start_session() as mongo_session:
                    return mongo_session.with_transaction(_run)
            except Exception as exc:
                if is_transactions_unsupported_error(exc):
                    raise RuntimeError(
                        "MongoDB multi-document transactions are required for atomic refresh-token "
                        "rotation and replay detection. Configure MongoDB as a replica set "
                        "(e.g., Atlas or single-node --replSet rs0)."
                    ) from exc
                raise
        if settings.is_production:
            raise RuntimeError(
                "MongoDB multi-document transactions are required for atomic refresh-token "
                "rotation and replay detection in production."
            )
        return _run(None)

    def revoke_session(self, refresh_hash: str) -> None:
        now_utc = datetime.now(timezone.utc)
        res = self._sessions.update_one(
            {
                "$or": [
                    {"refresh_token_hash": refresh_hash},
                    {"previous_refresh_token_hash": refresh_hash},
                ],
                "revoked_at": None,
            },
            {"$set": {"revoked_at": now_utc, "revocation_reason": "user_logout"}},
        )
        if getattr(res, "matched_count", 0) > 0:
            return
        hist = self._token_history.find_one({"token_hash": refresh_hash})
        if hist is not None:
            self._sessions.update_one(
                {"_id": hist["session_id"], "revoked_at": None},
                {"$set": {"revoked_at": now_utc, "revocation_reason": "user_logout"}},
            )
            return
        self._sessions.update_one(
            {"rotated_token_hashes": refresh_hash, "revoked_at": None},
            {"$set": {"revoked_at": now_utc, "revocation_reason": "user_logout"}},
        )

    def purge_expired_refresh_tokens(self, now_utc: Optional[datetime] = None) -> int:
        cutoff = _as_utc(now_utc) if now_utc is not None else datetime.now(timezone.utc)
        expired_ids = [
            d["_id"]
            for d in self._sessions.find(
                {
                    "$or": [
                        {"expires_at": {"$lte": cutoff}},
                        {"absolute_expires_at": {"$lte": cutoff}},
                    ]
                },
                {"_id": 1},
            )
        ]
        if expired_ids:
            hist_query: Dict[str, Any] = {
                "$or": [
                    {"expires_at": {"$lte": cutoff}},
                    {"session_id": {"$in": expired_ids}},
                ]
            }
        else:
            hist_query = {"expires_at": {"$lte": cutoff}}
        hist_res = self._token_history.delete_many(hist_query)
        sess_deleted = 0
        if expired_ids:
            sess_res = self._sessions.delete_many({"_id": {"$in": expired_ids}})
            sess_deleted = int(getattr(sess_res, "deleted_count", 0))
        return int(getattr(hist_res, "deleted_count", 0)) + sess_deleted
