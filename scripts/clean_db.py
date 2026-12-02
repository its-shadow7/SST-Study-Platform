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

from api.core.database import get_mongo_db
from api.repositories.collections import Collections


def clean_database(dry_run: bool = False):
    db = get_mongo_db()
    if db is None:
        print("[ERROR] Could not connect to MongoDB Atlas. Check MONGODB_URI in .env.")
        return

    print(f"Connected to MongoDB Atlas: {db.name}")

    # 1. Identify special admin user records from SPECIAL_EMAILS
    special_raw = os.getenv("SPECIAL_EMAILS", "")
    special_emails = [e.strip().lower() for e in special_raw.split(",") if e.strip()]
    special_users = list(db[Collections.USERS].find({"email": {"$in": special_emails}})) if special_emails else []
    special_ids = [str(u["_id"]) for u in special_users]

    if special_users:
        print(f"[PRESERVED] Found {len(special_users)} admin user records ({', '.join(special_emails)}). They will NOT be deleted.")
    else:
        print("[INFO] No special admin users found in DB yet.")

    # 2. Count items to delete
    comment_filter = {"user_id": {"$nin": special_ids}} if special_ids else {}
    comments_to_delete = db[Collections.COMMENTS].count_documents(comment_filter)

    user_filter = {"email": {"$nin": special_emails}} if special_emails else {}
    users_to_delete = db[Collections.USERS].count_documents(user_filter)

    session_filter = {"user_id": {"$nin": special_ids}} if special_ids else {}
    sessions_to_delete = db[Collections.SESSIONS].count_documents(session_filter)

    notif_filter = {"user_id": {"$nin": special_ids}} if special_ids else {}
    notifs_to_delete = db[Collections.NOTIFICATIONS].count_documents(notif_filter)

    logs_to_delete = db[Collections.MODERATION_LOGS].count_documents({})

    print("\n--- Items to be deleted ---")
    print(f"  Users:         {users_to_delete}")
    print(f"  Sessions:      {sessions_to_delete}")
    print(f"  Comments:      {comments_to_delete}")
    print(f"  Audit Logs:    {logs_to_delete}")
    print(f"  Notifications: {notifs_to_delete}")

    if dry_run:
        print("\n[DRY RUN] No changes were made.")
        return

    print("\nExecuting deletions...")
    res_comments = db[Collections.COMMENTS].delete_many(comment_filter)
    res_logs = db[Collections.MODERATION_LOGS].delete_many({})
    res_notifs = db[Collections.NOTIFICATIONS].delete_many(notif_filter)
    res_users = db[Collections.USERS].delete_many(user_filter)
    res_sessions = db[Collections.SESSIONS].delete_many(session_filter)

    print("[SUCCESS] Cleanup complete:")
    print(f"  Deleted {res_users.deleted_count} users")
    print(f"  Deleted {res_sessions.deleted_count} sessions")
    print(f"  Deleted {res_comments.deleted_count} comments")
    print(f"  Deleted {res_logs.deleted_count} moderation logs")
    print(f"  Deleted {res_notifs.deleted_count} notifications")


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    clean_database(dry_run=dry)
