"""MongoDB quiz attempts repository implementation."""
from typing import Optional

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
