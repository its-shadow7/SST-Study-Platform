import re
from typing import Any, List, Literal, Optional
from urllib.parse import urlsplit
from pydantic import BaseModel, Field, field_validator

_HOSTNAME_LABEL_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")


def validate_https_avatar_url(value: Any) -> Optional[str]:
    """
    Validates user-supplied avatar URLs.
    - Accepts None or empty/whitespace-only strings (normalized to None for removal).
    - Accepts valid absolute https:// URLs without embedded credentials.
    - Rejects javascript:, data:, file:, http:, malformed hosts, and control characters.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Avatar URL must be a string.")
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 500:
        raise ValueError("Avatar URL must be at most 500 characters.")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned) or "\\" in cleaned:
        raise ValueError("Avatar URL contains invalid whitespace or control characters.")

    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() != "https":
        raise ValueError("Avatar URL must use the https:// scheme.")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("Avatar URL must not contain embedded credentials.")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Avatar URL contains an invalid port.") from exc

    hostname = (parsed.hostname or "").strip()
    if not hostname or "." not in hostname or len(hostname) > 253:
        raise ValueError("Avatar URL must include a valid domain name.")
    labels = hostname.split(".")
    if any(not _HOSTNAME_LABEL_RE.match(lbl) for lbl in labels):
        raise ValueError("Avatar URL contains an invalid hostname.")

    return cleaned


def sanitize_stored_avatar_url(value: Any) -> Optional[str]:
    """Coerces unsafe or legacy invalid stored avatar URLs to None when rendering."""
    try:
        return validate_https_avatar_url(value)
    except ValueError:
        return None


class GoogleLoginRequest(BaseModel):
    id_token: str = Field(..., description="Google ID Token issued by GIS")
    nonce: Optional[str] = Field(None, description="One-time login nonce")


class UserResponse(BaseModel):
    user_id: str
    email: str
    display_name: str
    status: str
    role: Literal["student", "moderator", "admin"] = "student"
    username: str
    active_term: int = 1
    avatar_url: Optional[str] = None
    bio: Optional[str] = None
    csrf_token: Optional[str] = None
    batch_year: Optional[int] = None
    year_of_study: Optional[int] = None
    max_allowed_term: Optional[int] = None
    is_special: Optional[bool] = False
    needs_profile_setup: Optional[bool] = False

    @field_validator("avatar_url", mode="before")
    @classmethod
    def _safe_avatar_url(cls, value: Any) -> Optional[str]:
        return sanitize_stored_avatar_url(value)


class UpdateProfileRequest(BaseModel):
    display_name: Optional[str] = Field(None, min_length=1, max_length=100, description="Full display name")
    username: Optional[str] = Field(None, min_length=3, max_length=30, pattern=r'^[a-zA-Z0-9_]+$', description="Unique public handle")
    active_term: Optional[int] = Field(None, ge=1, le=32, description="Active curriculum term")
    avatar_url: Optional[str] = Field(None, max_length=500, description="Avatar image URL")
    bio: Optional[str] = Field(None, max_length=300, description="Short student bio")
    needs_profile_setup: Optional[bool] = Field(None, description="One-time onboarding setup status")

    @field_validator("avatar_url", mode="before")
    @classmethod
    def _validate_avatar_url(cls, value: Any) -> Optional[str]:
        return validate_https_avatar_url(value)


class PublicUserProfileResponse(BaseModel):
    user_id: str
    username: str
    display_name: str
    avatar_url: Optional[str] = None
    bio: Optional[str] = None
    role: str = "student"
    active_term: int = 1
    batch_year: Optional[int] = None
    total_comments: int = 0
    total_upvotes: int = 0
    badges: List[str] = []
    recent_comments: List[dict] = []
    quiz_stats: Optional[dict] = None

    @field_validator("avatar_url", mode="before")
    @classmethod
    def _safe_avatar_url(cls, value: Any) -> Optional[str]:
        return sanitize_stored_avatar_url(value)

class AuthResponse(BaseModel):
    user: UserResponse
    csrf_token: str

class BookmarkItem(BaseModel):
    note_id: str
    created_at: str

class BookmarkListResponse(BaseModel):
    bookmarks: List[BookmarkItem]

class BookmarkActionResponse(BaseModel):
    note_id: str
    status: str

class ErrorResponse(BaseModel):
    error: str
    message: str
    request_id: str
