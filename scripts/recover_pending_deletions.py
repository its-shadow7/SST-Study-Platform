#!/usr/bin/env python3
"""
Operational recovery script for accounts left in `status='deletion_pending'`
after an interrupted account-deletion request.

Default mode is dry-run; pass --confirm to resume and complete deletions.
Logs only user IDs and timestamps (never emails, usernames, or PII).
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from api.core.config import settings
from api.core.database import verify_mongo_connection
from api.core.logging_config import configure_logging
from api.repositories import RepositoryBundle, get_repositories

_MIN_LIMIT = 1
_MAX_LIMIT = 500


def _validate_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < _MIN_LIMIT or limit > _MAX_LIMIT:
        raise ValueError(f"limit must be an integer between {_MIN_LIMIT} and {_MAX_LIMIT}.")
    return limit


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
    safe_limit = _validate_limit(int(limit))
    pending = repos.users.list_pending_deletions(limit=safe_limit)
    backlog_may_remain = len(pending) >= safe_limit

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

    if backlog_may_remain:
        print(
            f"[WARNING] Backlog may remain: found={len(pending)} hit limit={safe_limit}; "
            "re-run to process additional pending accounts.",
            file=sys.stderr,
        )

    return {
        "dry_run": not confirm,
        "found": len(pending),
        "recovered": len(recovered),
        "failed": len(failed),
        "backlog_may_remain": backlog_may_remain,
        "recovered_ids": recovered,
        "failures": failed,
    }


def _parse_limit_arg(raw: str) -> int:
    try:
        val = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Expected integer between {_MIN_LIMIT} and {_MAX_LIMIT}.") from exc
    if val < _MIN_LIMIT or val > _MAX_LIMIT:
        raise argparse.ArgumentTypeError(f"Must be between {_MIN_LIMIT} and {_MAX_LIMIT}.")
    return val


def main() -> int:
    configure_logging(json_logs=settings.is_production, level=logging.INFO)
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
        type=_parse_limit_arg,
        default=50,
        help="Maximum number of pending accounts to process in this run (1-500, default: 50).",
    )
    args = parser.parse_args()

    if not (settings.MONGODB_URI or "").strip():
        print(
            "ERROR: MONGODB_URI is not configured. Refusing to fall back to in-memory storage.",
            file=sys.stderr,
        )
        return 1

    try:
        verify_mongo_connection()
    except Exception as exc:
        print(
            f"ERROR: MongoDB connectivity check failed ({type(exc).__name__}).",
            file=sys.stderr,
        )
        return 1

    repos = get_repositories()
    try:
        summary = recover_pending_deletions(repos, confirm=args.confirm, limit=args.limit)
    except Exception as exc:
        print(
            f"ERROR: Failed to list pending deletions ({type(exc).__name__}).",
            file=sys.stderr,
        )
        return 1

    mode = "APPLIED" if not summary["dry_run"] else "DRY-RUN"
    print(
        f"[{mode}] found={summary['found']} recovered={summary['recovered']} "
        f"failed={summary['failed']} backlog_may_remain={str(summary['backlog_may_remain']).lower()}"
    )
    return 1 if summary["failed"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
