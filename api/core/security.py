import hashlib
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse
import jwt
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from fastapi import HTTPException, Request, Response
from api.core.collections import Collections
from api.core.config import settings
from api.core.upstash import is_upstash_configured, post_upstash_command_sync, upstash_exec

logger = logging.getLogger("api.core.security")


def get_special_emails() -> set:
    raw = getattr(settings, "SPECIAL_EMAILS", "") or ""
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def is_special_email(email: str) -> bool:
    if not email:
        return False
    clean = email.strip().lower()
    return clean in get_special_emails()


def get_allowed_domain() -> str:
    return (settings.GOOGLE_ALLOWED_HD or "sst.scaler.com").strip().lower()


def extract_batch_info(email: str, ref_date: Optional[datetime] = None) -> Optional[Dict]:
    """
    Extracts student batch from institutional email via regex, e.g.:
    student.25bcs00001@sst.scaler.com -> batch '25 (admitted 2025).
    Curriculum bounds are driven by settings (TOTAL_TERMS, TERMS_PER_YEAR, ACADEMIC_START_MONTH).
    Special accounts listed in SPECIAL_EMAILS bypass student regex and receive full access.
    """
    if ref_date is None:
        ref_date = datetime.now(timezone.utc)

    total_terms = settings.TOTAL_TERMS
    terms_per_year = settings.TERMS_PER_YEAR
    max_years = settings.max_academic_years

    if is_special_email(email):
        return {
            "batch_year": None,
            "year_of_study": max_years,
            "max_allowed_term": total_terms,
            "allowed_terms": [f"Term {i}" for i in range(1, total_terms + 1)],
            "is_special": True,
        }

    allowed_domain = re.escape(get_allowed_domain())
    pattern = rf"(?:^|[._])([0-9]{{2}})[a-zA-Z]+[0-9]*@{allowed_domain}$"
    match = re.search(pattern, email, re.IGNORECASE)
    if not match:
        return None

    batch_2digits = int(match.group(1))
    batch_year = 2000 + batch_2digits

    academic_cal_year = ref_date.year if ref_date.month >= settings.ACADEMIC_START_MONTH else (ref_date.year - 1)
    year_of_study = academic_cal_year - batch_year + 1
    year_of_study = max(1, min(year_of_study, max_years))

    max_allowed_term = min(total_terms, year_of_study * terms_per_year)
    allowed_terms = [f"Term {i}" for i in range(1, max_allowed_term + 1)]

    return {
        "batch_year": batch_year,
        "year_of_study": year_of_study,
        "max_allowed_term": max_allowed_term,
        "allowed_terms": allowed_terms,
    }


# ---------------------------------------------------------------------------
# One-time nonce store (single authoritative backend per configuration)
# ---------------------------------------------------------------------------
_nonce_store: Dict[str, float] = {}
_nonce_lock = threading.Lock()
_NONCE_TTL_SECONDS = 300  # 5 minutes


def _purge_expired_nonces() -> None:
    cutoff = time.time() - _NONCE_TTL_SECONDS
    expired = [k for k, v in _nonce_store.items() if v < cutoff]
    for k in expired:
        del _nonce_store[k]


def _get_nonce_mongo_db():
    from api.core.database import get_mongo_db
    return get_mongo_db()


def _resolve_nonce_backend() -> str:
    """
    Selects a single authoritative nonce backend so nonces can never split-brain
    or replay across multiple independent stores: Upstash -> MongoDB -> In-Memory.
    """
    if is_upstash_configured():
        return "upstash"
    has_mongo_uri = bool((settings.MONGODB_URI or "").strip())
    try:
        if _get_nonce_mongo_db() is not None:
            return "mongo"
    except Exception:
        pass
    if settings.is_production:
        raise HTTPException(
            status_code=503,
            detail="Distributed login nonce store is unavailable in production.",
        )
    if has_mongo_uri and not is_dev_mock_login_allowed():
        return "mongo"
    return "memory"


def generate_login_nonce() -> str:
    nonce = secrets.token_hex(24)
    backend = _resolve_nonce_backend()

    if backend == "upstash":
        res = upstash_exec(["SET", f"nonce:{nonce}", "1", "EX", str(_NONCE_TTL_SECONDS)])
        if res is None:
            raise HTTPException(
                status_code=503,
                detail="Distributed login nonce store is temporarily unavailable.",
            )
        return nonce

    if backend == "mongo":
        try:
            db = _get_nonce_mongo_db()
            if db is None:
                raise HTTPException(
                    status_code=503,
                    detail="Database login nonce store is temporarily unavailable.",
                )
            db[Collections.NONCES].update_one(
                {"nonce": nonce},
                {"$set": {"nonce": nonce, "created_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
            return nonce
        except HTTPException:
            raise
        except Exception as e:
            logger.warning("Could not persist nonce to MongoDB: %s", e)
            raise HTTPException(
                status_code=503,
                detail="Database login nonce store is temporarily unavailable.",
            )

    with _nonce_lock:
        _purge_expired_nonces()
        _nonce_store[nonce] = time.time()
    return nonce


def consume_login_nonce(nonce: str) -> bool:
    clean = (nonce or "").strip()
    if not clean:
        return False

    backend = _resolve_nonce_backend()

    if backend == "upstash":
        upstash_res = upstash_exec(["DEL", f"nonce:{clean}"])
        if upstash_res is None:
            raise HTTPException(
                status_code=503,
                detail="Distributed login nonce store is temporarily unavailable.",
            )
        return upstash_res == 1

    if backend == "mongo":
        try:
            db = _get_nonce_mongo_db()
            if db is None:
                raise HTTPException(
                    status_code=503,
                    detail="Database login nonce store is temporarily unavailable.",
                )
            doc = db[Collections.NONCES].find_one_and_delete({"nonce": clean})
            if doc is None:
                return False
            created_at = doc.get("created_at")
            if created_at:
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
                return (datetime.now(timezone.utc) - created_at).total_seconds() <= _NONCE_TTL_SECONDS
            return True
        except HTTPException:
            raise
        except Exception as e:
            logger.warning("Could not consume nonce from MongoDB: %s", e)
            raise HTTPException(
                status_code=503,
                detail="Database login nonce store is temporarily unavailable.",
            )

    with _nonce_lock:
        _purge_expired_nonces()
        ts = _nonce_store.pop(clean, None)
    if ts is None:
        return False
    return (time.time() - ts) <= _NONCE_TTL_SECONDS


# ---------------------------------------------------------------------------
# Cached RSA key objects & key identifier (single-keypair fingerprint)
# ---------------------------------------------------------------------------
_rsa_key_cache_lock = threading.Lock()
_cached_priv_b64: Optional[str] = None
_cached_priv_key: Any = None
_cached_pub_b64: Optional[str] = None
_cached_pub_key: Any = None
_cached_kid: Optional[str] = None


def _get_cached_private_key() -> Any:
    global _cached_priv_b64, _cached_priv_key
    raw_b64 = (settings.JWT_PRIVATE_KEY_B64 or "").strip()
    if not raw_b64:
        return None
    if raw_b64 == _cached_priv_b64 and _cached_priv_key is not None:
        return _cached_priv_key
    with _rsa_key_cache_lock:
        if raw_b64 == _cached_priv_b64 and _cached_priv_key is not None:
            return _cached_priv_key
        from cryptography.hazmat.primitives import serialization

        pem_bytes = settings.get_private_key_pem()
        if not pem_bytes:
            return None
        key_obj = serialization.load_pem_private_key(pem_bytes, password=None)
        _cached_priv_b64 = raw_b64
        _cached_priv_key = key_obj
        return key_obj


def _get_cached_public_key() -> Any:
    global _cached_pub_b64, _cached_pub_key, _cached_kid
    raw_b64 = (settings.JWT_PUBLIC_KEY_B64 or "").strip()
    if not raw_b64:
        return None
    if raw_b64 == _cached_pub_b64 and _cached_pub_key is not None:
        return _cached_pub_key
    with _rsa_key_cache_lock:
        if raw_b64 == _cached_pub_b64 and _cached_pub_key is not None:
            return _cached_pub_key
        from cryptography.hazmat.primitives import serialization

        pem_bytes = settings.get_public_key_pem()
        if not pem_bytes:
            return None
        key_obj = serialization.load_pem_public_key(pem_bytes)
        _cached_pub_b64 = raw_b64
        _cached_pub_key = key_obj
        _cached_kid = hashlib.sha256(pem_bytes).hexdigest()[:16]
        return key_obj


def _derive_kid() -> str:
    """
    Returns a deterministic 16-hex SHA-256 fingerprint of the active RS256 public key
    for the JWT `kid` header. Verifiers validate against the single active
    JWT_PUBLIC_KEY_B64 (no multi-key JWKS registry); rotating keys invalidates active
    15-minute access tokens so clients re-mint tokens via /api/auth/refresh, while
    MongoDB `users` remains authoritative for roles and account status.
    """
    raw_b64 = (settings.JWT_PUBLIC_KEY_B64 or "").strip()
    if not raw_b64:
        return "default"
    if raw_b64 == _cached_pub_b64 and _cached_kid is not None:
        return _cached_kid
    pem = settings.get_public_key_pem()
    if not pem:
        return "default"
    return hashlib.sha256(pem).hexdigest()[:16]


def is_dev_mock_login_allowed() -> bool:
    vercel_env = os.getenv("VERCEL_ENV", "").lower()
    is_vercel = bool(os.getenv("VERCEL")) or bool(vercel_env)
    env = getattr(settings, "ENVIRONMENT", "").lower()

    if is_vercel or env != "development":
        return False
    return bool(settings.ALLOW_DEV_MOCK_LOGIN)


_google_auth_local = threading.local()


def _get_google_auth_request() -> google_requests.Request:
    """Return a thread-local Google auth Request (requests.Session is not thread-safe)."""
    req = getattr(_google_auth_local, "request", None)
    if req is None:
        req = google_requests.Request()
        _google_auth_local.request = req
    return req


def verify_google_id_token(token_str: str, expected_nonce: Optional[str] = None) -> Dict:
    in_dev_mode = is_dev_mock_login_allowed()
    if token_str.startswith("mock:"):
        if not in_dev_mode:
            raise HTTPException(
                status_code=401,
                detail="Mock login is disabled in production environments."
            )
        if "@" not in token_str:
            raise HTTPException(status_code=401, detail="Invalid mock token format.")
        email = token_str.split(":", 1)[1].lower().strip()
        email_parts = email.split("@")
        allowed_domain = get_allowed_domain()
        if not is_special_email(email):
            if len(email_parts) != 2 or email_parts[1] != allowed_domain:
                raise HTTPException(
                    status_code=403,
                    detail=f"Access restricted: You must sign in with your @{allowed_domain} Google Workspace account."
                )
        if expected_nonce:
            clean_mock_nonce = expected_nonce.strip()
            if not consume_login_nonce(clean_mock_nonce):
                raise HTTPException(status_code=401, detail="Nonce has already been used or has expired.")
        return {
            "sub": f"mock_sub_{hashlib.sha256(email.encode()).hexdigest()[:12]}",
            "email": email,
            "name": email.split("@")[0].replace(".", " ").title(),
            "hd": email_parts[1] if len(email_parts) == 2 else allowed_domain,
            "email_verified": True
        }

    if not settings.GOOGLE_CLIENT_ID:
        raise HTTPException(
            status_code=503,
            detail="Google login is not configured on this server."
        )

    clean_nonce = (expected_nonce or "").strip()
    if not clean_nonce:
        raise HTTPException(
            status_code=401,
            detail="Missing login nonce: possible replay attack."
        )

    try:
        id_info = google_id_token.verify_oauth2_token(
            token_str,
            _get_google_auth_request(),
            settings.GOOGLE_CLIENT_ID
        )
    except Exception as e:
        if settings.is_production:
            logger.warning("Google ID token verification failed: %s", e)
            raise HTTPException(
                status_code=401,
                detail="Invalid Google ID token.",
            )
        raise HTTPException(
            status_code=401,
            detail=f"Invalid Google ID token: {str(e)}"
        )

    if id_info.get("iss") not in ["accounts.google.com", "https://accounts.google.com"]:
        raise HTTPException(status_code=401, detail="Invalid token issuer.")

    if id_info.get("email_verified") is not True:
        raise HTTPException(
            status_code=403,
            detail="Google account email address has not been verified."
        )

    email = id_info.get("email", "").lower().strip()
    email_parts = email.split("@")
    allowed_domain = get_allowed_domain()
    if not is_special_email(email):
        if len(email_parts) != 2 or email_parts[1] != allowed_domain:
            raise HTTPException(
                status_code=403,
                detail=f"Access restricted: You must sign in with your @{allowed_domain} Google Workspace account."
            )

        if settings.GOOGLE_ALLOWED_HD:
            hd = (id_info.get("hd") or "").strip().lower()
            if hd != allowed_domain:
                raise HTTPException(
                    status_code=403,
                    detail=f"Google account hosted domain '{hd}' does not match allowed domain '{allowed_domain}'."
                )

    token_nonce = id_info.get("nonce")
    if not token_nonce or token_nonce != clean_nonce:
        raise HTTPException(status_code=401, detail="Nonce mismatch: possible replay attack.")
    if not consume_login_nonce(clean_nonce):
        raise HTTPException(status_code=401, detail="Nonce has already been used or has expired.")

    return id_info


def create_access_jwt(
    sub: str,
    email: str,
    role: Optional[str] = None,
    token_version: int = 0,
) -> str:
    """
    Creates a 15-minute RS256 signed access JWT.
    Claims: sub, email, role, tv (monotonic revocation version), iss, aud, iat, exp, jti,
    plus informational `kid` header (SHA-256 fingerprint of the active public key).
    MongoDB `users.role` and `users.token_version` remain authoritative on every request.
    """
    priv_key = _get_cached_private_key()
    if priv_key is None:
        raise RuntimeError("JWT_PRIVATE_KEY_B64 is not configured.")

    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    kid = _derive_kid()

    batch_info = extract_batch_info(email) or {
        "batch_year": None,
        "year_of_study": 1,
        "max_allowed_term": settings.TERMS_PER_YEAR,
    }

    is_admin = role == "admin" or is_special_email(email)
    jwt_role = "admin" if is_admin else ("moderator" if role == "moderator" else "sst_student")

    payload = {
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "sub": sub,
        "email": email,
        "role": jwt_role,
        "tv": max(0, int(token_version)),
        "batch_year": batch_info["batch_year"],
        "year_of_study": batch_info["year_of_study"],
        "max_allowed_term": batch_info["max_allowed_term"],
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": secrets.token_hex(16),
    }

    return jwt.encode(
        payload,
        priv_key,
        algorithm="RS256",
        headers={"kid": kid}
    )


def create_smoke_readonly_jwt(ttl_seconds: int = 120) -> str:
    """
    Creates a short-lived RS256 access JWT scoped strictly to read-only smoke checks.
    Cannot be used for mutations (POST/PATCH/DELETE) or moderator/admin routes.
    """
    priv_key = _get_cached_private_key()
    if priv_key is None:
        raise RuntimeError("JWT_PRIVATE_KEY_B64 is not configured.")

    now = datetime.now(timezone.utc)
    safe_ttl = max(30, min(int(ttl_seconds), 300))
    exp = now + timedelta(seconds=safe_ttl)
    kid = _derive_kid()
    payload = {
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "sub": "service:smoke-readonly",
        "email": "smoke-readonly@internal.local",
        "role": "smoke_readonly",
        "scope": "read_only_smoke",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": secrets.token_hex(16),
    }
    return jwt.encode(payload, priv_key, algorithm="RS256", headers={"kid": kid})


def decode_access_jwt(token_str: str) -> Dict:
    pub_key = _get_cached_public_key()
    if pub_key is None:
        raise RuntimeError("JWT_PUBLIC_KEY_B64 is not configured.")

    try:
        claims = jwt.decode(
            token_str,
            pub_key,
            algorithms=["RS256"],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={"require": ["sub", "iss", "aud", "exp", "iat", "jti"]}
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Access token has expired.")
    except jwt.MissingRequiredClaimError as e:
        if settings.is_production:
            logger.warning("Access token missing required claim: %s", e)
            raise HTTPException(status_code=401, detail="Invalid access token.")
        raise HTTPException(status_code=401, detail=f"Access token is missing required claim: {e}.")
    except jwt.InvalidTokenError as e:
        if settings.is_production:
            logger.warning("Invalid access token: %s", e)
            raise HTTPException(status_code=401, detail="Invalid access token.")
        raise HTTPException(status_code=401, detail=f"Invalid access token: {str(e)}.")

    sub = claims.get("sub", "")
    if not sub:
        raise HTTPException(status_code=401, detail="Access token subject (sub) is empty.")

    return claims


def extract_sub_from_expired_or_valid_jwt(token_str: str) -> Optional[str]:
    """Verifies RS256 signature, issuer, and audience (ignoring exp) to identify logout callers."""
    pub_key = _get_cached_public_key()
    if pub_key is None or not token_str:
        return None
    try:
        claims = jwt.decode(
            token_str,
            pub_key,
            algorithms=["RS256"],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={"verify_exp": False, "require": ["sub", "iss", "aud"]},
        )
        sub = (claims.get("sub") or "").strip()
        return sub or None
    except Exception:
        return None


def generate_refresh_token() -> Tuple[str, str]:
    raw_token = secrets.token_hex(32)
    token_hash = hash_token(raw_token)
    return raw_token, token_hash


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Session-bound synchronizer CSRF store (single authoritative backend)
# ---------------------------------------------------------------------------
_csrf_store: Dict[str, Tuple[str, float]] = {}
_csrf_lock = threading.Lock()
_SUB_UNSET: Any = object()


def _get_csrf_ttl_seconds() -> int:
    return max(60, int(settings.REFRESH_TOKEN_EXPIRE_DAYS) * 86400)


def _purge_expired_csrf() -> None:
    now = time.time()
    expired = [k for k, (_, exp) in _csrf_store.items() if exp < now]
    for k in expired:
        del _csrf_store[k]


def _get_csrf_mongo_db():
    from api.core.database import get_mongo_db
    return get_mongo_db()


def _resolve_csrf_backend() -> str:
    """
    Selects a single authoritative backend for session-bound synchronizer CSRF tokens:
    Upstash -> MongoDB -> In-Memory (local development only; production fails closed).
    """
    if is_upstash_configured():
        return "upstash"
    has_mongo_uri = bool((settings.MONGODB_URI or "").strip())
    try:
        if _get_csrf_mongo_db() is not None:
            return "mongo"
    except Exception:
        pass
    if settings.is_production:
        raise HTTPException(
            status_code=503,
            detail="CSRF token store is unavailable in production.",
        )
    if has_mongo_uri and not is_dev_mock_login_allowed():
        return "mongo"
    return "memory"


def _csrf_upstash_cmd(cmd: list) -> Any:
    try:
        return post_upstash_command_sync(cmd, timeout=3.0)
    except HTTPException:
        raise HTTPException(
            status_code=503,
            detail="Distributed CSRF token store is temporarily unavailable.",
        )
    except Exception as exc:
        logger.warning("Upstash CSRF command error: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Distributed CSRF token store is temporarily unavailable.",
        )


def _parse_csrf_value(raw_val: str) -> Tuple[str, str]:
    """Parses `<sub_id>` (legacy/epoch 0) or `e<epoch>|<sub_id>` stored in Redis."""
    clean = str(raw_val).strip()
    if clean.startswith("e") and "|" in clean:
        epoch_part, sub_part = clean[1:].split("|", 1)
        if epoch_part.isdigit():
            return sub_part.strip(), epoch_part
    return clean, "0"


def generate_csrf_token(sub: str) -> str:
    """Issues a session-bound synchronizer CSRF token persisted in a single backend."""
    clean_sub = (sub or "").strip()
    if not clean_sub:
        raise ValueError("Authenticated subject (sub) is required to issue a CSRF token.")

    token = secrets.token_hex(24)
    ttl = _get_csrf_ttl_seconds()
    backend = _resolve_csrf_backend()

    if backend == "upstash":
        epoch_raw = _csrf_upstash_cmd(["GET", f"csrf_epoch:{clean_sub}"])
        epoch = str(epoch_raw).strip() if epoch_raw is not None else "0"
        stored_val = clean_sub if epoch == "0" else f"e{epoch}|{clean_sub}"
        res = _csrf_upstash_cmd(["SET", f"csrf:{token}", stored_val, "EX", str(ttl)])
        if res is None:
            raise HTTPException(
                status_code=503,
                detail="Distributed CSRF token store is temporarily unavailable.",
            )
        return token

    if backend == "mongo":
        try:
            db = _get_csrf_mongo_db()
            if db is None:
                raise HTTPException(
                    status_code=503,
                    detail="Database CSRF token store is temporarily unavailable.",
                )
            exp_dt = datetime.now(timezone.utc) + timedelta(seconds=ttl)
            db[Collections.CSRF_TOKENS].update_one(
                {"token": token},
                {"$set": {"token": token, "sub": clean_sub, "expires_at": exp_dt}},
                upsert=True,
            )
            return token
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Could not persist CSRF token to MongoDB: %s", exc)
            raise HTTPException(
                status_code=503,
                detail="Database CSRF token store is temporarily unavailable.",
            )

    with _csrf_lock:
        _purge_expired_csrf()
        _csrf_store[token] = (clean_sub, time.time() + ttl)
    return token


def _extract_caller_sub_from_request(request: Request) -> str:
    raw_jwt = request.cookies.get("access_token")
    if not raw_jwt:
        auth_hdr = request.headers.get("authorization", "")
        if auth_hdr.startswith("Bearer "):
            raw_jwt = auth_hdr.split(" ", 1)[1]
    if not raw_jwt:
        return ""
    try:
        claims = decode_access_jwt(raw_jwt)
        return (claims.get("sub") or "").strip()
    except Exception:
        return ""


def validate_csrf(
    request: Request,
    require_token: bool = True,
    expected_sub: Any = _SUB_UNSET,
) -> None:
    """
    Validates Sec-Fetch-Site, Origin/Referer, and the session-bound synchronizer CSRF token
    against the single authoritative backend, enforcing mandatory subject binding.
    """
    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise HTTPException(status_code=403, detail="Forbidden: Cross-site request blocked.")

    allowed: set[str] = set()
    if settings.APP_ORIGIN:
        allowed.add(settings.APP_ORIGIN.rstrip("/"))
    if not settings.is_production:
        allowed |= {
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "http://localhost:3000",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        }

    origin = (request.headers.get("origin") or "").strip()
    referer = (request.headers.get("referer") or "").strip()

    if origin:
        clean_origin = origin.rstrip("/")
        if allowed and clean_origin not in allowed:
            raise HTTPException(status_code=403, detail="Forbidden: Origin mismatch.")
    elif referer:
        parsed_ref = urlparse(referer)
        if parsed_ref.scheme not in ("http", "https") or not parsed_ref.netloc:
            raise HTTPException(status_code=403, detail="Forbidden: Invalid Referer header.")
        ref_origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}".rstrip("/")
        if allowed and ref_origin not in allowed:
            raise HTTPException(status_code=403, detail="Forbidden: Referer origin mismatch.")
    elif not require_token and settings.is_production:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Origin or Referer header required.",
        )

    if not require_token:
        return

    csrf_header = request.headers.get("x-csrf-token", "").strip()
    if not csrf_header:
        raise HTTPException(status_code=403, detail="Forbidden: Missing CSRF token.")

    if is_dev_mock_login_allowed() and csrf_header == "mock_csrf_dev":
        return

    if expected_sub is _SUB_UNSET:
        caller_sub = _extract_caller_sub_from_request(request)
    else:
        caller_sub = expected_sub.strip() if isinstance(expected_sub, str) else ""

    if not caller_sub:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Authenticated subject required for CSRF validation.",
        )

    backend = _resolve_csrf_backend()
    token_sub = ""

    if backend == "upstash":
        upstash_val = _csrf_upstash_cmd(["GET", f"csrf:{csrf_header}"])
        if upstash_val is None:
            raise HTTPException(status_code=403, detail="Forbidden: Unrecognised CSRF token.")
        token_sub, token_epoch = _parse_csrf_value(str(upstash_val))
        current_epoch_raw = _csrf_upstash_cmd(["GET", f"csrf_epoch:{caller_sub}"])
        current_epoch = str(current_epoch_raw).strip() if current_epoch_raw is not None else "0"
        if token_sub == caller_sub and token_epoch != current_epoch:
            raise HTTPException(status_code=403, detail="Forbidden: CSRF token has been revoked.")
    elif backend == "mongo":
        try:
            db = _get_csrf_mongo_db()
            if db is None:
                raise HTTPException(
                    status_code=503,
                    detail="Database CSRF token store is temporarily unavailable.",
                )
            doc = db[Collections.CSRF_TOKENS].find_one({"token": csrf_header})
            if not doc:
                raise HTTPException(status_code=403, detail="Forbidden: Unrecognised CSRF token.")
            exp_dt = doc.get("expires_at")
            if exp_dt:
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt < datetime.now(timezone.utc):
                    db[Collections.CSRF_TOKENS].delete_one({"token": csrf_header})
                    raise HTTPException(status_code=403, detail="Forbidden: CSRF token has expired.")
            token_sub = (doc.get("sub") or "").strip()
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Could not lookup CSRF token in MongoDB: %s", exc)
            raise HTTPException(
                status_code=503,
                detail="Database CSRF token store is temporarily unavailable.",
            )
    else:
        with _csrf_lock:
            _purge_expired_csrf()
            entry = _csrf_store.get(csrf_header)
            if entry is None:
                raise HTTPException(status_code=403, detail="Forbidden: Unrecognised CSRF token.")
            t_sub, exp_ts = entry
            if time.time() > exp_ts:
                del _csrf_store[csrf_header]
                raise HTTPException(status_code=403, detail="Forbidden: CSRF token has expired.")
            token_sub = (t_sub or "").strip()

    if not token_sub or token_sub != caller_sub:
        logger.warning(
            "CSRF subject mismatch: token bound to '%s', request made by '%s'",
            token_sub,
            caller_sub,
        )
        raise HTTPException(
            status_code=403,
            detail="Forbidden: CSRF token does not match authenticated user.",
        )


def invalidate_csrf_token(token: str) -> None:
    """Revokes a synchronizer CSRF token from the single authoritative backend."""
    clean = (token or "").strip()
    if not clean:
        return

    backend = _resolve_csrf_backend()
    if backend == "upstash":
        _csrf_upstash_cmd(["DEL", f"csrf:{clean}"])
        return

    if backend == "mongo":
        try:
            db = _get_csrf_mongo_db()
            if db is None:
                raise HTTPException(
                    status_code=503,
                    detail="Database CSRF token store is temporarily unavailable.",
                )
            db[Collections.CSRF_TOKENS].delete_one({"token": clean})
            return
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Could not delete CSRF token from MongoDB: %s", exc)
            raise HTTPException(
                status_code=503,
                detail="Database CSRF token store is temporarily unavailable.",
            )

    with _csrf_lock:
        _csrf_store.pop(clean, None)


def revoke_all_csrf_tokens_for_sub(sub: str, *, best_effort: bool = False) -> None:
    """
    Revokes all active synchronizer CSRF tokens bound to `sub` across the active backend.
    Uses an O(1) monotonic `csrf_epoch:{sub}` counter on Upstash Redis so tokens minted
    before account deletion cannot be replayed after re-registration.
    """
    clean_sub = (sub or "").strip()
    if not clean_sub:
        return

    with _csrf_lock:
        stale_keys = [tok for tok, (t_sub, _) in _csrf_store.items() if t_sub == clean_sub]
        for tok in stale_keys:
            _csrf_store.pop(tok, None)

    try:
        db = _get_csrf_mongo_db()
        if db is not None:
            db[Collections.CSRF_TOKENS].delete_many({"sub": clean_sub})
    except Exception as exc:
        if best_effort:
            logger.warning("Best-effort MongoDB CSRF bulk revocation failed: %s", exc)
        else:
            raise

    if is_upstash_configured():
        try:
            epoch_key = f"csrf_epoch:{clean_sub}"
            _csrf_upstash_cmd(["INCR", epoch_key])
            epoch_ttl = max(_get_csrf_ttl_seconds() + 86400, 8 * 86400)
            _csrf_upstash_cmd(["EXPIRE", epoch_key, str(epoch_ttl)])
        except Exception as exc:
            if best_effort:
                logger.warning("Best-effort Upstash CSRF epoch revocation failed: %s", exc)
            else:
                raise


def set_access_cookie(response: Response, access_token: str) -> None:
    response.set_cookie(
        key="access_token",
        value=access_token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/"
    )


def set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    set_access_cookie(response, access_token)
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/"
    )


def clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(
        key="access_token",
        path="/",
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE
    )
    response.delete_cookie(
        key="refresh_token",
        path="/",
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE
    )
    response.set_cookie(
        key="access_token",
        value="",
        max_age=0,
        expires=0,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/"
    )
    response.set_cookie(
        key="refresh_token",
        value="",
        max_age=0,
        expires=0,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/"
    )
