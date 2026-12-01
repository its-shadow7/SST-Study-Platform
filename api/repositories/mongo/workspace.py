"""MongoDB quiz attempts and personal scratchpad repository implementations."""
from datetime import datetime, timezone
from typing import List, Optional
from pymongo import ReturnDocument

from api.repositories.collections import Collections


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
        questions_available = sum(
            a.get("questions_available", a.get("total_questions", 0))
            for a in attempts
        )
        questions_attempted = sum(
            a.get("questions_attempted", len(a.get("checked_questions", {}) or {}))
            for a in attempts
        )
        total_correct = sum(a.get("score", 0) for a in attempts)
        accuracy = round((total_correct / questions_attempted) * 100) if questions_attempted > 0 else 0
        return {
            "quizzes_attempted": total_attempted,
            "quizzes_completed": total_completed,
            "total_questions_answered": questions_attempted,
            "questions_available": questions_available,
            "questions_attempted": questions_attempted,
            "questions_correct": total_correct,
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
