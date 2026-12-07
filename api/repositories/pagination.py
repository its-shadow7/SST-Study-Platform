"""Shared opaque cursor encoding/decoding helpers for comment pagination."""
import base64
import hashlib
import json
from typing import Any, Dict, Optional


def encode_comment_cursor(sort_mode: str, doc: dict) -> str:
    """Encodes the deterministic keyset position of a comment into an opaque URL-safe cursor."""
    payload: Dict[str, Any] = {
        "s": sort_mode,
        "c": str(doc.get("created_at") or ""),
        "id": str(doc.get("id") or doc.get("_id") or ""),
    }
    if sort_mode == "top":
        payload["sc"] = int(doc.get("score", 0))
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_comment_cursor(cursor: str, expected_sort: str) -> Dict[str, Any]:
    """
    Validates and decodes an opaque pagination cursor.
    Raises ValueError if the cursor is malformed or belongs to a different sort mode.
    """
    clean = (cursor or "").strip()
    if not clean or len(clean) > 512:
        raise ValueError("Invalid pagination cursor.")

    padded = clean + ("=" * (-len(clean) % 4))
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError("Invalid pagination cursor.") from exc

    if not isinstance(data, dict) or data.get("s") != expected_sort:
        raise ValueError("Pagination cursor does not match requested sort order.")

    created_at = data.get("c")
    item_id = data.get("id")
    if not isinstance(created_at, str) or not created_at or not isinstance(item_id, str) or not item_id:
        raise ValueError("Invalid pagination cursor payload.")

    if expected_sort == "top":
        score = data.get("sc")
        if isinstance(score, bool) or not isinstance(score, int):
            raise ValueError("Invalid pagination cursor score.")

    return data


def encode_keyset_cursor(scope: str, fields: Dict[str, Any]) -> str:
    """Encodes a deterministic keyset cursor for annotations or moderation lists."""
    payload = {"sc": scope, **fields}
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_keyset_cursor(cursor: str, expected_scope: str) -> Dict[str, Any]:
    """Validates and decodes an opaque keyset cursor for the expected scope."""
    clean = (cursor or "").strip()
    if not clean or len(clean) > 512:
        raise ValueError("Invalid pagination cursor.")
    padded = clean + ("=" * (-len(clean) % 4))
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError("Invalid pagination cursor.") from exc
    if not isinstance(data, dict) or data.get("sc") != expected_scope:
        raise ValueError("Pagination cursor does not match requested query.")
    return data


def annotation_cursor_scope(
    *,
    user_id: str,
    sort: str = "newest",
    lecture_id: Optional[str] = None,
    q: Optional[str] = None,
    color: Optional[str] = None,
    tag: Optional[str] = None,
    collection_id: Optional[str] = None,
    status: Optional[str] = None,
    has_note: Optional[bool] = None,
) -> str:
    """
    Computes a deterministic scope fingerprint binding an annotation cursor
    to the requesting user, sort order, and all active filter parameters.
    """
    canonical = {
        "u": user_id,
        "s": "oldest" if sort == "oldest" else "newest",
        "l": (lecture_id or "").strip().lower(),
        "q": (q or "").strip().lower(),
        "c": (color or "").strip().lower(),
        "t": (tag or "").strip().lower(),
        "col": (collection_id or "").strip(),
        "st": (status or "").strip().lower(),
        "hn": has_note,
    }
    digest = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:24]
    return f"ann:{digest}"
