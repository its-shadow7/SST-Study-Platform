"""
FastAPI authentication, RBAC, and note-access dependencies.

Concurrency model:
- `get_current_student`, `require_roles`'s `role_checker`, and `require_moderator`
  are synchronous (`def`) because they perform synchronous PyMongo lookups via
  `get_repositories()`. FastAPI automatically executes synchronous dependencies
  in its AnyIO worker threadpool rather than blocking the asyncio event loop.
- `require_note_access` and `authenticate_and_require_note_access` are synchronous
  (`def`) and execute directly inside `def` route handlers (threadpool) or via
  `run_in_threadpool` from `async def` handlers.
"""
from concurrent.futures import ThreadPoolExecutor, wait
import inspect
import logging
import re
import threading
import time
from typing import Optional, Tuple
from fastapi import HTTPException, Request, status

from api.core.config import settings
from api.core.database import get_db_or_fail
from api.core.security import decode_access_jwt, extract_batch_info, is_special_email
from api.core.timing import (
    RequestTimer,
    get_request_timer,
    measure_sequential_db,
    measure_stage,
)
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.note import extract_term_number

logger = logging.getLogger("api.core.dependencies")

_DB_READ_EXECUTOR: Optional[ThreadPoolExecutor] = None
_DB_READ_EXECUTOR_LOCK = threading.Lock()


def _get_db_read_executor() -> ThreadPoolExecutor:
    """Lazily initializes the shared DB read executor (recreated cleanly after shutdown)."""
    global _DB_READ_EXECUTOR
    if _DB_READ_EXECUTOR is not None:
        return _DB_READ_EXECUTOR
    with _DB_READ_EXECUTOR_LOCK:
        if _DB_READ_EXECUTOR is None:
            _DB_READ_EXECUTOR = ThreadPoolExecutor(max_workers=16, thread_name_prefix="db-read")
        return _DB_READ_EXECUTOR


def shutdown_db_read_executor() -> None:
    """Shuts down the shared DB read executor cleanly during application shutdown."""
    global _DB_READ_EXECUTOR
    with _DB_READ_EXECUTOR_LOCK:
        if _DB_READ_EXECUTOR is not None:
            _DB_READ_EXECUTOR.shutdown(wait=True, cancel_futures=False)
            _DB_READ_EXECUTOR = None


def _timed_call(timer: Optional[RequestTimer], metric: str, fn, *args):
    """Runs a blocking call in a worker thread while recording elapsed ms into an explicit RequestTimer."""
    start = time.perf_counter()
    try:
        return fn(*args)
    finally:
        if timer is not None:
            timer.add(metric, (time.perf_counter() - start) * 1000.0)


def _extract_and_verify_jwt_claims(request: Request) -> dict:
    """Extracts cookie/Bearer JWT and validates signature/claims before any DB query."""
    access_token = request.cookies.get("access_token")
    if not access_token:
        auth_hdr = request.headers.get("authorization")
        if auth_hdr and auth_hdr.startswith("Bearer "):
            access_token = auth_hdr.split(" ")[1]

    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required: No access token provided.",
        )

    return decode_access_jwt(access_token)


def _extract_and_verify_jwt_sub(request: Request) -> str:
    """Extracts cookie/Bearer JWT and returns verified subject claim."""
    return _extract_and_verify_jwt_claims(request).get("sub")


def _authorize_user_doc(user: Optional[dict], claims: Optional[dict] = None) -> dict:
    """Validates active user record, token_version claim, and live role (special emails -> admin)."""
    if not user or user.get("status") != "active":
        raise HTTPException(status_code=401, detail="User account is inactive or not found.")

    if claims is not None:
        expected_tv = int(user.get("token_version") or 0)
        if expected_tv > 0:
            raw_tv = claims.get("tv", 0)
            if isinstance(raw_tv, bool) or not isinstance(raw_tv, int) or raw_tv != expected_tv:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Access token has been revoked. Please sign in again.",
                )

    if is_special_email(user.get("email")):
        user["role"] = "admin"
    else:
        user["role"] = user.get("role") or "student"
    return user


def _authorize_note_doc(doc: Optional[dict], clean_id: str, user: dict) -> dict:
    """Enforces existence (404), term progression (403), and publication (403) rules."""
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Lecture note '{clean_id}' not found.",
        )

    is_elevated = user.get("role") in ("moderator", "admin")
    max_term = get_user_max_allowed_term(user)
    term_num = doc.get("term_number") or extract_term_number(doc.get("term", ""))
    approval_status = doc.get("approval_status", "approved")

    if not is_elevated and term_num > max_term:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: Term {term_num} notes are beyond your current academic year (up to Term {max_term}).",
        )

    if not is_elevated and approval_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: Lecture note '{doc.get('note_id', clean_id)}' is currently unpublished.",
        )

    doc["term_number"] = term_num
    return doc


_SMOKE_ALLOWED_PATH_RE = re.compile(
    r"^/api/notes(?:/[^/]+(?:/comments(?:/[^/]+/replies)?)?)?$"
)


def _smoke_principal_from_claims(claims: dict, request: Request) -> Optional[dict]:
    if claims.get("scope") == "read_only_smoke" and claims.get("sub") == "service:smoke-readonly":
        if request.method not in ("GET", "HEAD"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Read-only smoke principal cannot perform mutations.",
            )
        req_path = (request.url.path or "").rstrip("/")
        if not _SMOKE_ALLOWED_PATH_RE.match(req_path):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Read-only smoke principal is restricted to notes and comments read endpoints.",
            )
        return {
            "_id": "service:smoke-readonly",
            "user_id": "service:smoke-readonly",
            "google_sub_id": "service:smoke-readonly",
            "email": "smoke-readonly@internal.local",
            "display_name": "Read-Only Smoke Monitor",
            "role": "smoke_readonly",
            "status": "active",
            "is_smoke_readonly": True,
            "max_allowed_term": settings.TOTAL_TERMS,
        }
    return None


def get_current_student(request: Request) -> dict:
    """
    Synchronous dependency (executed by FastAPI in the worker threadpool).
    Authenticates student from access_token cookie or Bearer authorization header
    and looks up the live user record via synchronous repository I/O.
    Returns active user document with user_id mapped to stringified _id.
    """
    with measure_stage("auth_work"):
        claims = _extract_and_verify_jwt_claims(request)
        smoke_user = _smoke_principal_from_claims(claims, request)
        if smoke_user is not None:
            return smoke_user
        sub = claims.get("sub")
        repos = get_repositories()
    with measure_sequential_db("db_user"):
        user = repos.users.get_by_sub(sub)
    with measure_stage("auth_work"):
        return _authorize_user_doc(user, claims=claims)


def require_roles(allowed_roles: list[str]):
    """
    RBAC dependency factory returning a synchronous (`def`) dependency executed
    in FastAPI's threadpool. Validates that the authenticated user possesses one
    of the allowed roles; 'admin' always bypasses role restrictions.
    Raises 403 Forbidden if unauthorized.
    """
    def role_checker(request: Request) -> dict:
        user = get_current_student(request)
        user_role = user.get("role", "student")
        if user_role == "admin" or user_role in allowed_roles:
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Insufficient permissions.",
        )
    return role_checker


def require_moderator(request: Request) -> dict:
    """Synchronous dependency (threadpool) requiring moderator or admin privileges."""
    checker = require_roles(["moderator", "admin"])
    return checker(request)


def get_user_max_allowed_term(user: dict) -> int:
    """Calculates max allowed curriculum term for user, with moderator/admin full bypass."""
    if user.get("is_smoke_readonly"):
        return settings.TOTAL_TERMS
    role = user.get("role", "student")
    if role in ("moderator", "admin"):
        return settings.TOTAL_TERMS

    email = user.get("email", "")
    if is_special_email(email):
        return settings.TOTAL_TERMS

    batch_info = extract_batch_info(email)
    if batch_info and "max_allowed_term" in batch_info:
        return batch_info["max_allowed_term"]
    return settings.TERMS_PER_YEAR


def require_note_access(
    note_id: str,
    user: dict,
    repos: RepositoryBundle,
    *,
    metadata_only: bool = False,
    quiz_only: bool = False,
    content_session_only: bool = False,
) -> dict:
    """
    Verifies that a note exists and that the authenticated user is allowed to access it
    based on academic term progression and publication approval status.
    - `metadata_only=True`: fetches only authorization metadata fields.
    - `quiz_only=True`: fetches authorization metadata plus quiz definition (omits note sections).
    - `content_session_only=True`: fetches authorization metadata plus content_format/html_package.
    """
    clean_id = (note_id or "").strip()
    if metadata_only:
        loader = repos.notes.get_access_meta
    elif quiz_only:
        loader = repos.notes.get_quiz_doc
    elif content_session_only:
        loader = repos.notes.get_content_session_meta
    else:
        loader = repos.notes.get_by_id

    with measure_sequential_db("db_note"):
        doc = loader(clean_id)
        if not doc and clean_id.lower() != clean_id:
            doc = loader(clean_id.lower())
    with measure_stage("auth_work"):
        return _authorize_note_doc(doc, clean_id, user)


def authenticate_and_require_note_access(
    request: Request,
    note_id: str,
    repos: RepositoryBundle,
    *,
    metadata_only: bool = False,
    quiz_only: bool = False,
    content_session_only: bool = False,
) -> Tuple[dict, dict]:
    """
    Verifies the RS256 JWT synchronously, then executes independent `users.get_by_sub`
    and `notes.get_*` lookups concurrently before enforcing 401 -> 404 -> 403 checks.
    Honors FastAPI `get_current_student` dependency overrides when set in tests.
    """
    app_obj = getattr(request, "app", None)
    overrides = getattr(app_obj, "dependency_overrides", {}) or {}
    override = overrides.get(get_current_student)
    if override is not None:
        with measure_stage("auth_work"):
            sig = inspect.signature(override)
            user = override(request) if len(sig.parameters) > 0 else override()
        doc = require_note_access(
            note_id,
            user,
            repos,
            metadata_only=metadata_only,
            quiz_only=quiz_only,
            content_session_only=content_session_only,
        )
        return user, doc

    timer = get_request_timer()
    clean_id = (note_id or "").strip()
    if metadata_only:
        loader = repos.notes.get_access_meta
    elif quiz_only:
        loader = repos.notes.get_quiz_doc
    elif content_session_only:
        loader = repos.notes.get_content_session_meta
    else:
        loader = repos.notes.get_by_id

    with measure_stage("auth_work"):
        claims = _extract_and_verify_jwt_claims(request)
        smoke_user = _smoke_principal_from_claims(claims, request)
        if smoke_user is not None:
            doc = require_note_access(
                clean_id,
                smoke_user,
                repos,
                metadata_only=metadata_only,
                quiz_only=quiz_only,
                content_session_only=content_session_only,
            )
            return smoke_user, doc
        sub = claims.get("sub")

    db_start = time.perf_counter()
    executor = _get_db_read_executor()
    user_fut = executor.submit(
        _timed_call, timer, "db_user", repos.users.get_by_sub, sub
    )
    note_fut = executor.submit(
        _timed_call, timer, "db_note", loader, clean_id
    )
    try:
        wait((user_fut, note_fut))
        user_raw = user_fut.result()
        doc = note_fut.result()
    finally:
        if timer is not None:
            timer.add("db_wait", (time.perf_counter() - db_start) * 1000.0)

    with measure_stage("auth_work"):
        user = _authorize_user_doc(user_raw, claims=claims)

    if not doc and clean_id.lower() != clean_id:
        with measure_sequential_db("db_note"):
            doc = loader(clean_id.lower())

    with measure_stage("auth_work"):
        doc = _authorize_note_doc(doc, clean_id, user)
    return user, doc


__all__ = [
    "get_db_or_fail",
    "get_current_student",
    "require_roles",
    "require_moderator",
    "get_user_max_allowed_term",
    "require_note_access",
    "authenticate_and_require_note_access",
    "shutdown_db_read_executor",
]
