import hmac
import logging
import re
from concurrent.futures import wait
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from api.core.config import settings
from api.core.dependencies import (
    _get_db_read_executor,
    _timed_call,
    get_current_student,
    get_user_max_allowed_term,
    require_note_access,
)
from api.core.rate_limiter import check_rate_limit_async, enforce_rate_limit
from api.core.timing import get_request_timer, measure_sequential_db
from api.core.security import (
    clear_auth_cookies,
    create_access_jwt,
    create_smoke_readonly_jwt,
    decode_access_jwt,
    extract_batch_info,
    extract_sub_from_expired_or_valid_jwt,
    generate_csrf_token,
    generate_login_nonce,
    generate_refresh_token,
    hash_token,
    invalidate_csrf_token,
    is_dev_mock_login_allowed,
    is_special_email,
    set_access_cookie,
    set_auth_cookies,
    validate_csrf,
    verify_google_id_token,
)
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.auth import (
    AuthResponse,
    BookmarkActionResponse,
    BookmarkItem,
    BookmarkListResponse,
    GoogleLoginRequest,
    PublicUserProfileResponse,
    UpdateProfileRequest,
    UserResponse,
    sanitize_stored_avatar_url,
)

logger = logging.getLogger("api.routes.auth")

router = APIRouter(tags=["Auth & Users"])

_DEV_MOCK_EMAIL_KEYWORDS = (
    "student", "testuser", "bm_test", "csrf_test",
    "verified", "alice", "bob", "sec_", "spammer", "mod_", "user",
)


def _resolve_batch_info_or_forbid(email: str, allow_dev_keywords: bool = False, clear_resp: Response = None) -> dict:
    batch_info = extract_batch_info(email)
    if batch_info:
        return batch_info
    if allow_dev_keywords and any(k in email for k in _DEV_MOCK_EMAIL_KEYWORDS):
        return {
            "batch_year": 2024,
            "year_of_study": 2,
            "max_allowed_term": 8,
            "allowed_terms": [f"Term {i}" for i in range(1, 9)],
        }
    if clear_resp is not None:
        clear_auth_cookies(clear_resp)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access restricted: Only SST students can login.",
    )


def _validate_login_origin(request: Request, in_dev_mode: bool) -> None:
    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        raise HTTPException(status_code=403, detail="Forbidden: Cross-site login blocked.")

    allowed = set()
    if settings.APP_ORIGIN:
        allowed.add(settings.APP_ORIGIN.rstrip("/"))
    if in_dev_mode or not settings.is_deployed:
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
        if allowed and origin.rstrip("/") not in allowed:
            raise HTTPException(status_code=403, detail="Forbidden: Origin mismatch on login.")
    elif referer:
        parsed_ref = urlparse(referer)
        if parsed_ref.scheme not in ("http", "https") or not parsed_ref.netloc:
            raise HTTPException(status_code=403, detail="Forbidden: Invalid Referer header on login.")
        ref_origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}".rstrip("/")
        if allowed and ref_origin not in allowed:
            raise HTTPException(status_code=403, detail="Forbidden: Referer origin mismatch on login.")


def _to_user_response(user_doc: dict, batch_info: dict) -> UserResponse:
    email = user_doc["email"]
    is_special = user_doc.get("is_special", is_special_email(email))
    user_role = user_doc.get("role") or ("admin" if is_special else "student")
    return UserResponse(
        user_id=str(user_doc.get("user_id") or user_doc.get("_id")),
        email=email,
        display_name=user_doc.get("display_name", "SST Student"),
        username=user_doc.get("username", email.split("@")[0].replace(".", "_")),
        active_term=user_doc.get("active_term", 1),
        avatar_url=user_doc.get("avatar_url"),
        bio=user_doc.get("bio"),
        status=user_doc.get("status", "active"),
        role=user_role,
        batch_year=batch_info.get("batch_year"),
        year_of_study=batch_info.get("year_of_study"),
        max_allowed_term=batch_info.get("max_allowed_term"),
        is_special=is_special,
        needs_profile_setup=user_doc.get("needs_profile_setup", False),
    )


def _verify_google_login_identity(
    id_token_str: str,
    nonce: Optional[str],
    in_dev_mode: bool,
    is_mock: bool,
) -> tuple[str, str, str, Optional[str], dict, bool]:
    """Verifies Google ID token, nonce, and academic domain eligibility in the threadpool."""
    id_info = verify_google_id_token(id_token_str, expected_nonce=nonce)
    sub = id_info["sub"]
    email = id_info.get("email", "").lower().strip()
    name = id_info.get("name", "SST Student")
    picture = sanitize_stored_avatar_url(id_info.get("picture"))

    is_special = is_special_email(email)
    batch_info = _resolve_batch_info_or_forbid(email, allow_dev_keywords=(in_dev_mode and is_mock))
    return sub, email, name, picture, batch_info, is_special


def _create_google_login_session(
    sub: str,
    email: str,
    name: str,
    picture: Optional[str],
    batch_info: dict,
    is_special: bool,
) -> tuple[dict, str, str, str]:
    """Persists verified user upsert + refresh session and mints JWT/CSRF tokens in threadpool."""
    repos = get_repositories()
    now_utc = datetime.now(timezone.utc)
    raw_refresh, refresh_hash = generate_refresh_token()
    refresh_expires = now_utc + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    try:
        user_doc = repos.users.upsert_on_login(
            sub=sub,
            email=email,
            display_name=name,
            avatar_url=picture,
            batch_info=batch_info,
            is_special=is_special,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    user_id = user_doc["user_id"]
    repos.users.create_session(user_id, refresh_hash, refresh_expires)

    user_role = user_doc.get("role") or ("admin" if is_special else "student")
    access_jwt = create_access_jwt(
        sub=sub,
        email=email,
        role=user_role,
        token_version=int(user_doc.get("token_version") or 0),
    )
    csrf_token = generate_csrf_token(sub=sub)
    return user_doc, access_jwt, raw_refresh, csrf_token


def _rotate_refresh_session(
    refresh_token: str,
    repos: RepositoryBundle,
) -> tuple[str, dict, dict, str, Optional[str], str]:
    """Synchronous refresh session validation, atomic rotation/grace handling, and CSRF creation."""
    old_hash = hash_token(refresh_token)
    new_raw_refresh, new_refresh_hash = generate_refresh_token()
    new_expires = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    outcome, session = repos.users.consume_refresh_session(
        old_hash,
        new_refresh_hash,
        new_expires,
        grace_seconds=settings.REFRESH_ROTATION_GRACE_SECONDS,
    )
    if outcome == "reused":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token reuse detected; session revoked.",
        )
    if outcome == "invalid" or not session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session is expired, revoked, or already rotated.",
        )

    user_doc = repos.users.get_by_id(session["user_id"])
    if not user_doc or user_doc.get("status") != "active":
        repos.users.revoke_session(session.get("refresh_token_hash", old_hash))
        raise HTTPException(status_code=401, detail="Account is disabled or not found.")

    email = user_doc["email"]
    sub = user_doc["google_sub_id"]
    try:
        batch_info = _resolve_batch_info_or_forbid(
            email, allow_dev_keywords=is_dev_mock_login_allowed()
        )
    except HTTPException:
        repos.users.revoke_session(session.get("refresh_token_hash", old_hash))
        raise

    user_role = user_doc.get("role") or ("admin" if is_special_email(email) else "student")
    new_access_jwt = create_access_jwt(
        sub=sub,
        email=email,
        role=user_role,
        token_version=int(user_doc.get("token_version") or 0),
    )
    csrf_token = generate_csrf_token(sub=sub)
    rotated_raw = new_raw_refresh if outcome == "rotated" else None
    return outcome, user_doc, batch_info, new_access_jwt, rotated_raw, csrf_token


@router.get("/api/auth/nonce")
async def get_login_nonce(request: Request, response: Response):
    """Async handler: checks async rate limit, then issues nonce in worker threadpool."""
    await check_rate_limit_async(
        request,
        action="nonce",
        identifier="global",
        max_requests=settings.RATE_LIMIT_NONCE_MAX,
        window_seconds=settings.RATE_LIMIT_NONCE_WINDOW,
    )
    nonce = await run_in_threadpool(generate_login_nonce)
    response.headers["Cache-Control"] = "no-store"
    return {"nonce": nonce}


@router.post("/api/auth/google", response_model=AuthResponse)
async def login_google(
    body: GoogleLoginRequest,
    request: Request,
    response: Response,
):
    """Async handler: awaits async rate limiter, offloads blocking Google/DB/CSRF work."""
    is_mock = body.id_token.startswith("mock:")
    in_dev_mode = is_dev_mock_login_allowed()
    if not (in_dev_mode and is_mock):
        await check_rate_limit_async(
            request,
            action="login",
            identifier="ip",
            max_requests=settings.RATE_LIMIT_LOGIN_MAX,
            window_seconds=settings.RATE_LIMIT_LOGIN_WINDOW,
        )

    _validate_login_origin(request, in_dev_mode)
    sub, email, name, picture, batch_info, is_special = await run_in_threadpool(
        _verify_google_login_identity,
        body.id_token,
        body.nonce,
        in_dev_mode,
        is_mock,
    )
    if not (in_dev_mode and is_mock):
        await enforce_rate_limit(
            limiter_key=f"rate_limit:login_user:{hash_token(sub)[:16]}",
            max_requests=settings.RATE_LIMIT_LOGIN_MAX,
            window_seconds=settings.RATE_LIMIT_LOGIN_WINDOW,
            detail="Too many requests for login. Please wait a moment before trying again.",
        )

    user_doc, access_jwt, raw_refresh, csrf_token = await run_in_threadpool(
        _create_google_login_session,
        sub,
        email,
        name,
        picture,
        batch_info,
        is_special,
    )
    set_auth_cookies(response, access_jwt, raw_refresh)
    response.headers["Cache-Control"] = "no-store"

    return AuthResponse(user=_to_user_response(user_doc, batch_info), csrf_token=csrf_token)


@router.post("/api/auth/refresh", response_model=AuthResponse)
async def refresh_session(
    request: Request,
    response: Response,
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: awaits async rate limiter, offloads blocking session rotation."""
    validate_csrf(request, require_token=False)

    req_id = getattr(request.state, "request_id", None)
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        err_resp = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={
                "error": "UNAUTHORIZED",
                "message": "Missing refresh token cookie.",
                "request_id": req_id,
            },
        )
        err_resp.headers["Cache-Control"] = "no-store"
        return err_resp

    await check_rate_limit_async(
        request,
        action="refresh",
        identifier="refresh_ip",
        max_requests=settings.RATE_LIMIT_REFRESH_MAX,
        window_seconds=settings.RATE_LIMIT_REFRESH_WINDOW,
    )

    try:
        outcome, user_doc, batch_info, new_access_jwt, new_raw_refresh, csrf_token = await run_in_threadpool(
            _rotate_refresh_session,
            refresh_token,
            repos,
        )
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            err_resp = JSONResponse(
                status_code=exc.status_code,
                content={
                    "error": "UNAUTHORIZED" if exc.status_code == 401 else "FORBIDDEN",
                    "message": str(exc.detail),
                    "request_id": req_id,
                },
            )
            err_resp.headers["Cache-Control"] = "no-store"
            clear_auth_cookies(err_resp)
            return err_resp
        raise

    if outcome == "rotated" and new_raw_refresh:
        set_auth_cookies(response, new_access_jwt, new_raw_refresh)
    else:
        set_access_cookie(response, new_access_jwt)
    response.headers["Cache-Control"] = "no-store"

    return AuthResponse(user=_to_user_response(user_doc, batch_info), csrf_token=csrf_token)


@router.post("/api/auth/smoke-token")
async def issue_smoke_readonly_token(request: Request, response: Response):
    """
    Mints a short-lived (120s) read-only JWT for automated production smoke checks
    when presented with the configured SMOKE_CLIENT_SECRET in `X-Smoke-Secret`.
    """
    await check_rate_limit_async(
        request,
        action="smoke_token",
        identifier="smoke",
        max_requests=30,
        window_seconds=60,
    )
    configured_secret = (settings.SMOKE_CLIENT_SECRET or "").strip()
    if len(configured_secret) < 32:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Read-only smoke token endpoint is not configured.",
        )
    provided_secret = (request.headers.get("x-smoke-secret") or "").strip()
    if not provided_secret or not hmac.compare_digest(provided_secret, configured_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid smoke client secret.",
        )
    token = create_smoke_readonly_jwt(ttl_seconds=120)
    response.headers["Cache-Control"] = "no-store"
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": 120,
        "scope": "read_only_smoke",
    }


def _resolve_logout_caller_sub(request: Request, repos: RepositoryBundle) -> Optional[str]:
    """Identifies the logout caller from valid access JWT, session token family, or signature-verified JWT."""
    raw_jwt = request.cookies.get("access_token")
    if not raw_jwt:
        auth_hdr = request.headers.get("authorization", "")
        if auth_hdr.startswith("Bearer "):
            raw_jwt = auth_hdr.split(" ", 1)[1]
    if raw_jwt:
        try:
            claims = decode_access_jwt(raw_jwt)
            sub = (claims.get("sub") or "").strip()
            if sub:
                return sub
        except Exception:
            pass

    refresh_token = request.cookies.get("refresh_token")
    if refresh_token:
        session = repos.users.get_session_by_any_token_hash(hash_token(refresh_token))
        if session:
            user_doc = repos.users.get_by_id(session["user_id"])
            if user_doc and user_doc.get("google_sub_id"):
                return str(user_doc["google_sub_id"]).strip()

    if raw_jwt:
        return extract_sub_from_expired_or_valid_jwt(raw_jwt)
    return None


def _logout_sync(request: Request, repos: RepositoryBundle) -> None:
    caller_sub = _resolve_logout_caller_sub(request, repos)
    validate_csrf(request, expected_sub=caller_sub)
    refresh_token = request.cookies.get("refresh_token")
    csrf_header = request.headers.get("x-csrf-token", "").strip()

    if refresh_token:
        repos.users.revoke_session(hash_token(refresh_token))
    if csrf_header:
        invalidate_csrf_token(csrf_header)


@router.post("/api/auth/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: rate-limits, validates CSRF via threadpool, revokes session, clears cookies."""
    await check_rate_limit_async(
        request,
        action="logout",
        identifier="logout_ip",
        max_requests=30,
        window_seconds=60,
    )
    await run_in_threadpool(_logout_sync, request, repos)
    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return None


@router.get("/api/users/me", response_model=UserResponse)
def get_me(user: dict = Depends(get_current_student)):
    """Synchronous handler (threadpool): returns authenticated user profile."""
    if user.get("is_smoke_readonly"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Read-only smoke principal does not have a user profile.",
        )
    email = user["email"]
    batch_info = extract_batch_info(email)
    if not batch_info:
        if is_dev_mock_login_allowed() and any(k in email for k in _DEV_MOCK_EMAIL_KEYWORDS):
            batch_info = {
                "batch_year": 2024,
                "year_of_study": 2,
                "max_allowed_term": 8,
            }
        else:
            batch_info = {
                "batch_year": None,
                "year_of_study": 1,
                "max_allowed_term": 4,
            }
    return _to_user_response(user, batch_info)


def _get_public_user_profile_sync(
    username: str,
    user: dict,
    repos: RepositoryBundle,
) -> PublicUserProfileResponse:
    """Synchronous public student profile & stats fetch executed in threadpool."""
    clean_username = username.strip().lower()
    with measure_sequential_db("db_user"):
        target_user = repos.users.get_by_username(clean_username)
    if not target_user or target_user.get("status") != "active":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Student '@{clean_username}' not found.",
        )

    target_user_id = target_user["user_id"]
    is_elevated = user.get("role") in ("moderator", "admin")
    max_term = None if is_elevated else get_user_max_allowed_term(user)

    timer = get_request_timer()
    executor = _get_db_read_executor()
    import time as _time

    db_start = _time.perf_counter()
    comment_fut = executor.submit(
        _timed_call,
        timer,
        "db_note",
        lambda: repos.comments.get_user_comment_stats(
            target_user_id,
            viewer_max_term=max_term,
            viewer_is_elevated=is_elevated,
        ),
    )
    quiz_fut = executor.submit(
        _timed_call,
        timer,
        "db_note",
        repos.quizzes.get_user_stats,
        target_user_id,
    )
    try:
        wait((comment_fut, quiz_fut))
        total_comments, total_upvotes, recent_comments = comment_fut.result()
        quiz_stats = quiz_fut.result()
    finally:
        if timer is not None:
            timer.add("db_wait", (_time.perf_counter() - db_start) * 1000.0)

    target_email = target_user.get("email", "")
    user_role = (
        "admin"
        if is_special_email(target_email)
        else (target_user.get("role") or "student")
    )
    badges = ["🎓 Academic Peer"]
    if total_upvotes >= 10:
        badges.append("⭐ Helpful Contributor")
    if total_upvotes >= 30:
        badges.append("🔥 Top Contributor")
    if total_upvotes >= 100:
        badges.append("🏆 Master Scholar")
    if user_role in ("moderator", "admin"):
        badges.append("🛡️ Community Guardian")

    batch_info = extract_batch_info(target_email) or {}

    return PublicUserProfileResponse(
        user_id=target_user_id,
        username=clean_username,
        display_name=target_user.get("display_name", "Student"),
        avatar_url=target_user.get("avatar_url"),
        bio=target_user.get("bio"),
        role=user_role,
        active_term=target_user.get("active_term", 1),
        batch_year=batch_info.get("batch_year"),
        total_comments=total_comments,
        total_upvotes=total_upvotes,
        badges=badges,
        recent_comments=recent_comments,
        quiz_stats=quiz_stats,
    )


@router.get("/api/users/{username}/profile", response_model=PublicUserProfileResponse)
async def get_public_user_profile(
    username: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: rate-limits and fetches public student profile & stats in threadpool."""
    if user.get("is_smoke_readonly"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Read-only smoke principal cannot view student profiles.",
        )
    await enforce_rate_limit(
        limiter_key=f"rate_limit:profile_view:{user['user_id']}",
        max_requests=60,
        window_seconds=60,
        detail="Too many profile requests. Please wait a moment before trying again.",
    )
    return await run_in_threadpool(_get_public_user_profile_sync, username, user, repos)


def _update_my_profile_sync(
    body: UpdateProfileRequest,
    user: dict,
    repos: RepositoryBundle,
) -> UserResponse:
    """Synchronous profile update validation and persistence executed in threadpool."""
    user_id = user["user_id"]
    updates = {}

    if body.display_name is not None:
        clean_name = body.display_name.strip()
        if len(clean_name) < 1 or len(clean_name) > 100:
            raise HTTPException(status_code=400, detail="Display name must be 1 to 100 characters.")
        updates["display_name"] = clean_name

    if body.username is not None:
        clean_uname = body.username.strip().lower()
        if len(clean_uname) < 3 or len(clean_uname) > 30 or not re.match(r"^[a-zA-Z0-9_]+$", clean_uname):
            raise HTTPException(
                status_code=400,
                detail="Username must be 3-30 characters containing only letters, numbers, and underscores.",
            )
        updates["username"] = clean_uname

    if body.active_term is not None:
        max_allowed = get_user_max_allowed_term(user)
        if body.active_term < 1 or body.active_term > max_allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Active term must be between 1 and {max_allowed}.",
            )
        updates["active_term"] = body.active_term

    if "avatar_url" in body.model_fields_set:
        updates["avatar_url"] = body.avatar_url

    if "bio" in body.model_fields_set:
        updates["bio"] = body.bio.strip() or None if body.bio is not None else None

    if body.needs_profile_setup is not None:
        updates["needs_profile_setup"] = body.needs_profile_setup

    if not updates:
        raise HTTPException(status_code=400, detail="No profile updates provided.")

    try:
        updated_user = repos.users.update_profile(user_id, updates)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    batch_info = extract_batch_info(updated_user["email"]) or {
        "batch_year": user.get("batch_year"),
        "year_of_study": user.get("year_of_study", 1),
        "max_allowed_term": user.get("max_allowed_term", 4),
    }
    return _to_user_response(updated_user, batch_info)


@router.patch("/api/users/me", response_model=UserResponse)
async def update_my_profile(
    body: UpdateProfileRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: validates CSRF & profile update via threadpool and enforces rate limit."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    max_requests = getattr(settings, "RATE_LIMIT_PROFILE_UPDATE_MAX", 15)
    window_seconds = getattr(settings, "RATE_LIMIT_PROFILE_UPDATE_WINDOW", 60)
    await enforce_rate_limit(
        limiter_key=f"rate_limit:profile_update:{user['user_id']}",
        max_requests=max_requests,
        window_seconds=window_seconds,
        detail=f"Too Many Requests: Maximum {max_requests} profile updates per minute allowed.",
    )
    return await run_in_threadpool(_update_my_profile_sync, body, user, repos)


def _delete_me_sync(
    request: Request,
    user: dict,
    repos: RepositoryBundle,
) -> None:
    """Synchronous cascade account deletion and CSRF invalidation executed in threadpool."""
    repos.users.delete_cascade(user["user_id"], raw_id=user.get("_id"))

    csrf_header = request.headers.get("x-csrf-token", "").strip()
    if csrf_header:
        invalidate_csrf_token(csrf_header)


@router.delete("/api/users/me", status_code=204)
async def delete_me(
    request: Request,
    response: Response,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: validates CSRF, enforces rate limit, cascade-deletes account via threadpool."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    await enforce_rate_limit(
        limiter_key=f"rate_limit:account_delete:{user['user_id']}",
        max_requests=5,
        window_seconds=60,
        detail="Too many account deletion requests. Please wait a moment before trying again.",
    )
    try:
        await run_in_threadpool(_delete_me_sync, request, user, repos)
    except HTTPException:
        raise
    except Exception as exc:
        req_id = getattr(request.state, "request_id", None)
        logger.error("Account deletion failed midway [req_id=%s]: %s", req_id, type(exc).__name__)
        err_resp = JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "INTERNAL_SERVER_ERROR",
                "message": "Account deletion encountered an error and will be completed automatically. Please sign in again later.",
                "request_id": req_id,
            },
        )
        if req_id:
            err_resp.headers["X-Request-ID"] = str(req_id)
        err_resp.headers["Cache-Control"] = "no-store"
        clear_auth_cookies(err_resp)
        return err_resp

    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return None


@router.get("/api/bookmarks", response_model=BookmarkListResponse)
def list_bookmarks(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): lists bookmarks for the authenticated student."""
    items = [BookmarkItem(**doc) for doc in repos.bookmarks.list_for_user(user["user_id"])]
    return BookmarkListResponse(bookmarks=items)


@router.put("/api/bookmarks/{note_id}", response_model=BookmarkActionResponse)
async def add_bookmark(
    note_id: str,
    request: Request,
    response: Response,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Bookmarks an accessible lecture note."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    await check_rate_limit_async(request, action="bookmark", identifier=user["user_id"], max_requests=60, window_seconds=60)
    note = await run_in_threadpool(require_note_access, note_id, user, repos, metadata_only=True)
    clean_note_id = note["note_id"]

    created = await run_in_threadpool(repos.bookmarks.add, user["user_id"], clean_note_id)
    if created:
        response.status_code = status.HTTP_201_CREATED
        return BookmarkActionResponse(note_id=clean_note_id, status="created")
    return BookmarkActionResponse(note_id=clean_note_id, status="already_bookmarked")


@router.delete("/api/bookmarks/{note_id}", status_code=204)
async def delete_bookmark(
    note_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Removes a bookmark."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    await check_rate_limit_async(request, action="bookmark", identifier=user["user_id"], max_requests=60, window_seconds=60)
    await run_in_threadpool(repos.bookmarks.remove, user["user_id"], note_id.lower().strip())
    return Response(status_code=204)
