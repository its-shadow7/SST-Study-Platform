"""MongoDB repository implementation for user annotations and collections."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from api.repositories.base import QuotaExceededError
from api.repositories.collections import Collections
from api.repositories.pagination import decode_keyset_cursor, encode_keyset_cursor


class _MongoAnnotationsRepo:
    def __init__(self, db):
        self._col = db[Collections.ANNOTATIONS]
        self._collections = db[Collections.ANNOTATION_COLLECTIONS]

    @staticmethod
    def _normalize(doc: dict) -> dict:
        out = dict(doc)
        out["id"] = str(out.pop("_id", out.get("id", "")))
        return out

    def _enforce_collection_ownership(self, collection_id: Optional[str], user_id: str) -> None:
        if collection_id is None:
            return
        if not self.get_collection(collection_id, user_id):
            raise LookupError("Collection not found.")

    def _enforce_atomic_quota(
        self,
        col,
        scope_query: Dict[str, Any],
        inserted_id: str,
        limit: Optional[int],
        message: str,
    ) -> None:
        if limit is None:
            return
        if col.count_documents(scope_query) <= limit:
            return
        excess_ids = [
            d["_id"]
            for d in col.find(scope_query, {"_id": 1})
            .sort([("created_at", ASCENDING), ("_id", ASCENDING)])
            .skip(limit)
        ]
        if inserted_id in excess_ids:
            col.delete_one({"_id": inserted_id})
            raise QuotaExceededError(message)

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
        self._enforce_collection_ownership(collection_id, user_id)

        lecture_id = payload["lecture_id"]
        if max_per_user is not None and self.count_for_user(user_id) >= max_per_user:
            raise QuotaExceededError(f"Annotation quota exceeded (max {max_per_user} per account).")
        if max_per_lecture is not None and self.count_for_user(user_id, lecture_id=lecture_id) >= max_per_lecture:
            raise QuotaExceededError(f"Lecture annotation quota exceeded (max {max_per_lecture} per lecture).")

        now_iso = datetime.now(timezone.utc).isoformat()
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
        self._col.insert_one(doc)
        self._enforce_atomic_quota(
            self._col,
            {"user_id": user_id},
            ann_id,
            max_per_user,
            f"Annotation quota exceeded (max {max_per_user} per account).",
        )
        self._enforce_atomic_quota(
            self._col,
            {"user_id": user_id, "lecture_id": lecture_id},
            ann_id,
            max_per_lecture,
            f"Lecture annotation quota exceeded (max {max_per_lecture} per lecture).",
        )
        return self._normalize(doc)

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
    ) -> Tuple[List[dict], int, Optional[str], bool]:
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

        total = int(self._col.count_documents(query))
        safe_limit = max(1, min(limit, 100))
        direction = ASCENDING if sort == "oldest" else DESCENDING
        scope = f"ann:{sort}"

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
        if "collection_id" in clean_updates:
            self._enforce_collection_ownership(clean_updates["collection_id"], user_id)
        clean_updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        doc = self._col.find_one_and_update(
            {"_id": annotation_id, "user_id": user_id},
            {"$set": clean_updates},
            return_document=ReturnDocument.AFTER,
        )
        return self._normalize(doc) if doc else None

    def delete(self, annotation_id: str, user_id: str) -> bool:
        res = self._col.delete_one({"_id": annotation_id, "user_id": user_id})
        return res.deleted_count > 0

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
        if max_collections is not None and self.count_collections(user_id) >= max_collections:
            raise QuotaExceededError(f"Collection quota exceeded (max {max_collections} per account).")
        col_id = f"col_{uuid.uuid4().hex[:12]}"
        doc = {
            "_id": col_id,
            "user_id": user_id,
            "name": name.strip(),
            "description": description.strip(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            self._collections.insert_one(doc)
        except DuplicateKeyError as exc:
            raise ValueError("A collection with that name already exists.") from exc
        self._enforce_atomic_quota(
            self._collections,
            {"user_id": user_id},
            col_id,
            max_collections,
            f"Collection quota exceeded (max {max_collections} per account).",
        )
        return self._normalize(doc)

    def delete_collection(self, collection_id: str, user_id: str) -> bool:
        res = self._collections.delete_one({"_id": collection_id, "user_id": user_id})
        if res.deleted_count > 0:
            self._col.update_many(
                {"user_id": user_id, "collection_id": collection_id},
                {"$set": {"collection_id": None}},
            )
            return True
        return False
