#!/usr/bin/env python3
"""
Read-only production smoke test script for SST Study Platform.

Performs strictly non-mutating checks against a live deployment without
writing test data, altering indexes, or leaking credentials/user content.

Environment variables:
  SMOKE_BASE_URL       (required) Base URL, e.g. https://sst-study-platform.vercel.app
  SMOKE_CLIENT_SECRET  (preferred) Shared secret exchanged for a 120s read_only_smoke JWT
  SMOKE_BEARER_TOKEN   (fallback) Valid bearer JWT/access token if SMOKE_CLIENT_SECRET is unset
  SMOKE_NOTE_ID        (optional) Lecture note_id to probe (default: cn-t5-l02)
  SMOKE_REQUIRE_AUTH   (optional) Case-insensitive true/1/yes to fail when auth is missing
"""

from __future__ import annotations

import argparse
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
_QUIZ_SECRET_FIELDS = frozenset({"correctOptionIds", "is_correct", "explanation"})
_MAX_ERROR_BODY_BYTES = 4096


def should_require_auth(cli_flag: bool, env_value: Optional[str]) -> bool:
    if cli_flag:
        return True
    return (env_value or "").strip().lower() in ("1", "true", "yes")


def _safe_parse_json(raw_bytes: bytes) -> Tuple[Any, bool]:
    if not raw_bytes:
        return None, False
    try:
        return json.loads(raw_bytes.decode("utf-8", errors="replace")), True
    except json.JSONDecodeError:
        return None, False


def _format_error_detail(code: int, body: Any) -> str:
    parts = [f"status={code}"]
    if isinstance(body, dict):
        err_code = body.get("error")
        if isinstance(err_code, str) and err_code:
            parts.append(f"error={err_code}")
        req_id = body.get("request_id")
        if isinstance(req_id, str) and req_id:
            parts.append(f"request_id={req_id}")
    return ", ".join(parts)


def _http_request_json(
    method: str,
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Tuple[int, Any, float, bool]:
    data = b"" if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            parsed, is_json = _safe_parse_json(raw)
            return resp.status, parsed, elapsed_ms, is_json
    except urllib.error.HTTPError as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        parsed = None
        is_json = False
        try:
            err_raw = exc.read(_MAX_ERROR_BODY_BYTES)
            parsed, is_json = _safe_parse_json(err_raw)
        except Exception:
            pass
        return exc.code, parsed, elapsed_ms, is_json


def _http_get_json(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Tuple[int, Any, float, bool]:
    return _http_request_json("GET", url, headers=headers, timeout=timeout)


def _http_post_json(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Tuple[int, Any, float, bool]:
    return _http_request_json("POST", url, headers=headers, timeout=timeout)


def _contains_forbidden_keys(obj: Any, forbidden: frozenset[str]) -> list[str]:
    found: set[str] = set()
    stack = [obj]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            for k, v in current.items():
                if k in forbidden:
                    found.add(str(k))
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(current, list):
            for item in current:
                if isinstance(item, (dict, list)):
                    stack.append(item)
    return sorted(found)


def validate_readiness_payload(code: int, body: Any, is_json: bool = True) -> Tuple[bool, str]:
    checks = body.get("checks", {}) if isinstance(body, dict) else {}
    ok = (
        code == 200
        and is_json
        and isinstance(body, dict)
        and body.get("status") == "ready"
        and checks.get("mongodb") == "ok"
        and checks.get("redis") == "ok"
        and checks.get("catalogue") == "ok"
    )
    if not is_json and code == 200:
        return False, f"status={code}, non_json=true"
    detail = (
        f"status={code}, mongodb={checks.get('mongodb')}, "
        f"redis={checks.get('redis')}, catalogue={checks.get('catalogue')}"
    )
    if isinstance(body, dict) and body.get("request_id"):
        detail += f", request_id={body['request_id']}"
    return ok, detail


def validate_note_payload(
    code: int,
    body: Any,
    note_id: str,
    *,
    is_json: bool = True,
    expected_version_raw: str = "",
    expected_checksum: str = "",
) -> Tuple[bool, str]:
    if code != 200:
        return False, _format_error_detail(code, body)
    if not is_json or not isinstance(body, dict):
        return False, f"status={code}, non_json=true"
    if body.get("note_id") != note_id:
        return False, f"status={code}, note_id_mismatch"
    sections = body.get("sections")
    if not isinstance(sections, list):
        return False, f"status={code}, invalid_sections"

    content_format = body.get("content_format", "legacy_json")
    pkg = body.get("html_package")
    if content_format == "html_package":
        if (
            not isinstance(pkg, dict)
            or not isinstance(pkg.get("current_version"), int)
            or pkg.get("current_version", 0) < 1
            or not bool(pkg.get("content_checksum"))
        ):
            return False, f"status={code}, invalid_html_package"
    elif len(sections) == 0:
        return False, f"status={code}, empty_sections"

    if expected_version_raw:
        if not isinstance(pkg, dict) or int(pkg.get("current_version", -1)) != int(expected_version_raw):
            return False, f"status={code}, version_mismatch"
    if expected_checksum:
        if not isinstance(pkg, dict) or pkg.get("content_checksum") != expected_checksum:
            return False, f"status={code}, checksum_mismatch"

    leaked_quiz_fields = _contains_forbidden_keys(body.get("quiz"), _QUIZ_SECRET_FIELDS)
    if leaked_quiz_fields:
        return False, f"status={code}, leaked_quiz_fields={leaked_quiz_fields}"

    return True, f"status={code}, format={content_format}, sections={len(sections)}"


def validate_comments_payload(code: int, body: Any, is_json: bool = True) -> Tuple[bool, str]:
    if code != 200:
        return False, _format_error_detail(code, body)
    if not is_json or not isinstance(body, dict):
        return False, f"status={code}, non_json=true"
    comments = body.get("comments")
    if not isinstance(comments, list) or "has_more" not in body or "next_cursor" not in body:
        return False, f"status={code}, invalid_comments_envelope"
    leaked_fields = sorted(
        {
            field
            for c in comments
            if isinstance(c, dict)
            for field in _PRIVATE_COMMENT_FIELDS
            if field in c
        }
    )
    detail = f"status={code}, checked_comments={len(comments)}"
    if leaked_fields:
        return False, f"{detail}, leaked_fields={leaked_fields}"
    return True, detail


def resolve_smoke_bearer_token(
    base_url: str,
    smoke_secret: str,
    bearer_token: str,
) -> Tuple[str, Optional[bool], float, str]:
    """
    Prefers short-lived service JWT minted from `SMOKE_CLIENT_SECRET` over static
    `SMOKE_BEARER_TOKEN`. Returns `(token, exchange_ok_or_none, elapsed_ms, detail)`.
    """
    if smoke_secret:
        code, tok_body, ms, is_json = _http_post_json(
            f"{base_url}/api/auth/smoke-token",
            headers={"X-Smoke-Secret": smoke_secret},
        )
        if code == 200 and is_json and isinstance(tok_body, dict) and tok_body.get("access_token"):
            return str(tok_body["access_token"]), True, ms, f"status={code}"
        if not is_json and code == 200:
            return "", False, ms, f"status={code}, non_json=true"
        return "", False, ms, _format_error_detail(code, tok_body)
    return bearer_token, None, 0.0, ""


def _record_result(name: str, ok: bool, latency_ms: float, detail: str = "") -> bool:
    tag = "PASS" if ok else "FAIL"
    suffix = f" ({detail})" if detail else ""
    print(f"[{tag}] {name} — {latency_ms:.1f} ms{suffix}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only production smoke test.")
    parser.add_argument(
        "--require-auth",
        action="store_true",
        help="Fail if SMOKE_CLIENT_SECRET / SMOKE_BEARER_TOKEN is missing instead of skipping authenticated checks.",
    )
    parser.add_argument(
        "--health-only",
        action="store_true",
        help="Run only unauthenticated health, readiness, curriculum, and nonce checks.",
    )
    args = parser.parse_args()
    require_auth = should_require_auth(args.require_auth, os.environ.get("SMOKE_REQUIRE_AUTH"))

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
    smoke_secret = (os.environ.get("SMOKE_CLIENT_SECRET") or "").strip()
    static_bearer_token = (os.environ.get("SMOKE_BEARER_TOKEN") or "").strip()
    expected_version_raw = (os.environ.get("SMOKE_EXPECTED_VERSION") or "").strip()
    expected_checksum = (os.environ.get("SMOKE_EXPECTED_CHECKSUM") or "").strip()

    failures = 0

    # 1. GET /api/health
    try:
        code, body, ms, is_json = _http_get_json(f"{base_url}/api/health")
        ok = code == 200 and is_json and isinstance(body, dict) and body.get("status") == "ok"
        detail = f"status={code}, non_json=true" if (code == 200 and not is_json) else _format_error_detail(code, body)
        if not _record_result("GET /api/health", ok, ms, detail):
            failures += 1
    except Exception as exc:
        _record_result("GET /api/health", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    # 2. GET /api/health/ready
    try:
        code, body, ms, is_json = _http_get_json(f"{base_url}/api/health/ready")
        ok, detail = validate_readiness_payload(code, body, is_json=is_json)
        if not _record_result("GET /api/health/ready", ok, ms, detail):
            failures += 1
    except Exception as exc:
        _record_result("GET /api/health/ready", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    # 3. GET /api/curriculum/config
    try:
        code, body, ms, is_json = _http_get_json(f"{base_url}/api/curriculum/config")
        ok = (
            code == 200
            and is_json
            and isinstance(body, dict)
            and isinstance(body.get("total_terms"), int)
            and body.get("total_terms", 0) > 0
            and bool(body.get("allowed_domain"))
        )
        detail = f"status={code}, non_json=true" if (code == 200 and not is_json) else _format_error_detail(code, body)
        if not _record_result("GET /api/curriculum/config", ok, ms, detail):
            failures += 1
    except Exception as exc:
        _record_result("GET /api/curriculum/config", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    # 4. GET /api/auth/nonce
    try:
        code, body, ms, is_json = _http_get_json(f"{base_url}/api/auth/nonce")
        nonce = body.get("nonce") if isinstance(body, dict) else None
        ok = code == 200 and is_json and isinstance(nonce, str) and len(nonce) >= 16
        detail = f"status={code}, non_json=true" if (code == 200 and not is_json) else _format_error_detail(code, body)
        if not _record_result("GET /api/auth/nonce", ok, ms, detail):
            failures += 1
    except Exception as exc:
        _record_result("GET /api/auth/nonce", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    if args.health_only:
        if failures:
            print(f"Pre-activation health smoke finished with {failures} failure(s).", file=sys.stderr)
            return 1
        print("All pre-activation health/readiness checks passed.")
        return 0

    # 5. Authenticated read-only checks (prefer short-lived service JWT via SMOKE_CLIENT_SECRET)
    bearer_token = ""
    try:
        bearer_token, ex_ok, ex_ms, ex_detail = resolve_smoke_bearer_token(
            base_url, smoke_secret, static_bearer_token
        )
        if ex_ok is True:
            _record_result("POST /api/auth/smoke-token", True, ex_ms, ex_detail)
        elif ex_ok is False:
            _record_result("POST /api/auth/smoke-token", False, ex_ms, ex_detail)
            failures += 1
    except Exception as exc:
        _record_result("POST /api/auth/smoke-token", False, 0.0, f"error={type(exc).__name__}")
        failures += 1

    if not bearer_token:
        msg = (
            "Authenticated endpoints (/api/notes, note detail, comments) skipped — "
            "neither valid SMOKE_CLIENT_SECRET nor SMOKE_BEARER_TOKEN provided."
        )
        if require_auth:
            _record_result("Authenticated smoke checks", False, 0.0, msg)
            failures += 1
        else:
            print(f"::warning::{msg}")
            print(f"[SKIP] {msg}")
    else:
        auth_headers = {"Authorization": f"Bearer {bearer_token}"}

        # 5a. GET /api/notes
        try:
            code, body, ms, is_json = _http_get_json(f"{base_url}/api/notes", headers=auth_headers)
            ok = code == 200 and is_json and isinstance(body, list) and len(body) > 0
            if code != 200:
                detail = _format_error_detail(code, body)
            elif not is_json:
                detail = f"status={code}, non_json=true"
            else:
                detail = f"status={code}, count={len(body) if isinstance(body, list) else 'invalid'}"
            if not _record_result("GET /api/notes", ok, ms, detail):
                failures += 1
        except Exception as exc:
            _record_result("GET /api/notes", False, 0.0, f"error={type(exc).__name__}")
            failures += 1

        # 5b. GET /api/notes/{note_id}
        encoded_note_id = urllib.parse.quote(note_id, safe="")
        try:
            code, body, ms, is_json = _http_get_json(
                f"{base_url}/api/notes/{encoded_note_id}", headers=auth_headers
            )
            ok, detail = validate_note_payload(
                code,
                body,
                note_id,
                is_json=is_json,
                expected_version_raw=expected_version_raw,
                expected_checksum=expected_checksum,
            )
            if not _record_result(f"GET /api/notes/{note_id}", ok, ms, detail):
                failures += 1
        except Exception as exc:
            _record_result(
                f"GET /api/notes/{note_id}", False, 0.0, f"error={type(exc).__name__}"
            )
            failures += 1

        # 5c. GET /api/notes/{note_id}/comments?sort=top&limit=5
        try:
            code, body, ms, is_json = _http_get_json(
                f"{base_url}/api/notes/{encoded_note_id}/comments?sort=top&limit=5",
                headers=auth_headers,
            )
            ok, detail = validate_comments_payload(code, body, is_json=is_json)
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

    if failures:
        print(f"Production smoke check finished with {failures} failure(s).", file=sys.stderr)
        return 1

    print("All enabled read-only production smoke checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
