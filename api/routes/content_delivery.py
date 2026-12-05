"""Protected content-session issuance and version rollback endpoints for HTML lectures."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from api.core.config import settings
from api.core.content_capability import mint_content_capability
from api.core.dependencies import get_current_student, require_moderator, require_note_access
from api.core.security import validate_csrf
from api.repositories import RepositoryBundle, get_repositories

router = APIRouter(prefix="/api/notes", tags=["Content Delivery"])


@router.post("/{note_id}/content-session")
def issue_content_session(
    note_id: str,
    request: Request,
    version: Optional[int] = Query(None, ge=1),
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """
    Authenticates student/staff access to `note_id` and issues a short-lived
    path-scoped capability URL on the separate content origin.
    """
    validate_csrf(request, expected_sub=user["google_sub_id"])
    clean_id = note_id.lower().strip()
    doc = require_note_access(clean_id, user, repos)

    if doc.get("content_format") != "html_package" or not doc.get("html_package"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This lecture does not use an HTML package.",
        )

    pkg = doc["html_package"]
    target_version = int(pkg["current_version"])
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

    entry_file = str(pkg.get("entry_file") or "index.html").lstrip("/")
    token, expires_at = mint_content_capability(clean_id, target_version)
    content_origin = (settings.CONTENT_ORIGIN or "http://127.0.0.1:8001").rstrip("/")
    entry_url = f"{content_origin}/c/{token}/lectures/{clean_id}/versions/{target_version}/{entry_file}"

    return {
        "note_id": clean_id,
        "version": target_version,
        "entry_url": entry_url,
        "expires_at": expires_at,
        "bridge_protocol_version": int(pkg.get("bridge_protocol_version", 1)),
        "content_checksum": pkg.get("content_checksum", ""),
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
    clean_id = note_id.lower().strip()
    doc = repos.notes.get_by_id(clean_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lecture not found.")

    if doc.get("content_format") != "html_package" or not doc.get("html_package"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Lecture does not have an HTML package to roll back.",
        )

    pkg = dict(doc["html_package"])
    versions = pkg.get("versions", [])
    target = next((v for v in versions if int(v.get("version", -1)) == version), None)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Version {version} not found in lecture version history.",
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    pkg["current_version"] = version
    pkg["storage_prefix"] = target["storage_prefix"]
    pkg["content_checksum"] = target["checksum"]
    pkg["entry_file"] = target.get("entry_file", "index.html")
    pkg["bridge_protocol_version"] = int(target.get("bridge_protocol_version", 1))
    pkg["published_at"] = now_iso
    pkg["published_by"] = user.get("email") or user.get("user_id")

    updated_doc = dict(doc)
    updated_doc.pop("_id", None)
    updated_doc["html_package"] = pkg
    updated_doc["last_updated"] = now_iso
    repos.notes.upsert(clean_id, updated_doc)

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
