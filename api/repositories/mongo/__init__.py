"""MongoDB Atlas repository adapter package implementing RepositoryBundle."""
from api.repositories.base import RepositoryBundle
from api.repositories.mongo.common import _author_lookup_stages, _id_query
from api.repositories.mongo.community import _MongoCommentsRepo, _MongoNotificationsRepo
from api.repositories.mongo.content import _MongoBookmarksRepo, _MongoNotesRepo
from api.repositories.mongo.users import _MongoUsersRepo
from api.repositories.mongo.workspace import _MongoQuizzesRepo
from api.repositories.mongo.annotations import _MongoAnnotationsRepo


def build_mongo_repositories(db) -> RepositoryBundle:
    """Builds a RepositoryBundle backed by the provided PyMongo database."""
    return RepositoryBundle(
        users=_MongoUsersRepo(db),
        bookmarks=_MongoBookmarksRepo(db),
        notes=_MongoNotesRepo(db),
        comments=_MongoCommentsRepo(db),
        notifications=_MongoNotificationsRepo(db),
        quizzes=_MongoQuizzesRepo(db),
        annotations=_MongoAnnotationsRepo(db),
    )


__all__ = [
    "_id_query",
    "_author_lookup_stages",
    "_MongoUsersRepo",
    "_MongoBookmarksRepo",
    "_MongoNotesRepo",
    "_MongoCommentsRepo",
    "_MongoNotificationsRepo",
    "_MongoQuizzesRepo",
    "_MongoAnnotationsRepo",
    "build_mongo_repositories",
]
