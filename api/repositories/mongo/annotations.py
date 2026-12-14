"""MongoDB repository implementation for user annotations and collections."""

from __future__ import annotations

import random
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import ConfigurationError, DuplicateKeyError, OperationFailure

from api.repositories.base import QuotaExceededError
from api.repositories.collections import Collections
from api.repositories.pagination import (
    annotation_cursor_scope,
    decode_keyset_cursor,
    encode_keyset_cursor,
)


class _QuotaInitRace(Exception):
    """Internal signal to retry transaction when two workers initialize the same quota doc simultaneously."""


class _MongoAnnotationsRepo:
    def __init__(self, db):
        self._db = db
        self._col = db[Collections.ANNOTATIONS]
        self._collections = db[Collections.ANNOTATION_COLLECTIONS]
        self._quotas = db[Collections.ANNOTATION_QUOTAS]

    @staticmethod
    def _normalize(doc: dict) -> dict:
        out = dict(doc)
        out["id"] = str(out.pop("_id", out.get("id", "")))
        return out

    def _run_in_transaction(self, fn):
        for attempt in range(15):
            try:
                with self._db.client.start_session() as session:
                    return session.with_transaction(fn)
            except _QuotaInitRace:
                if attempt == 14:
                    raise RuntimeError("Concurrent quota initialization conflict; please retry.")
                time.sleep(random.uniform(0.005, 0.02))
                continue
            except (OperationFailure, ConfigurationError) as exc:
                msg = str(exc).lower()
                code = getattr(exc, "code", None)
                if code in (20, 263) or "transaction numbers are only allowed" in msg or "replica set" in msg:
                    raise RuntimeError(
                        "MongoDB multi-document transactions are required for atomic annotation quotas. "
                        "Configure MongoDB as a replica set (e.g., Atlas or single-node --replSet rs0)."
                    ) from exc
                raise

    def _ensure_user_quota_doc(self, session, user_id: str, now_iso: str) -> bool:
        qid = f"user:{user_id}"
        existing = self._quotas.find_one({"_id": qid}, session=session)
        if existing is not None:
            return True
        ann_count = int(self._col.count_documents({"user_id": user_id}, session=session))
        col_count = int(self._collections.count_documents({"user_id": user_id}, session=session))
        try:
            self._quotas.insert_one(
                {
                    "_id": qid,
                    "kind": "user",
                    "user_id": user_id,
                    "annotations_count": ann_count,
                    "collections_count": col_count,
                    "updated_at": now_iso,
                },
                session=session,
            )
        except DuplicateKeyError as exc:
            raise _QuotaInitRace() from exc
        return False

    def _ensure_lecture_quota_doc(self, session, user_id: str, lecture_id: str, now_iso: str) -> bool:
        qid = f"lec:{user_id}:{lecture_id}"
        existing = self._quotas.find_one({"_id": qid}, session=session)
        if existing is not None:
            return True
        ann_count = int(self._col.count_documents({"user_id": user_id, "lecture_id": lecture_id}, session=session))
        try:
            self._quotas.insert_one(
                {
                    "_id": qid,
                    "kind": "lecture",
                    "user_id": user_id,
                    "lecture_id": lecture_id,
                    "annotations_count": ann_count,
                    "updated_at": now_iso,
                },
                session=session,
            )
        except DuplicateKeyError as exc:
            raise _QuotaInitRace() from exc
        return False

    def _enforce_collection_ownership(self, collection_id: Optional[str], user_id: str, session=None) -> None:
        if collection_id is None:
            return
        if not self._collections.find_one({"_id": collection_id, "user_id": user_id}, session=session):
            raise LookupError("Collection not found.")

    def count_for_user(self, user_id: str, lecture_id: Optional[str] = None) -> int:
        query: Dict[str, Any] = {"user_id": user_id}
        if lecture_id:
            query["lecture_id"] = lecture_id
        return int(self._col.count_documents(query))

    def create(
        self,
        user_id: str,
        payload: dict,
        *,
        max_per_user: Optional[int] = None,
        max_per_lecture: Optional[int] = None,
    ) -> dict:
        collection_id = payload.get("collection_id")
        lecture_id = payload["lecture_id"]

        def _tx(session) -> dict:
            now_iso = datetime.now(timezone.utc).isoformat()
            self._enforce_collection_ownership(collection_id, user_id, session=session)
            self._ensure_user_quota_doc(session, user_id, now_iso)
            self._ensure_lecture_quota_doc(session, user_id, lecture_id, now_iso)

            user_filter: Dict[str, Any] = {"_id": f"user:{user_id}"}
            if max_per_user is not None:
                user_filter["annotations_count"] = {"$lt": max_per_user}
            reserved_user = self._quotas.find_one_and_update(
                user_filter,
                {"$inc": {"annotations_count": 1}, "$set": {"updated_at": now_iso}},
                session=session,
                return_document=ReturnDocument.AFTER,
            )
            if reserved_user is None:
                raise QuotaExceededError(f"Annotation quota exceeded (max {max_per_user} per account).")

            lec_filter: Dict[str, Any] = {"_id": f"lec:{user_id}:{lecture_id}"}
            if max_per_lecture is not None:
                lec_filter["annotations_count"] = {"$lt": max_per_lecture}
            reserved_lec = self._quotas.find_one_and_update(
                lec_filter,
                {"$inc": {"annotations_count": 1}, "$set": {"updated_at": now_iso}},
                session=session,
                return_document=ReturnDocument.AFTER,
            )
            if reserved_lec is None:
                raise QuotaExceededError(
                    f"Lecture annotation quota exceeded (max {max_per_lecture} per lecture)."
                )

            ann_id = f"ann_{uuid.uuid4().hex[:12]}"
            doc = {
                "_id": ann_id,
                "user_id": user_id,
                "lecture_id": lecture_id,
                "source_type": payload.get("source_type", "html_package"),
                "section_id": payload["section_id"],
                "block_id": payload["block_id"],
                "selected_text": payload["selected_text"],
                "prefix": payload.get("prefix", ""),
                "suffix": payload.get("suffix", ""),
                "start_offset": int(payload.get("start_offset", 0)),
                "end_offset": int(payload.get("end_offset", 0)),
                "content_version": int(payload.get("content_version", 1)),
                "color": payload.get("color", "yellow"),
                "note": payload.get("note", ""),
                "tags": list(payload.get("tags", [])),
                "collection_id": collection_id,
                "status": "anchored",
                "created_at": now_iso,
                "updated_at": now_iso,
            }
            self._col.insert_one(doc, session=session)
            return self._normalize(doc)

        return self._run_in_transaction(_tx)

    def list_for_user(
        self,
        user_id: str,
        lecture_id: Optional[str] = None,
        q: Optional[str] = None,
        color: Optional[str] = None,
        tag: Optional[str] = None,
        collection_id: Optional[str] = None,
        status: Optional[str] = None,
        has_note: Optional[bool] = None,
        sort: str = "newest",
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[dict], int]:
        query: Dict[str, Any] = {"user_id": user_id}
        if lecture_id:
            query["lecture_id"] = lecture_id
        if color:
            query["color"] = color
        if tag:
            query["tags"] = tag.strip().lower()
        if collection_id:
            query["collection_id"] = collection_id
        if status:
            query["status"] = status
        if has_note is True:
            query["note"] = {"$nin": ["", None]}
        elif has_note is False:
            query["$or"] = [{"note": ""}, {"note": None}]
        if q and q.strip():
            escaped = re.escape(q.strip())
            query["$and"] = query.get("$and", []) + [
                {
                    "$or": [
                        {"selected_text": {"$regex": escaped, "$options": "i"}},
                        {"note": {"$regex": escaped, "$options": "i"}},
                    ]
                }
            ]

        total = self._col.count_documents(query)
        direction = ASCENDING if sort == "oldest" else DESCENDING
        cursor = (
            self._col.find(query)
            .sort([("created_at", direction), ("_id", direction)])
            .skip(max(0, offset))
            .limit(max(1, min(limit, 100)))
        )
        return [self._normalize(d) for d in cursor], int(total)

    def list_for_user_cursor(
        self,
        user_id: str,
        lecture_id: Optional[str] = None,
        q: Optional[str] = None,
        color: Optional[str] = None,
        tag: Optional[str] = None,
        collection_id: Optional[str] = None,
        status: Optional[str] = None,
        has_note: Optional[bool] = None,
        sort: str = "newest",
        limit: int = 50,
        offset: int = 0,
        cursor: Optional[str] = None,
        include_total: Optional[bool] = None,
    ) -> Tuple[List[dict], Optional[int], Optional[str], bool]:
        query: Dict[str, Any] = {"user_id": user_id}
        if lecture_id:
            query["lecture_id"] = lecture_id
        if color:
            query["color"] = color
        if tag:
            query["tags"] = tag.strip().lower()
        if collection_id:
            query["collection_id"] = collection_id
        if status:
            query["status"] = status
        if has_note is True:
            query["note"] = {"$nin": ["", None]}
        elif has_note is False:
            query["$or"] = [{"note": ""}, {"note": None}]
        if q and q.strip():
            escaped = re.escape(q.strip())
            query["$and"] = query.get("$and", []) + [
                {
                    "$or": [
                        {"selected_text": {"$regex": escaped, "$options": "i"}},
                        {"note": {"$regex": escaped, "$options": "i"}},
                    ]
                }
            ]

        should_count = include_total if include_total is not None else (cursor is None)
        total: Optional[int] = int(self._col.count_documents(query)) if should_count else None
        safe_limit = max(1, min(limit, 100))
        direction = ASCENDING if sort == "oldest" else DESCENDING
        scope = annotation_cursor_scope(
            user_id=user_id,
            sort=sort,
            lecture_id=lecture_id,
            q=q,
            color=color,
            tag=tag,
            collection_id=collection_id,
            status=status,
            has_note=has_note,
        )

        if cursor:
            c_data = decode_keyset_cursor(cursor, scope)
            c_at = c_data.get("c")
            c_id = c_data.get("id")
            if not isinstance(c_at, str) or not c_at or not isinstance(c_id, str) or not c_id:
                raise ValueError("Invalid pagination cursor payload.")
            op = "$gt" if sort == "oldest" else "$lt"
            query["$and"] = query.get("$and", []) + [
                {
                    "$or": [
                        {"created_at": {op: c_at}},
                        {"created_at": c_at, "_id": {op: c_id}},
                    ]
                }
            ]
            docs = list(
                self._col.find(query)
                .sort([("created_at", direction), ("_id", direction)])
                .limit(safe_limit + 1)
            )
            has_more = len(docs) > safe_limit
            page_docs = docs[:safe_limit]
        else:
            docs = list(
                self._col.find(query)
                .sort([("created_at", direction), ("_id", direction)])
                .skip(max(0, offset))
                .limit(safe_limit + 1)
            )
            has_more = len(docs) > safe_limit
            page_docs = docs[:safe_limit]

        items = [self._normalize(d) for d in page_docs]
        next_cursor = (
            encode_keyset_cursor(scope, {"c": items[-1]["created_at"], "id": items[-1]["id"]})
            if has_more and items
            else None
        )
        return items, total, next_cursor, has_more

    def update(self, annotation_id: str, user_id: str, updates: dict) -> Optional[dict]:
        clean_updates = {k: v for k, v in updates.items() if k != "user_id"}
        clean_updates["updated_at"] = datetime.now(timezone.utc).isoformat()

        def _tx(session=None) -> Optional[dict]:
            if "collection_id" in clean_updates and clean_updates["collection_id"] is not None:
                self._enforce_collection_ownership(clean_updates["collection_id"], user_id, session=session)
            doc = self._col.find_one_and_update(
                {"_id": annotation_id, "user_id": user_id},
                {"$set": clean_updates},
                session=session,
                return_document=ReturnDocument.AFTER,
            )
            return self._normalize(doc) if doc else None

        if "collection_id" in clean_updates and clean_updates["collection_id"] is not None:
            return self._run_in_transaction(_tx)
        return _tx(None)

    def delete(self, annotation_id: str, user_id: str) -> bool:
        def _tx(session) -> bool:
            now_iso = datetime.now(timezone.utc).isoformat()
            deleted = self._col.find_one_and_delete(
                {"_id": annotation_id, "user_id": user_id},
                session=session,
            )
            if not deleted:
                return False
            lecture_id = deleted["lecture_id"]
            user_existed = self._ensure_user_quota_doc(session, user_id, now_iso)
            lec_existed = self._ensure_lecture_quota_doc(session, user_id, lecture_id, now_iso)
            if user_existed:
                self._quotas.update_one(
                    {"_id": f"user:{user_id}", "annotations_count": {"$gt": 0}},
                    {"$inc": {"annotations_count": -1}, "$set": {"updated_at": now_iso}},
                    session=session,
                )
            if lec_existed:
                self._quotas.update_one(
                    {"_id": f"lec:{user_id}:{lecture_id}", "annotations_count": {"$gt": 0}},
                    {"$inc": {"annotations_count": -1}, "$set": {"updated_at": now_iso}},
                    session=session,
                )
            return True

        return self._run_in_transaction(_tx)

    def get_collection(self, collection_id: str, user_id: str) -> Optional[dict]:
        doc = self._collections.find_one({"_id": collection_id, "user_id": user_id})
        return self._normalize(doc) if doc else None

    def count_collections(self, user_id: str) -> int:
        return int(self._collections.count_documents({"user_id": user_id}))

    def list_collections(self, user_id: str) -> List[dict]:
        cursor = self._collections.find({"user_id": user_id}).sort([("created_at", DESCENDING)])
        return [self._normalize(d) for d in cursor]

    def create_collection(
        self,
        user_id: str,
        name: str,
        description: str = "",
        *,
        max_collections: Optional[int] = None,
    ) -> dict:
        def _tx(session) -> dict:
            now_iso = datetime.now(timezone.utc).isoformat()
            self._ensure_user_quota_doc(session, user_id, now_iso)
            col_filter: Dict[str, Any] = {"_id": f"user:{user_id}"}
            if max_collections is not None:
                col_filter["collections_count"] = {"$lt": max_collections}
            reserved = self._quotas.find_one_and_update(
                col_filter,
                {"$inc": {"collections_count": 1}, "$set": {"updated_at": now_iso}},
                session=session,
                return_document=ReturnDocument.AFTER,
            )
            if reserved is None:
                raise QuotaExceededError(f"Collection quota exceeded (max {max_collections} per account).")

            clean_name = name.strip()
            existing_ci = self._collections.find_one(
                {
                    "user_id": user_id,
                    "name": {"$regex": f"^{re.escape(clean_name)}$", "$options": "i"},
                },
                session=session,
            )
            if existing_ci is not None:
                raise ValueError("A collection with that name already exists.")

            col_id = f"col_{uuid.uuid4().hex[:12]}"
            doc = {
                "_id": col_id,
                "user_id": user_id,
                "name": clean_name,
                "description": description.strip(),
                "created_at": now_iso,
            }
            try:
                self._collections.insert_one(doc, session=session)
            except DuplicateKeyError as exc:
                raise ValueError("A collection with that name already exists.") from exc
            return self._normalize(doc)

        return self._run_in_transaction(_tx)

    def delete_collection(self, collection_id: str, user_id: str) -> bool:
        def _tx(session) -> bool:
            now_iso = datetime.now(timezone.utc).isoformat()
            deleted = self._collections.find_one_and_delete(
                {"_id": collection_id, "user_id": user_id},
                session=session,
            )
            if not deleted:
                return False
            user_existed = self._ensure_user_quota_doc(session, user_id, now_iso)
            if user_existed:
                self._quotas.update_one(
                    {"_id": f"user:{user_id}", "collections_count": {"$gt": 0}},
                    {"$inc": {"collections_count": -1}, "$set": {"updated_at": now_iso}},
                    session=session,
                )
            self._col.update_many(
                {"user_id": user_id, "collection_id": collection_id},
                {"$set": {"collection_id": None}},
                session=session,
            )
            return True

        return self._run_in_transaction(_tx)
