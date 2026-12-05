"""Short-lived, prefix-scoped HMAC-SHA256 content capability tokens (no cookies/JWT/PII)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timezone
from typing import Optional, Tuple

from api.core.config import settings

_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(32)


def _get_capability_secret() -> bytes:
    configured = (settings.CONTENT_CAPABILITY_SECRET or "").strip()
    if configured:
        return configured.encode("utf-8")
    if settings.ENVIRONMENT == "production":
        raise RuntimeError("CONTENT_CAPABILITY_SECRET is required in production.")
    return _EPHEMERAL_DEV_SECRET.encode("utf-8")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(val: str) -> bytes:
    padding = "=" * (-len(val) % 4)
    return base64.urlsafe_b64decode((val + padding).encode("ascii"))


def mint_content_capability(
    note_id: str,
    version: int,
    ttl_seconds: Optional[int] = None,
) -> Tuple[str, str]:
    """
    Mints a short-lived capability token scoped strictly to (note_id, version).
    Returns `(token, expires_at_iso)`.
    """
    ttl = ttl_seconds if ttl_seconds is not None else settings.CONTENT_CAPABILITY_TTL_SECONDS
    exp = int(time.time()) + max(30, int(ttl))
    payload = {"n": note_id, "v": int(version), "exp": exp}
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(_get_capability_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    token = f"{payload_b64}.{_b64url_encode(sig)}"
    expires_at = datetime.fromtimestamp(exp, tz=timezone.utc).isoformat()
    return token, expires_at


def verify_content_capability(token: str, expected_note_id: str, expected_version: int) -> bool:
    """Verifies HMAC signature, expiry, and exact (note_id, version) binding."""
    if not token or "." not in token:
        return False
    parts = token.split(".")
    if len(parts) != 2:
        return False
    payload_b64, sig_b64 = parts
    try:
        expected_sig = hmac.new(
            _get_capability_secret(), payload_b64.encode("ascii"), hashlib.sha256
        ).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return False

        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if payload.get("n") != expected_note_id:
            return False
        if int(payload.get("v", -1)) != int(expected_version):
            return False
        if int(payload.get("exp", 0)) < int(time.time()):
            return False
        return True
    except Exception:
        return False
