"""Shared MongoDB query and aggregation helpers for repository adapters."""
from typing import Any, Dict, List
from bson import ObjectId

from api.repositories.collections import Collections


def _id_query(raw_id: str) -> Dict[str, Any]:
    """Matches either MongoDB ObjectId or string _id safely."""
    try:
        oid = ObjectId(raw_id)
        return {"$or": [{"_id": oid}, {"_id": raw_id}]}
    except Exception:
        return {"_id": raw_id}


def _author_lookup_stages() -> List[dict]:
    """
    Shared MongoDB aggregation stages joining author username, avatar, and role
    via an index-backed lookup on `users._id` (supporting both ObjectId and
    non-ObjectId string user IDs).
    """
    return [
        {
            "$addFields": {
                "_author_lookup_id": {
                    "$convert": {
                        "input": "$user_id",
                        "to": "objectId",
                        "onError": "$user_id",
                        "onNull": None,
                    }
                }
            }
        },
        {
            "$lookup": {
                "from": Collections.USERS,
                "localField": "_author_lookup_id",
                "foreignField": "_id",
                "pipeline": [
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
                "report_history": {"$ifNull": ["$report_history", []]},
                "created_at": 1,
                "updated_at": 1,
                "username": "$author.username",
                "avatar_url": "$author.avatar_url",
                "author_role": {"$ifNull": ["$author.role", "student"]},
            }
        },
    ]
