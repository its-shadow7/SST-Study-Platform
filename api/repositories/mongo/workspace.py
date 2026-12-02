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
        """Aggregates a student's quiz attempt statistics inside MongoDB."""
        pipeline = [
            {"$match": {"user_id": user_id}},
            {
                "$project": {
                    "is_completed": {"$cond": [{"$eq": ["$is_completed", True]}, 1, 0]},
                    "questions_available": {
                        "$ifNull": ["$questions_available", {"$ifNull": ["$total_questions", 0]}]
                    },
                    "questions_attempted": {
                        "$ifNull": [
                            "$questions_attempted",
                            {
                                "$cond": [
                                    {"$eq": [{"$type": "$checked_questions"}, "object"]},
                                    {"$size": {"$objectToArray": "$checked_questions"}},
                                    0,
                                ]
                            },
                        ]
                    },
                    "score": {"$ifNull": ["$score", 0]},
                }
            },
            {
                "$group": {
                    "_id": None,
                    "quizzes_attempted": {"$sum": 1},
                    "quizzes_completed": {"$sum": "$is_completed"},
                    "questions_available": {"$sum": "$questions_available"},
                    "questions_attempted": {"$sum": "$questions_attempted"},
                    "total_correct": {"$sum": "$score"},
                }
            },
        ]
        agg = list(self._col.aggregate(pipeline))
        row = agg[0] if agg else {}
        total_attempted = int(row.get("quizzes_attempted", 0))
        total_completed = int(row.get("quizzes_completed", 0))
        questions_available = int(row.get("questions_available", 0))
        questions_attempted = int(row.get("questions_attempted", 0))
        total_correct = int(row.get("total_correct", 0))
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
