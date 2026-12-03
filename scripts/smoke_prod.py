#!/usr/bin/env python3
"""
Read-only production smoke test script for SST Study Platform.

Performs strictly non-mutating GET checks against a live deployment without
writing test data, altering indexes, or leaking credentials/user content.

Environment variables:
  SMOKE_BASE_URL      (required) Base URL, e.g. https://sst-study-platform.vercel.app
  SMOKE_BEARER_TOKEN  (optional) Valid bearer JWT/access token for authenticated checks
  SMOKE_NOTE_ID       (optional) Lecture note_id to probe (default: cn-t5-l02)
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional, Tuple


_PRIVATE_COMMENT_FIELDS = frozenset(
    {
        "upvoted_by",
        "downvoted_by",
        "reported_by",
        "report_history",
        "moderation_reasons",
    }
)


def _http_get_json(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Tuple[int, Any, float]:
    req = urllib.request.Request(url, method="GET", headers=headers or {})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            return resp.status, json.loads(raw), elapsed_ms
    except urllib.error.HTTPError as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        return exc.code, None, elapsed_ms


def _record_result(name: str, ok: bool, latency_ms: float, detail: str = "") -> bool:
    tag = "PASS" if ok else "FAIL"
    suffix = f" ({detail})" if detail else ""
    print(f"[{tag}] {name} — {latency_ms:.1f} ms{suffix}")
    return ok


def main() -> int:
    base_url = (os.environ.get("SMOKE_BASE_URL") or "").strip().rstrip("/")
    if not base_url:
        print(
            "ERROR: SMOKE_BASE_URL is required (e.g. https://your-deployment.vercel.app).",
            file=sys.stderr,
        )
        return 1

    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        print("ERROR: SMOKE_BASE_URL must be a valid http(s) URL.", file=sys.stderr)
        return 1

    note_id = (os.environ.get("SMOKE_NOTE_ID") or "cn-t5-l02").strip()
    bearer_token = (os.environ.get("SMOKE_BEARER_TOKEN") or "").strip()

    failures = 0

    # 1. GET /api/health
    try:
        code, body, ms = _http_get_json(f"{base_url}/api/health")
        ok = code == 200 and isinstance(body, dict) and body.get("status") == "ok"
        if not _record_result("GET /api/health", ok, ms, f"status={code}"):
            failures += 1
    except Exception as exc:
        _record_result("GET /api/health", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    # 2. GET /api/health/ready
    try:
        code, body, ms = _http_get_json(f"{base_url}/api/health/ready")
        checks = body.get("checks", {}) if isinstance(body, dict) else {}
        ok = (
            code == 200
            and isinstance(body, dict)
            and body.get("status") == "ready"
            and checks.get("mongodb") == "ok"
            and checks.get("redis") == "ok"
            and checks.get("catalogue") == "ok"
        )
        detail = (
            f"status={code}, mongodb={checks.get('mongodb')}, "
            f"redis={checks.get('redis')}, catalogue={checks.get('catalogue')}"
        )
        if not _record_result("GET /api/health/ready", ok, ms, detail):
            failures += 1
    except Exception as exc:
        _record_result("GET /api/health/ready", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    # 3. GET /api/curriculum/config
    try:
        code, body, ms = _http_get_json(f"{base_url}/api/curriculum/config")
        ok = (
            code == 200
            and isinstance(body, dict)
            and isinstance(body.get("total_terms"), int)
            and body.get("total_terms", 0) > 0
            and bool(body.get("allowed_domain"))
        )
        if not _record_result("GET /api/curriculum/config", ok, ms, f"status={code}"):
            failures += 1
    except Exception as exc:
        _record_result("GET /api/curriculum/config", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    # 4. GET /api/auth/nonce
    try:
        code, body, ms = _http_get_json(f"{base_url}/api/auth/nonce")
        nonce = body.get("nonce") if isinstance(body, dict) else None
        ok = code == 200 and isinstance(nonce, str) and len(nonce) >= 16
        if not _record_result("GET /api/auth/nonce", ok, ms, f"status={code}"):
            failures += 1
    except Exception as exc:
        _record_result("GET /api/auth/nonce", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    # 5. Optional authenticated read-only checks
    if not bearer_token:
        print(
            "[SKIP] Authenticated endpoints (/api/notes, note detail, comments, scratchpad) — "
            "SMOKE_BEARER_TOKEN not provided."
        )
    else:
        auth_headers = {"Authorization": f"Bearer {bearer_token}"}

        # 5a. GET /api/notes
        try:
            code, body, ms = _http_get_json(f"{base_url}/api/notes", headers=auth_headers)
            ok = code == 200 and isinstance(body, list) and len(body) > 0
            detail = f"status={code}, count={len(body) if isinstance(body, list) else 'invalid'}"
            if not _record_result("GET /api/notes", ok, ms, detail):
                failures += 1
        except Exception as exc:
            _record_result("GET /api/notes", False, 0.0, f"error={type(exc).__name__}")
            failures += 1

        # 5b. GET /api/notes/{note_id}
        encoded_note_id = urllib.parse.quote(note_id, safe="")
        try:
            code, body, ms = _http_get_json(
                f"{base_url}/api/notes/{encoded_note_id}", headers=auth_headers
            )
            ok = (
                code == 200
                and isinstance(body, dict)
                and body.get("note_id") == note_id
                and isinstance(body.get("sections"), list)
            )
            if not _record_result(f"GET /api/notes/{note_id}", ok, ms, f"status={code}"):
                failures += 1
        except Exception as exc:
            _record_result(
                f"GET /api/notes/{note_id}", False, 0.0, f"error={type(exc).__name__}"
            )
            failures += 1

        # 5c. GET /api/notes/{note_id}/comments?sort=top&limit=5 (verify pagination + zero privacy leak)
        try:
            code, body, ms = _http_get_json(
                f"{base_url}/api/notes/{encoded_note_id}/comments?sort=top&limit=5",
                headers=auth_headers,
            )
            comments = body.get("comments") if isinstance(body, dict) else None
            leaked_fields = sorted(
                {
                    field
                    for c in (comments or [])
                    if isinstance(c, dict)
                    for field in _PRIVATE_COMMENT_FIELDS
                    if field in c
                }
            )
            ok = (
                code == 200
                and isinstance(body, dict)
                and isinstance(comments, list)
                and "has_more" in body
                and "next_cursor" in body
                and not leaked_fields
            )
            detail = f"status={code}, count={len(comments) if isinstance(comments, list) else 'invalid'}"
            if leaked_fields:
                detail += f", leaked_fields={leaked_fields}"
            if not _record_result(
                f"GET /api/notes/{note_id}/comments?sort=top&limit=5", ok, ms, detail
            ):
                failures += 1
        except Exception as exc:
            _record_result(
                f"GET /api/notes/{note_id}/comments?sort=top&limit=5",
                False,
                0.0,
                f"error={type(exc).__name__}",
            )
            failures += 1

        # 5d. GET /api/notes/{note_id}/scratchpad
        try:
            code, body, ms = _http_get_json(
                f"{base_url}/api/notes/{encoded_note_id}/scratchpad", headers=auth_headers
            )
            ok = code == 200 and isinstance(body, dict)
            if not _record_result(
                f"GET /api/notes/{note_id}/scratchpad", ok, ms, f"status={code}"
            ):
                failures += 1
        except Exception as exc:
            _record_result(
                f"GET /api/notes/{note_id}/scratchpad",
                False,
                0.0,
                f"error={type(exc).__name__}",
            )
            failures += 1

    if failures:
        print(f"Production smoke check finished with {failures} failure(s).", file=sys.stderr)
        return 1

    print("All enabled read-only production smoke checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
