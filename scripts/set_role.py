from datetime import datetime, timezone
import sys
from pathlib import Path

# Add project root to sys.path
project_root = str(Path(__file__).resolve().parent.parent)
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from api.core.database import get_mongo_db
from api.core.security import is_special_email, revoke_all_csrf_tokens_for_sub
from api.repositories.collections import Collections

_ROLE_RANK = {"student": 0, "moderator": 1, "admin": 2}


def apply_role_change(db, target_identifier: str, new_role: str) -> dict:
    """
    Validates and applies a role change, logs an audit entry, and immediately revokes
    all active sessions, refresh-token history, and CSRF tokens on role demotion.
    """
    clean_identifier = target_identifier.strip().lower()
    clean_role = new_role.strip().lower()
    if clean_role not in _ROLE_RANK:
        raise ValueError(
            f"Invalid role '{clean_role}'. Allowed roles are: student, moderator, admin"
        )

    query = {"$or": [{"email": clean_identifier}, {"username": clean_identifier}]}
    user = db[Collections.USERS].find_one(query)
    if not user:
        raise LookupError(f"User not found matching identifier: '{target_identifier.strip()}'")

    if user.get("status", "active") != "active":
        raise PermissionError(
            f"Refusing to update role for non-active account '{user.get('email')}' "
            f"(status={user.get('status')})."
        )

    user_email = str(user.get("email") or "")
    if clean_role != "admin" and is_special_email(user_email):
        raise PermissionError(
            f"Refusing to set role='{clean_role}' for '{user_email}': "
            "this email is listed in SPECIAL_EMAILS and is granted admin privileges at runtime. "
            "Remove it from SPECIAL_EMAILS first."
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    old_role = str(user.get("role") or "student").lower()
    is_demotion = _ROLE_RANK.get(clean_role, 0) < _ROLE_RANK.get(old_role, 0)
    update_doc: dict = {"$set": {"role": clean_role, "updated_at": now_iso}}
    if is_demotion:
        update_doc["$inc"] = {"token_version": 1}
    db[Collections.USERS].update_one({"_id": user["_id"]}, update_doc)

    sessions_revoked = False
    if is_demotion:
        user_id = str(user["_id"])
        db[Collections.SESSIONS].delete_many({"user_id": user_id})
        db[Collections.REFRESH_TOKEN_HISTORY].delete_many({"user_id": user_id})
        google_sub_id = user.get("google_sub_id")
        if google_sub_id:
            sub_str = str(google_sub_id)
            db[Collections.CSRF_TOKENS].delete_many({"sub": sub_str})
            revoke_all_csrf_tokens_for_sub(sub_str, best_effort=True)
        sessions_revoked = True

    db[Collections.MODERATION_LOGS].insert_one(
        {
            "action": "role_changed",
            "comment_id": f"user:{user['_id']}",
            "moderator_id": "cli:set_role",
            "moderator_name": "CLI Operator",
            "moderator_role": "admin",
            "note_id": None,
            "comment_content": None,
            "reason": (
                f"Changed role from '{old_role}' to '{clean_role}' via scripts/set_role.py"
                + (" (sessions and access tokens revoked)" if sessions_revoked else "")
            ),
            "created_at": now_iso,
        }
    )

    return {
        "email": user_email,
        "username": user.get("username"),
        "old_role": old_role,
        "new_role": clean_role,
        "sessions_revoked": sessions_revoked,
        "token_version_incremented": is_demotion,
    }


def print_usage():
    print("""
Usage:
  python scripts/set_role.py <email_or_username> <student|moderator|admin>
  python scripts/set_role.py --list

Examples:
  python scripts/set_role.py student.25bcs00001@sst.scaler.com admin
  python scripts/set_role.py mod_user moderator
  python scripts/set_role.py --list
""")


def main():
    if len(sys.argv) < 2:
        print_usage()
        sys.exit(1)

    db = get_mongo_db()
    if db is None:
        print("\n[!] MongoDB Atlas connection is not configured or unavailable.")
        print("    Check your MONGODB_URI setting in .env.")
        sys.exit(1)

    if sys.argv[1] == "--list":
        users = list(db[Collections.USERS].find({}, {"email": 1, "username": 1, "display_name": 1, "role": 1}))
        if not users:
            print("\nNo users found in database.")
            return

        print(f"\nFound {len(users)} users in SST Study Platform:")
        print(f"{'Username':<25} {'Role':<12} {'Email':<35} {'Display Name'}")
        print("-" * 90)
        for u in users:
            uname = u.get("username") or "[no username]"
            role = u.get("role") or "student"
            email = u.get("email") or "[no email]"
            dname = u.get("display_name") or ""
            print(f"{uname:<25} {role:<12} {email:<35} {dname}")
        print("-" * 90)
        return

    if len(sys.argv) < 3:
        print_usage()
        sys.exit(1)

    target_identifier = sys.argv[1].strip()
    new_role = sys.argv[2].strip().lower()

    try:
        result = apply_role_change(db, target_identifier, new_role)
    except ValueError as exc:
        print(f"\n[!] {exc}")
        sys.exit(1)
    except LookupError as exc:
        print(f"\n[!] {exc}")
        print("    Ensure the student has logged in at least once via Google GIS.")
        sys.exit(1)
    except PermissionError as exc:
        print(f"\n[!] {exc}")
        sys.exit(1)

    print(f"\n[OK] Successfully updated role for '{result['email']}' (@{result['username']})")
    print(f"     Old Role: {result['old_role']}  -->  New Role: {result['new_role']}")
    if result["sessions_revoked"]:
        print("     Active sessions, refresh history, CSRF tokens, and prior access tokens were revoked.")


if __name__ == "__main__":
    main()
