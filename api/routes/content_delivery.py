"""Protected content-session issuance and version rollback endpoints for HTML lectures."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from api.core.config import settings
from api.core.content_capability import mint_content_capability
from api.core.dependencies import (
    authenticate_and_require_note_access,
    require_moderator,
)
from api.core.rate_limiter import check_rate_limit
from api.core.security import validate_csrf
from api.repositories import RepositoryBundle, get_repositories

router = APIRouter(prefix="/api/notes", tags=["Content Delivery"])


@router.post("/{note_id}/content-session")
def issue_content_session(
    note_id: str,
    request: Request,
    response: Response,
    version: Optional[int] = Query(None, ge=1),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """
    Authenticates student/staff access to `note_id` (fetching user + lightweight
    package metadata concurrently) and issues a short-lived capability URL on the
    separate content origin.
    """
    clean_id = note_id.lower().strip()
    user, doc = authenticate_and_require_note_access(
        request, clean_id, repos, content_session_only=True
    )
    validate_csrf(request, expected_sub=user["google_sub_id"])
    check_rate_limit(request, action="content_session", identifier=user["user_id"], max_requests=120, window_seconds=60)

    if doc.get("content_format") != "html_package" or not doc.get("html_package"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This lecture does not use an HTML package.",
        )

    pkg = doc["html_package"]
    target_version = int(pkg["current_version"])
    entry_file = str(pkg.get("entry_file") or "index.html").lstrip("/")
    bridge_protocol_version = int(pkg.get("bridge_protocol_version", 1))
    content_checksum = pkg.get("content_checksum", "")

    if version is not None and version != target_version:
        if user.get("role") not in ("moderator", "admin"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only moderators or admins can preview non-active versions.",
            )
        versions = {int(v["version"]): v for v in pkg.get("versions", []) if "version" in v}
        if version not in versions:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Version {version} does not exist for lecture '{clean_id}'.",
            )
        target_version = version
        selected = versions[target_version]
        entry_file = str(selected.get("entry_file") or entry_file or "index.html").lstrip("/")
        bridge_protocol_version = int(selected.get("bridge_protocol_version", bridge_protocol_version))
        content_checksum = selected.get("checksum", "")

    token, expires_at = mint_content_capability(clean_id, target_version)
    content_origin = (settings.CONTENT_ORIGIN or "http://127.0.0.1:8001").rstrip("/")
    entry_url = f"{content_origin}/c/{token}/lectures/{clean_id}/versions/{target_version}/{entry_file}"
    response.headers["Cache-Control"] = "no-store"

    return {
        "note_id": clean_id,
        "version": target_version,
        "entry_url": entry_url,
        "expires_at": expires_at,
        "bridge_protocol_version": bridge_protocol_version,
        "content_checksum": content_checksum,
    }


@router.post("/{note_id}/versions/{version}/rollback")
def rollback_lecture_version(
    note_id: str,
    version: int,
    request: Request,
    user: dict = Depends(require_moderator),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Switches `html_package.current_version` to an existing immutable version without deleting artifacts."""
    validate_csrf(request, expected_sub=user["google_sub_id"])
    check_rate_limit(request, action="content_rollback", identifier=user["user_id"], max_requests=20, window_seconds=60)
    clean_id = note_id.lower().strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    actor = user.get("email") or user.get("user_id")
    try:
        updated = repos.notes.rollback_html_package_version(
            clean_id,
            version,
            actor=actor,
            now_iso=now_iso,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    pkg = updated["html_package"]

    repos.comments.add_audit_log(
        action="lecture_version_rollback",
        comment_id=f"lecture:{clean_id}:v{version}",
        moderator_id=user["user_id"],
        moderator_name=user.get("display_name", user.get("email", "Staff")),
        moderator_role=user.get("role", "moderator"),
        note_id=clean_id,
        reason=f"Rolled back HTML lecture to immutable version {version}",
    )

    return {
        "note_id": clean_id,
        "current_version": version,
        "content_checksum": pkg["content_checksum"],
        "storage_prefix": pkg["storage_prefix"],
    }
