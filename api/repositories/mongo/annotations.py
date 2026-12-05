"""MongoDB repository implementation for user annotations and collections."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from api.repositories.collections import Collections


class _MongoAnnotationsRepo:
    def __init__(self, db):
        self._col = db[Collections.ANNOTATIONS]
        self._collections = db[Collections.ANNOTATION_COLLECTIONS]

    @staticmethod
    def _normalize(doc: dict) -> dict:
        out = dict(doc)
        out["id"] = str(out.pop("_id", out.get("id", "")))
        return out

    def create(self, user_id: str, payload: dict) -> dict:
        now_iso = datetime.now(timezone.utc).isoformat()
        ann_id = f"ann_{uuid.uuid4().hex[:12]}"
        doc = {
            "_id": ann_id,
            "user_id": user_id,
            "lecture_id": payload["lecture_id"],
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
            "collection_id": payload.get("collection_id"),
            "status": "anchored",
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        self._col.insert_one(doc)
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
            .sort([("created_at", direction)])
            .skip(max(0, offset))
            .limit(max(1, min(limit, 100)))
        )
        return [self._normalize(d) for d in cursor], int(total)

    def update(self, annotation_id: str, user_id: str, updates: dict) -> Optional[dict]:
        clean_updates = {k: v for k, v in updates.items() if k != "user_id"}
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

    def list_collections(self, user_id: str) -> List[dict]:
        cursor = self._collections.find({"user_id": user_id}).sort([("created_at", DESCENDING)])
        return [self._normalize(d) for d in cursor]

    def create_collection(self, user_id: str, name: str, description: str = "") -> dict:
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
