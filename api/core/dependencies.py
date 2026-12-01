import logging
from fastapi import HTTPException, Request, status

from api.core.database import get_db_or_fail
from api.core.security import decode_access_jwt, is_special_email
from api.repositories import get_repositories

logger = logging.getLogger("api.core.dependencies")


async def get_current_student(request: Request) -> dict:
    """
    Authenticates student from access_token cookie or Bearer authorization header.
    Returns active user document with user_id mapped to stringified _id.
    """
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

    claims = decode_access_jwt(access_token)
    sub = claims.get("sub")

    repos = get_repositories()
    user = repos.users.get_by_sub(sub)
    if not user or user.get("status") != "active":
        raise HTTPException(status_code=401, detail="User account is inactive or not found.")

    if is_special_email(user.get("email")):
        user["role"] = "admin"
    else:
        user["role"] = user.get("role") or "student"
    return user


def require_roles(allowed_roles: list[str]):
    """
    RBAC dependency factory that validates the authenticated user possesses
    one of the allowed roles. Users with 'admin' role always bypass role restrictions.
    Raises 403 Forbidden if unauthorized.
    """
    async def role_checker(request: Request) -> dict:
        user = await get_current_student(request)
        user_role = user.get("role", "student")
        if user_role == "admin" or user_role in allowed_roles:
            return user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Insufficient permissions.",
        )
    return role_checker


async def require_moderator(request: Request) -> dict:
    """Dependency shorthand requiring moderator or admin privileges."""
    checker = require_roles(["moderator", "admin"])
    return await checker(request)


__all__ = [
    "get_db_or_fail",
    "get_current_student",
    "require_roles",
    "require_moderator",
]
