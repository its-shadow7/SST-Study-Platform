"""Repository factory and FastAPI dependency provider."""
from api.core.database import ensure_in_memory_seeded, get_db_or_fail, in_memory_store
from api.repositories.base import RepositoryBundle
from api.repositories.collections import Collections
from api.repositories.memory import build_in_memory_repositories
from api.repositories.mongo import build_mongo_repositories


def get_repositories() -> RepositoryBundle:
    """
    Returns the active RepositoryBundle (MongoDB Atlas if connected,
    failing closed with 503 in production if MONGODB_URI is set and unreachable,
    or InMemoryStore in local dev/offline mode).
    """
    db = get_db_or_fail()
    if db is not None:
        return build_mongo_repositories(db)
    ensure_in_memory_seeded(in_memory_store)
    return build_in_memory_repositories(in_memory_store)


__all__ = [
    "Collections",
    "RepositoryBundle",
    "get_repositories",
    "build_in_memory_repositories",
    "build_mongo_repositories",
]
