"""MongoDB connection lifecycle, index initialization, and database facade."""
import logging

from api.core.collections import Collections
from api.core.config import settings
from api.core.in_memory_store import InMemoryStore, in_memory_store, is_special_email
from api.core.seeder import FIXTURES_DIR, PROJECT_ROOT, seed_initial_notes

logger = logging.getLogger("api.core.database")

_mongo_client = None
_mongo_db = None


def _ensure_mongo_indexes(db) -> None:
    """Ensures unique, compound, and TTL indexes across application collections."""
    db[Collections.USERS].create_index("google_sub_id", unique=True)
    db[Collections.USERS].create_index("username", unique=True, sparse=True)
    db[Collections.SESSIONS].create_index("refresh_token_hash", unique=True)
    try:
        db[Collections.SESSIONS].create_index("expires_at", expireAfterSeconds=0)
    except Exception:
        try:
            db[Collections.SESSIONS].drop_index("expires_at_1")
            db[Collections.SESSIONS].create_index("expires_at", expireAfterSeconds=0)
        except Exception as e2:
            logger.warning("Could not update TTL index on sessions.expires_at: %s", e2)

    db[Collections.BOOKMARKS].create_index([("user_id", 1), ("note_id", 1)], unique=True)
    db[Collections.BOOKMARKS].create_index([("user_id", 1), ("created_at", -1)])
    db[Collections.COMMENTS].create_index([("note_id", 1), ("created_at", -1)])
    db[Collections.COMMENTS].create_index("user_id")
    db[Collections.SCRATCHPADS].create_index([("user_id", 1), ("note_id", 1)], unique=True)
    db[Collections.QUIZ_ATTEMPTS].create_index([("user_id", 1), ("note_id", 1)], unique=True)

    db[Collections.NOTES].create_index("note_id", unique=True)
    db[Collections.NOTES].create_index([("approval_status", 1), ("term_number", 1), ("subject_code", 1)])

    try:
        db[Collections.NONCES].create_index("nonce", unique=True)
        db[Collections.NONCES].create_index("created_at", expireAfterSeconds=300)
        db[Collections.CSRF_TOKENS].create_index("token", unique=True)
        db[Collections.CSRF_TOKENS].create_index("expires_at", expireAfterSeconds=0)
    except Exception as e_idx:
        logger.warning("Could not create TTL index on nonces/csrf_tokens: %s", e_idx)


def get_mongo_db():
    """
    Returns the MongoDB Atlas database instance if MONGODB_URI is configured.
    Maintains a reusable connection pool across warm function invocations.
    Returns None if MONGODB_URI is empty (dev mode).
    """
    global _mongo_client, _mongo_db
    if not (settings.MONGODB_URI or "").strip():
        return None

    if _mongo_db is not None:
        return _mongo_db

    try:
        from pymongo import MongoClient
        mongo_kwargs = {
            "maxPoolSize": 10,
            "serverSelectionTimeoutMS": 10000,
        }
        try:
            import certifi
            mongo_kwargs["tlsCAFile"] = certifi.where()
        except ImportError:
            pass

        _mongo_client = MongoClient(settings.MONGODB_URI, **mongo_kwargs)
        _mongo_db = _mongo_client[settings.MONGODB_DB_NAME]
        _ensure_mongo_indexes(_mongo_db)
        logger.info("MongoDB Atlas connected and indexes verified.")
        return _mongo_db
    except Exception as exc:
        logger.error("Failed to connect to MongoDB Atlas: %s", exc)
        return None


def get_db_or_fail():
    """
    Returns the active MongoDB database.
    In production (or when MONGODB_URI is configured outside local dev), raises 503
    if the database is missing/unavailable instead of silently falling back to
    in-memory storage.
    In local development (no MONGODB_URI), returns None so callers use in_memory_store.
    """
    from fastapi import HTTPException
    from api.core.security import is_dev_mock_login_allowed

    db = get_mongo_db()
    has_mongo_uri = bool((settings.MONGODB_URI or "").strip())
    is_prod = getattr(settings, "is_production", False)

    if db is None:
        if is_prod or (has_mongo_uri and not is_dev_mock_login_allowed()):
            raise HTTPException(
                status_code=503,
                detail="Database unavailable. Please try again shortly.",
            )
        if has_mongo_uri:
            logger.warning("MongoDB Atlas unavailable; falling back to in-memory store for development.")
    return db


# Auto-seed in_memory_store with fixtures upon module import
try:
    seed_initial_notes(None)
except Exception as _e_init:
    logger.warning("Could not auto-seed in_memory_store on import: %s", _e_init)


__all__ = [
    "PROJECT_ROOT",
    "FIXTURES_DIR",
    "InMemoryStore",
    "in_memory_store",
    "is_special_email",
    "get_mongo_db",
    "get_db_or_fail",
    "seed_initial_notes",
]
