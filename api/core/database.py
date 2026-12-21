"""MongoDB connection lifecycle, index initialization, and database facade."""
import logging
import threading

from api.core.collections import Collections
from api.core.config import settings
from api.core.in_memory_store import InMemoryStore, in_memory_store, is_special_email
from api.core.seeder import (
    FIXTURES_DIR,
    PROJECT_ROOT,
    ensure_in_memory_seeded,
    seed_in_memory_notes,
    seed_initial_notes,
    seed_mongo_notes,
)

logger = logging.getLogger("api.core.database")

_mongo_client = None
_mongo_db = None
_mongo_init_lock = threading.Lock()


def ensure_mongo_indexes(db) -> None:
    """Ensures unique, compound, and TTL indexes across application collections."""
    db[Collections.USERS].create_index("google_sub_id", unique=True)
    db[Collections.USERS].create_index("username", unique=True, sparse=True)
    db[Collections.USERS].create_index("email", sparse=True)
    db[Collections.USERS].create_index([("status", 1), ("deletion_started_at", 1)])
    db[Collections.SESSIONS].create_index("refresh_token_hash", unique=True)
    db[Collections.SESSIONS].create_index("user_id")
    db[Collections.SESSIONS].create_index("previous_refresh_token_hash", sparse=True)
    db[Collections.SESSIONS].create_index("rotated_token_hashes", sparse=True)
    db[Collections.SESSIONS].create_index("family_id", sparse=True)
    try:
        db[Collections.SESSIONS].create_index("expires_at", expireAfterSeconds=0)
    except Exception:
        try:
            db[Collections.SESSIONS].drop_index("expires_at_1")
            db[Collections.SESSIONS].create_index("expires_at", expireAfterSeconds=0)
        except Exception as e2:
            logger.warning("Could not update TTL index on sessions.expires_at: %s", e2)

    db[Collections.REFRESH_TOKEN_HISTORY].create_index("token_hash", unique=True)
    db[Collections.REFRESH_TOKEN_HISTORY].create_index("session_id")
    db[Collections.REFRESH_TOKEN_HISTORY].create_index("family_id")
    db[Collections.REFRESH_TOKEN_HISTORY].create_index("user_id")
    try:
        db[Collections.REFRESH_TOKEN_HISTORY].create_index("expires_at", expireAfterSeconds=0)
    except Exception:
        try:
            db[Collections.REFRESH_TOKEN_HISTORY].drop_index("expires_at_1")
            db[Collections.REFRESH_TOKEN_HISTORY].create_index("expires_at", expireAfterSeconds=0)
        except Exception as e_hist:
            logger.warning("Could not update TTL index on refresh_token_history.expires_at: %s", e_hist)

    db[Collections.BOOKMARKS].create_index([("user_id", 1), ("note_id", 1)], unique=True)
    db[Collections.BOOKMARKS].create_index([("user_id", 1), ("created_at", -1)])
    db[Collections.COMMENTS].create_index([("note_id", 1), ("created_at", -1)])
    db[Collections.COMMENTS].create_index([("note_id", 1), ("score", -1), ("created_at", -1)])
    db[Collections.COMMENTS].create_index(
        [("note_id", 1), ("parent_id", 1), ("score", -1), ("created_at", -1), ("_id", -1)]
    )
    db[Collections.COMMENTS].create_index(
        [("note_id", 1), ("parent_id", 1), ("created_at", -1), ("_id", -1)]
    )
    db[Collections.COMMENTS].create_index([("user_id", 1), ("status", 1), ("created_at", -1)])
    db[Collections.COMMENTS].create_index([("parent_id", 1), ("status", 1)])
    db[Collections.COMMENTS].create_index([("status", 1), ("updated_at", -1), ("created_at", -1), ("_id", -1)])
    db[Collections.NOTIFICATIONS].create_index([("user_id", 1), ("created_at", -1)])
    db[Collections.NOTIFICATIONS].create_index([("user_id", 1), ("read", 1)])
    db[Collections.MODERATION_LOGS].create_index([("created_at", -1), ("_id", -1)])
    db[Collections.MODERATION_LOGS].create_index("moderator_id")
    db[Collections.MODERATION_LOGS].create_index("comment_id")
    db[Collections.QUIZ_ATTEMPTS].create_index([("user_id", 1), ("note_id", 1)], unique=True)

    db[Collections.ANNOTATIONS].create_index([("user_id", 1), ("lecture_id", 1), ("created_at", 1), ("_id", 1)])
    db[Collections.ANNOTATIONS].create_index([("user_id", 1), ("created_at", -1), ("_id", -1)])
    db[Collections.ANNOTATIONS].create_index([("user_id", 1), ("collection_id", 1), ("created_at", -1), ("_id", -1)])
    db[Collections.ANNOTATIONS].create_index([("user_id", 1), ("status", 1), ("created_at", -1), ("_id", -1)])
    db[Collections.ANNOTATIONS].create_index([("user_id", 1), ("color", 1), ("created_at", -1), ("_id", -1)])
    db[Collections.ANNOTATIONS].create_index([("user_id", 1), ("tags", 1), ("created_at", -1), ("_id", -1)])
    db[Collections.ANNOTATION_COLLECTIONS].create_index([("user_id", 1), ("name", 1)], unique=True)
    db[Collections.ANNOTATION_COLLECTIONS].create_index([("user_id", 1), ("created_at", -1)])
    db[Collections.ANNOTATION_QUOTAS].create_index("user_id")

    db[Collections.NOTES].create_index("note_id", unique=True)
    db[Collections.NOTES].create_index([("approval_status", 1), ("term_number", 1), ("subject_code", 1)])

    try:
        db[Collections.NONCES].create_index("nonce", unique=True)
        try:
            db[Collections.NONCES].create_index("created_at", expireAfterSeconds=300)
        except Exception:
            db[Collections.NONCES].drop_index("created_at_1")
            db[Collections.NONCES].create_index("created_at", expireAfterSeconds=300)
    except Exception as e_nonce_idx:
        logger.warning("Could not create index on nonces: %s", e_nonce_idx)

    try:
        db[Collections.CSRF_TOKENS].create_index("token", unique=True)
        db[Collections.CSRF_TOKENS].create_index("sub")
        try:
            db[Collections.CSRF_TOKENS].create_index("expires_at", expireAfterSeconds=0)
        except Exception:
            db[Collections.CSRF_TOKENS].drop_index("expires_at_1")
            db[Collections.CSRF_TOKENS].create_index("expires_at", expireAfterSeconds=0)
    except Exception as e_csrf_idx:
        logger.warning("Could not create index on csrf_tokens: %s", e_csrf_idx)


def get_mongo_db():
    """
    Returns the MongoDB Atlas database instance if MONGODB_URI is configured.
    Maintains a reusable connection pool across warm function invocations.
    Does not run DDL (index creation) on connection/request paths; use
    bootstrap_database() or `python scripts/seed_db.py` instead.
    Returns None if MONGODB_URI is empty (dev mode).
    """
    global _mongo_client, _mongo_db
    if not (settings.MONGODB_URI or "").strip():
        return None

    if _mongo_db is not None:
        return _mongo_db

    with _mongo_init_lock:
        if _mongo_db is not None:
            return _mongo_db
        try:
            from pymongo import MongoClient
            mongo_kwargs = {
                "maxPoolSize": 10,
                "maxIdleTimeMS": 60000,
                "serverSelectionTimeoutMS": 5000,
                "connectTimeoutMS": 5000,
                "socketTimeoutMS": 10000,
            }
            try:
                import certifi
                mongo_kwargs["tlsCAFile"] = certifi.where()
            except ImportError:
                pass

            _mongo_client = MongoClient(settings.MONGODB_URI, **mongo_kwargs)
            _mongo_db = _mongo_client[settings.MONGODB_DB_NAME]
            logger.info("MongoDB Atlas client initialized.")
            return _mongo_db
        except Exception as exc:
            logger.error("Failed to connect to MongoDB Atlas: %s", exc)
            return None


def verify_mongo_connection() -> None:
    """Executes a synchronous MongoDB ping command to verify live connectivity at startup."""
    db = get_mongo_db()
    if db is None:
        raise RuntimeError("MongoDB database connection is unavailable.")
    try:
        db.command("ping")
    except Exception:
        close_mongo_client()
        raise


def close_mongo_client() -> None:
    """Closes the singleton MongoClient cleanly during application shutdown."""
    global _mongo_client, _mongo_db
    with _mongo_init_lock:
        if _mongo_client is not None:
            try:
                _mongo_client.close()
            except Exception as exc:
                logger.warning("Error closing MongoDB client on shutdown: %s", exc)
        _mongo_client = None
        _mongo_db = None


_ensure_mongo_indexes = ensure_mongo_indexes


def bootstrap_database(
    db=None,
    *,
    force_overwrite: bool = False,
    create_indexes: bool = True,
    seed_notes: bool = True,
) -> dict:
    """
    Explicit database bootstrapper: ensures MongoDB indexes and seeds note
    fixtures without mutating process-local memory when MongoDB is active.
    Uses $setOnInsert by default so existing MongoDB note edits are preserved
    unless force_overwrite=True.
    """
    target_db = db if db is not None else get_mongo_db()
    if target_db is None:
        if settings.is_production:
            raise RuntimeError(
                "Cannot bootstrap production database: MongoDB connection is unavailable."
            )
        notes_count = seed_in_memory_notes(in_memory_store) if seed_notes else 0
        return {
            "backend": "memory",
            "indexes_created": False,
            "notes_seeded": notes_count,
        }

    if create_indexes:
        ensure_mongo_indexes(target_db)
    notes_count = (
        seed_mongo_notes(target_db, force_overwrite=force_overwrite) if seed_notes else 0
    )
    return {
        "backend": "mongodb",
        "db_name": target_db.name,
        "indexes_created": create_indexes,
        "notes_seeded": notes_count,
    }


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


__all__ = [
    "PROJECT_ROOT",
    "FIXTURES_DIR",
    "InMemoryStore",
    "in_memory_store",
    "is_special_email",
    "get_mongo_db",
    "verify_mongo_connection",
    "close_mongo_client",
    "get_db_or_fail",
    "ensure_mongo_indexes",
    "bootstrap_database",
    "ensure_in_memory_seeded",
    "seed_in_memory_notes",
    "seed_mongo_notes",
    "seed_initial_notes",
]
