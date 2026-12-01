"""MongoDB notes and bookmarks repository implementations."""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from api.core.database import in_memory_store
from api.repositories.collections import Collections
from api.schemas.note import extract_term_number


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
            return list(self._col.find({"status": "published"}, {"_id": 0}))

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
        return (
            self._col.count_documents({"note_id": note_id}) > 0
            or in_memory_store.get_note(note_id) is not None
        )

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
