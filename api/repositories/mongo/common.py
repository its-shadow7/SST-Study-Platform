"""Shared MongoDB query and aggregation helpers for repository adapters."""
from typing import Any, Dict, List, Optional
from bson import ObjectId
from pymongo.errors import ConfigurationError, OperationFailure, WriteError

from api.repositories.collections import Collections


_TX_UNSUPPORTED_CONFIG_PHRASES = (
    "sessions are not supported",
    "transactions are not supported",
)
_TX_UNSUPPORTED_OPERATION_PHRASES = (
    "transaction numbers are only allowed on a replica set",
    "transactions are not supported",
)


def is_transactions_unsupported_error(exc: Exception) -> bool:
    """
    Returns True ONLY when MongoDB genuinely cannot run multi-document transactions
    (standalone server / deployment without sessions or transactions). Never classifies
    arbitrary ConfigurationError, unrelated code-20 IllegalOperation, WriteConflict,
    TransientTransactionError, timeouts, WriteError/DuplicateKeyError, or unknown errors.
    """
    has_label = getattr(exc, "has_error_label", None)
    if callable(has_label) and (
        has_label("TransientTransactionError")
        or has_label("UnknownTransactionCommitResult")
    ):
        return False
    if isinstance(exc, WriteError):
        return False
    msg = str(exc).lower()
    if isinstance(exc, ConfigurationError):
        return any(phrase in msg for phrase in _TX_UNSUPPORTED_CONFIG_PHRASES)
    if isinstance(exc, OperationFailure):
        if getattr(exc, "code", None) != 20:
            return False
        return any(phrase in msg for phrase in _TX_UNSUPPORTED_OPERATION_PHRASES)
    return False


def _id_query(raw_id: str) -> Dict[str, Any]:
    """Matches either MongoDB ObjectId or string _id safely."""
    try:
        oid = ObjectId(raw_id)
        return {"$or": [{"_id": oid}, {"_id": raw_id}]}
    except Exception:
        return {"_id": raw_id}


def _author_lookup_stages(extra_project: Optional[Dict[str, Any]] = None) -> List[dict]:
    """
    Shared MongoDB aggregation stages joining author username, avatar, and role
    via an index-backed lookup on `users._id` (supporting both ObjectId and
    non-ObjectId string user IDs).
    """
    project_spec: Dict[str, Any] = {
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
    if extra_project:
        project_spec.update(extra_project)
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
            "$project": project_spec,
        },
    ]
