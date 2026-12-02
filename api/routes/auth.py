import inspect
import logging
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from api.core.config import settings
from api.core.dependencies import (
    get_current_student,
    get_user_max_allowed_term,
    require_note_access,
)
from api.core.rate_limiter import check_rate_limit_async as _core_check_rate_limit_async
from api.core.security import (
    clear_auth_cookies,
    create_access_jwt,
    extract_batch_info,
    generate_csrf_token,
    generate_login_nonce,
    generate_refresh_token,
    hash_token,
    invalidate_csrf_token,
    is_dev_mock_login_allowed,
    is_special_email,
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
)

logger = logging.getLogger("api.routes.auth")

router = APIRouter(tags=["Auth & Users"])

_DEV_MOCK_EMAIL_KEYWORDS = (
    "student", "testuser", "bm_test", "csrf_test",
    "verified", "alice", "bob", "sec_", "spammer", "mod_", "user",
)


async def check_rate_limit(*args, **kwargs):
    try:
        import api.index
        fn = getattr(api.index, "check_rate_limit", _core_check_rate_limit_async)
        res = fn(*args, **kwargs)
        if inspect.isawaitable(res):
            return await res
        return res
    except Exception:
        return await _core_check_rate_limit_async(*args, **kwargs)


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
    origin = request.headers.get("origin", "")
    if origin and settings.APP_ORIGIN:
        clean_origin = origin.rstrip("/")
        clean_app = settings.APP_ORIGIN.rstrip("/")
        allowed = {clean_app}
        if in_dev_mode:
            allowed |= {
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:5174",
                "http://127.0.0.1:5174",
                "http://localhost:3000",
                "http://localhost:8000",
            }
        if clean_origin not in allowed:
            raise HTTPException(status_code=403, detail="Forbidden: Origin mismatch on login.")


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


@router.get("/api/auth/nonce")
async def get_login_nonce(request: Request):
    """Issues a one-time nonce echoed back in the Google login request body."""
    await check_rate_limit(
        request,
        action="nonce",
        identifier="global",
        max_requests=settings.RATE_LIMIT_NONCE_MAX,
        window_seconds=settings.RATE_LIMIT_NONCE_WINDOW,
    )
    return {"nonce": generate_login_nonce()}


@router.post("/api/auth/google", response_model=AuthResponse)
async def login_google(
    body: GoogleLoginRequest,
    request: Request,
    response: Response,
):
    is_mock = body.id_token.startswith("mock:")
    in_dev_mode = is_dev_mock_login_allowed()
    if not (in_dev_mode and is_mock):
        await check_rate_limit(
            request,
            action="login",
            identifier=body.id_token[:20],
            max_requests=settings.RATE_LIMIT_LOGIN_MAX,
            window_seconds=settings.RATE_LIMIT_LOGIN_WINDOW,
        )

    _validate_login_origin(request, in_dev_mode)
    id_info = verify_google_id_token(body.id_token, expected_nonce=body.nonce)
    sub = id_info["sub"]
    email = id_info.get("email", "").lower().strip()
    name = id_info.get("name", "SST Student")
    picture = id_info.get("picture")

    is_special = is_special_email(email)
    batch_info = _resolve_batch_info_or_forbid(email, allow_dev_keywords=(in_dev_mode and is_mock))

    repos = get_repositories()
    now_utc = datetime.now(timezone.utc)
    raw_refresh, refresh_hash = generate_refresh_token()
    refresh_expires = now_utc + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    user_doc = repos.users.upsert_on_login(
        sub=sub,
        email=email,
        display_name=name,
        avatar_url=picture,
        batch_info=batch_info,
        is_special=is_special,
    )
    user_id = user_doc["user_id"]
    repos.users.create_session(user_id, refresh_hash, refresh_expires)

    user_role = user_doc.get("role") or ("admin" if is_special else "student")
    access_jwt = create_access_jwt(sub=sub, email=email, role=user_role)
    csrf_token = generate_csrf_token(sub=sub)
    set_auth_cookies(response, access_jwt, raw_refresh)

    return AuthResponse(user=_to_user_response(user_doc, batch_info), csrf_token=csrf_token)


@router.post("/api/auth/refresh", response_model=AuthResponse)
async def refresh_session(
    request: Request,
    response: Response,
    repos: RepositoryBundle = Depends(get_repositories),
):
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Missing refresh token cookie.")

    await check_rate_limit(
        request,
        action="refresh",
        identifier=refresh_token[:16],
        max_requests=settings.RATE_LIMIT_REFRESH_MAX,
        window_seconds=settings.RATE_LIMIT_REFRESH_WINDOW,
    )

    old_hash = hash_token(refresh_token)
    session = repos.users.get_active_session(old_hash)
    if not session:
        clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="Refresh session is expired or revoked.")

    user_doc = repos.users.get_by_id(session["user_id"])
    if not user_doc or user_doc.get("status") != "active":
        clear_auth_cookies(response)
        raise HTTPException(status_code=401, detail="Account is disabled or not found.")

    email = user_doc["email"]
    sub = user_doc["google_sub_id"]
    batch_info = _resolve_batch_info_or_forbid(
        email, allow_dev_keywords=is_dev_mock_login_allowed(), clear_resp=response
    )

    new_raw_refresh, new_refresh_hash = generate_refresh_token()
    new_expires = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    rotated = repos.users.rotate_session(old_hash, new_refresh_hash, new_expires)
    if not rotated:
        clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session is expired, revoked, or already rotated.",
        )

    user_role = user_doc.get("role") or ("admin" if is_special_email(email) else "student")
    new_access_jwt = create_access_jwt(sub=sub, email=email, role=user_role)
    csrf_token = generate_csrf_token(sub=sub)
    set_auth_cookies(response, new_access_jwt, new_raw_refresh)

    return AuthResponse(user=_to_user_response(user_doc, batch_info), csrf_token=csrf_token)


@router.post("/api/auth/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request)
    refresh_token = request.cookies.get("refresh_token")
    csrf_header = request.headers.get("x-csrf-token", "").strip()

    if refresh_token:
        repos.users.revoke_session(hash_token(refresh_token))
    if csrf_header:
        invalidate_csrf_token(csrf_header)

    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return None


@router.get("/api/users/me", response_model=UserResponse)
async def get_me(user: dict = Depends(get_current_student)):
    email = user["email"]
    batch_info = extract_batch_info(email) or {
        "batch_year": None,
        "year_of_study": 1,
        "max_allowed_term": 4,
    }
    return _to_user_response(user, batch_info)


@router.get("/api/users/{username}/profile", response_model=PublicUserProfileResponse)
async def get_public_user_profile(
    username: str,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    clean_username = username.strip().lower()
    target_user = repos.users.get_by_username(clean_username)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Student '@{clean_username}' not found.",
        )

    target_user_id = target_user["user_id"]
    is_elevated = user.get("role") in ("moderator", "admin")
    max_term = None if is_elevated else get_user_max_allowed_term(user)
    published_notes = repos.notes.list_notes(max_allowed_term=None, include_drafts=False)
    published_note_ids = {
        (n.get("note_id") or "").strip().lower()
        for n in published_notes
        if n.get("note_id")
    }
    accessible_notes = repos.notes.list_notes(
        max_allowed_term=max_term,
        include_drafts=is_elevated,
    )
    accessible_note_ids = {
        (n.get("note_id") or "").strip().lower()
        for n in accessible_notes
        if n.get("note_id")
    }
    total_comments, total_upvotes, recent_comments = repos.comments.get_user_comment_stats(
        target_user_id,
        accessible_note_ids=accessible_note_ids,
        published_note_ids=published_note_ids,
    )
    quiz_stats = repos.quizzes.get_user_stats(target_user_id)

    user_role = target_user.get("role", "student")
    badges = ["🎓 Academic Peer"]
    if total_upvotes >= 10:
        badges.append("⭐ Helpful Contributor")
    if total_upvotes >= 30:
        badges.append("🔥 Top Contributor")
    if total_upvotes >= 100:
        badges.append("🏆 Master Scholar")
    if user_role in ("moderator", "admin"):
        badges.append("🛡️ Community Guardian")

    batch_info = extract_batch_info(target_user.get("email", "")) or {}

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


@router.patch("/api/users/me", response_model=UserResponse)
async def update_my_profile(
    body: UpdateProfileRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    import re
    validate_csrf(request)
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
        if body.active_term < 1 or body.active_term > settings.TOTAL_TERMS:
            raise HTTPException(status_code=400, detail=f"Active term must be between 1 and {settings.TOTAL_TERMS}.")
        updates["active_term"] = body.active_term

    if body.avatar_url is not None:
        updates["avatar_url"] = body.avatar_url.strip() or None

    if body.bio is not None:
        updates["bio"] = body.bio.strip() or None

    if body.needs_profile_setup is not None:
        updates["needs_profile_setup"] = body.needs_profile_setup

    if not updates:
        raise HTTPException(status_code=400, detail="No profile updates provided.")

    try:
        updated_user = repos.users.update_profile(user_id, updates)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    batch_info = extract_batch_info(updated_user["email"]) or {
        "batch_year": user.get("batch_year"),
        "year_of_study": user.get("year_of_study", 1),
        "max_allowed_term": user.get("max_allowed_term", 4),
    }
    return _to_user_response(updated_user, batch_info)


@router.delete("/api/users/me", status_code=204)
async def delete_me(
    request: Request,
    response: Response,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request)
    repos.users.delete_cascade(user["user_id"], raw_id=user.get("_id"))

    csrf_header = request.headers.get("x-csrf-token", "").strip()
    if csrf_header:
        invalidate_csrf_token(csrf_header)

    clear_auth_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return None


@router.get("/api/bookmarks", response_model=BookmarkListResponse)
async def list_bookmarks(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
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
    validate_csrf(request)
    note = require_note_access(note_id, user, repos)
    clean_note_id = note["note_id"]

    created = repos.bookmarks.add(user["user_id"], clean_note_id)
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
    validate_csrf(request)
    repos.bookmarks.remove(user["user_id"], note_id.lower().strip())
    return Response(status_code=204)
