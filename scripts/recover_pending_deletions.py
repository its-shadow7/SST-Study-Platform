#!/usr/bin/env python3
"""
Operational recovery script for accounts left in `status='deletion_pending'`
after an interrupted account-deletion request.

Default mode is dry-run; pass --confirm to resume and complete deletions.
Logs only user IDs and timestamps (never emails, usernames, or PII).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from api.core.database import get_mongo_db
from api.repositories import RepositoryBundle, get_repositories


def recover_pending_deletions(
    repos: RepositoryBundle,
    *,
    confirm: bool = False,
    limit: int = 50,
) -> Dict[str, Any]:
    """
    Lists accounts in `status='deletion_pending'` and, when `confirm=True`,
    re-runs idempotent `delete_cascade` for each up to `limit`.
    """
    safe_limit = max(1, min(int(limit), 500))
    pending = repos.users.list_pending_deletions(limit=safe_limit)

    recovered: List[str] = []
    failed: List[Dict[str, str]] = []

    for doc in pending:
        uid = str(doc["user_id"])
        started_at = str(doc.get("deletion_started_at") or "unknown")
        if not confirm:
            print(f"[DRY-RUN] pending user_id={uid} deletion_started_at={started_at}")
            continue
        try:
            repos.users.delete_cascade(uid, raw_id=doc.get("_id"))
            recovered.append(uid)
            print(f"[RECOVERED] user_id={uid} deletion_started_at={started_at}")
        except Exception as exc:
            err_type = type(exc).__name__
            failed.append({"user_id": uid, "error_type": err_type})
            print(
                f"[FAILED] user_id={uid} deletion_started_at={started_at} error={err_type}",
                file=sys.stderr,
            )

    return {
        "dry_run": not confirm,
        "found": len(pending),
        "recovered": len(recovered),
        "failed": len(failed),
        "recovered_ids": recovered,
        "failures": failed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Recover interrupted account deletions stuck in deletion_pending."
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Execute delete_cascade for pending accounts (omit for dry-run).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum number of pending accounts to process in this run (1-500, default: 50).",
    )
    args = parser.parse_args()

    db = get_mongo_db()
    if db is None:
        print("ERROR: MONGODB_URI is not configured or MongoDB is unavailable.", file=sys.stderr)
        return 1

    repos = get_repositories()
    summary = recover_pending_deletions(repos, confirm=args.confirm, limit=args.limit)
    mode = "APPLIED" if not summary["dry_run"] else "DRY-RUN"
    print(
        f"[{mode}] found={summary['found']} recovered={summary['recovered']} "
        f"failed={summary['failed']}"
    )
    return 1 if summary["failed"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
