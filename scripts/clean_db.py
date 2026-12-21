"""
Database cleanup script for SST Study Platform.
Removes non-preserved user accounts, sessions, comments, moderation audit logs,
and notifications from MongoDB Atlas while preserving any accounts configured
in SPECIAL_EMAILS.
"""

import os
import sys

try:
    import pymongo  # noqa: F401
    from dotenv import load_dotenv  # noqa: F401
except ImportError as exc:
    print(
        f"[ERROR] Missing required backend dependencies for '{sys.executable}': {exc}\n"
        f"Install them with: {sys.executable} -m pip install -r api/requirements.txt",
        file=sys.stderr,
    )
    sys.exit(1)

# Add project root to sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.core.config import settings
from api.core.database import get_mongo_db, verify_mongo_connection
from api.repositories.collections import Collections


def clean_database(dry_run: bool = True, *, confirm: bool = False, allow_production: bool = False) -> int:
    effective_dry_run = dry_run or not confirm
    if not effective_dry_run and settings.is_production and not allow_production:
        print(
            "[ERROR] Refusing destructive cleanup in production without --allow-production.",
            file=sys.stderr,
        )
        return 1

    db = get_mongo_db()
    if db is None:
        print("[ERROR] Could not connect to MongoDB Atlas. Check MONGODB_URI in .env.", file=sys.stderr)
        return 1

    try:
        verify_mongo_connection()
    except Exception as exc:
        print(f"[ERROR] MongoDB connectivity check failed ({type(exc).__name__}).", file=sys.stderr)
        return 1

    print(f"Connected to MongoDB Atlas: {db.name}")

    # 1. Identify special admin user records from SPECIAL_EMAILS
    special_raw = settings.SPECIAL_EMAILS or os.getenv("SPECIAL_EMAILS", "")
    special_emails = [e.strip().lower() for e in special_raw.split(",") if e.strip()]
    special_users = list(db[Collections.USERS].find({"email": {"$in": special_emails}})) if special_emails else []
    special_ids = [str(u["_id"]) for u in special_users]

    if not special_emails:
        print("[WARNING] SPECIAL_EMAILS is empty — ALL users would be deleted on confirmed execution!")
    elif special_users:
        print(f"[PRESERVED] Found {len(special_users)} admin user records ({', '.join(special_emails)}). They will NOT be deleted.")
    else:
        print("[INFO] No special admin users found in DB yet.")

    # 2. Count items to delete
    user_id_filter = {"user_id": {"$nin": special_ids}} if special_ids else {}
    comment_filter = user_id_filter
    comments_to_delete = db[Collections.COMMENTS].count_documents(comment_filter)

    user_filter = {"email": {"$nin": special_emails}} if special_emails else {}
    users_to_delete = db[Collections.USERS].count_documents(user_filter)

    session_filter = user_id_filter
    sessions_to_delete = db[Collections.SESSIONS].count_documents(session_filter)
    history_to_delete = db[Collections.REFRESH_TOKEN_HISTORY].count_documents(user_id_filter)
    bookmarks_to_delete = db[Collections.BOOKMARKS].count_documents(user_id_filter)
    quizzes_to_delete = db[Collections.QUIZ_ATTEMPTS].count_documents(user_id_filter)
    annotations_to_delete = db[Collections.ANNOTATIONS].count_documents(user_id_filter)
    ann_cols_to_delete = db[Collections.ANNOTATION_COLLECTIONS].count_documents(user_id_filter)
    ann_quotas_to_delete = db[Collections.ANNOTATION_QUOTAS].count_documents(user_id_filter)

    notif_filter = user_id_filter
    notifs_to_delete = db[Collections.NOTIFICATIONS].count_documents(notif_filter)

    logs_to_delete = db[Collections.MODERATION_LOGS].count_documents({})
    csrf_to_delete = db[Collections.CSRF_TOKENS].count_documents({})
    nonces_to_delete = db[Collections.NONCES].count_documents({})

    print("\n--- Items to be deleted ---")
    print(f"  Users:                 {users_to_delete}")
    print(f"  Sessions:              {sessions_to_delete}")
    print(f"  Refresh Token History: {history_to_delete}")
    print(f"  Bookmarks:             {bookmarks_to_delete}")
    print(f"  Quiz Attempts:         {quizzes_to_delete}")
    print(f"  Annotations:           {annotations_to_delete}")
    print(f"  Annotation Collections:{ann_cols_to_delete}")
    print(f"  Annotation Quotas:     {ann_quotas_to_delete}")
    print(f"  Comments:              {comments_to_delete}")
    print(f"  Audit Logs:            {logs_to_delete}")
    print(f"  Notifications:         {notifs_to_delete}")
    print(f"  CSRF Tokens:           {csrf_to_delete}")
    print(f"  Nonces:                {nonces_to_delete}")

    if effective_dry_run:
        print("\n[DRY RUN] No changes were made. Pass --confirm to execute deletions.")
        return 0

    print("\nExecuting deletions...")
    res_comments = db[Collections.COMMENTS].delete_many(comment_filter)
    res_logs = db[Collections.MODERATION_LOGS].delete_many({})
    res_notifs = db[Collections.NOTIFICATIONS].delete_many(notif_filter)
    res_bookmarks = db[Collections.BOOKMARKS].delete_many(user_id_filter)
    res_quizzes = db[Collections.QUIZ_ATTEMPTS].delete_many(user_id_filter)
    res_annotations = db[Collections.ANNOTATIONS].delete_many(user_id_filter)
    res_ann_cols = db[Collections.ANNOTATION_COLLECTIONS].delete_many(user_id_filter)
    res_ann_quotas = db[Collections.ANNOTATION_QUOTAS].delete_many(user_id_filter)
    res_history = db[Collections.REFRESH_TOKEN_HISTORY].delete_many(user_id_filter)
    res_sessions = db[Collections.SESSIONS].delete_many(session_filter)
    res_csrf = db[Collections.CSRF_TOKENS].delete_many({})
    res_nonces = db[Collections.NONCES].delete_many({})
    res_users = db[Collections.USERS].delete_many(user_filter)

    print("[SUCCESS] Cleanup complete:")
    print(f"  Deleted {res_users.deleted_count} users")
    print(f"  Deleted {res_sessions.deleted_count} sessions")
    print(f"  Deleted {res_history.deleted_count} refresh token history records")
    print(f"  Deleted {res_bookmarks.deleted_count} bookmarks")
    print(f"  Deleted {res_quizzes.deleted_count} quiz attempts")
    print(f"  Deleted {res_annotations.deleted_count} annotations")
    print(f"  Deleted {res_ann_cols.deleted_count} annotation collections")
    print(f"  Deleted {res_ann_quotas.deleted_count} annotation quotas")
    print(f"  Deleted {res_comments.deleted_count} comments")
    print(f"  Deleted {res_logs.deleted_count} moderation logs")
    print(f"  Deleted {res_notifs.deleted_count} notifications")
    print(f"  Deleted {res_csrf.deleted_count} CSRF tokens")
    print(f"  Deleted {res_nonces.deleted_count} nonces")
    return 0


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    confirm_flag = "--confirm" in sys.argv and not dry
    allow_prod = "--allow-production" in sys.argv
    raise SystemExit(
        clean_database(dry_run=not confirm_flag, confirm=confirm_flag, allow_production=allow_prod)
    )
