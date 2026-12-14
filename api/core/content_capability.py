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
    if settings.is_production:
        if len(configured) < 32:
            raise RuntimeError("CONTENT_CAPABILITY_SECRET must be at least 32 characters in production.")
        return configured.encode("utf-8")
    if configured:
        return configured.encode("utf-8")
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


def verify_content_capability_with_details(
    token: str,
    expected_note_id: str,
    expected_version: int,
) -> Tuple[bool, Optional[int]]:
    """Verifies HMAC signature, expiry, and exact (note_id, version) binding, returning `(valid, exp)`."""
    if not token or "." not in token:
        return False, None
    parts = token.split(".")
    if len(parts) != 2:
        return False, None
    payload_b64, sig_b64 = parts
    try:
        expected_sig = hmac.new(
            _get_capability_secret(), payload_b64.encode("ascii"), hashlib.sha256
        ).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return False, None

        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if not isinstance(payload, dict):
            return False, None
        note_claim = payload.get("n")
        ver_claim = payload.get("v")
        exp_claim = payload.get("exp")
        if not isinstance(note_claim, str) or note_claim != expected_note_id:
            return False, None
        if type(ver_claim) is not int or ver_claim != int(expected_version):
            return False, None
        if type(exp_claim) is not int or exp_claim < int(time.time()):
            return False, None
        return True, exp_claim
    except Exception:
        return False, None


def verify_content_capability(token: str, expected_note_id: str, expected_version: int) -> bool:
    """Verifies HMAC signature, expiry, and exact (note_id, version) binding."""
    valid, _ = verify_content_capability_with_details(token, expected_note_id, expected_version)
    return valid
