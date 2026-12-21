import logging
import re
from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from api.core.dependencies import (
    authenticate_and_require_note_access,
    get_current_student,
    get_user_max_allowed_term,
    require_moderator,
)
from api.core.rate_limiter import check_rate_limit
from api.core.security import validate_csrf
from api.core.timing import measure_stage
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.note import NoteDocument, NoteIndexItem, NoteUpsertRequest, serialize_note_for_user

logger = logging.getLogger("api.routes.notes")

router = APIRouter(prefix="/api/notes", tags=["Notes"])
_VALID_NOTE_ID_RE = re.compile(r"^[a-z0-9-]+$")


@router.get("", response_model=List[NoteIndexItem])
def list_notes(
    include_drafts: bool = Query(False, description="Include draft notes (moderator/admin only)"),
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): returns term-filtered catalogue index."""
    is_elevated = user.get("role") in ("moderator", "admin")
    can_include_drafts = include_drafts and is_elevated
    max_term = None if is_elevated else get_user_max_allowed_term(user)

    items = repos.notes.list_notes(
        max_allowed_term=max_term,
        include_drafts=can_include_drafts,
    )
    return [NoteIndexItem(**item) for item in items]


@router.get("/{note_id}")
def get_note_by_id(
    note_id: str,
    request: Request,
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): fetches user + note concurrently with projection."""
    user, doc = authenticate_and_require_note_access(
        request, note_id, repos, metadata_only=False
    )
    with measure_stage("ser"):
        return serialize_note_for_user(doc, user)


@router.post("", response_model=NoteDocument, status_code=status.HTTP_201_CREATED)
def create_note(
    request: Request,
    body: NoteUpsertRequest,
    user: dict = Depends(require_moderator),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): creates a new course lecture note."""
    validate_csrf(request, expected_sub=user.get("google_sub_id"))
    check_rate_limit(request, action="notes_write", identifier=user["user_id"], max_requests=30, window_seconds=60)
    note_data = body.model_dump()
    note_data["last_updated"] = datetime.now(timezone.utc).isoformat()
    note_data["schema_version"] = 1
    note_id = note_data["note_id"]

    try:
        saved = repos.notes.create(note_data)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Note with note_id '{note_id}' already exists. Use PUT to update.",
        )

    repos.comments.add_audit_log(
        action="created_note",
        comment_id=f"note_{note_id}",
        moderator_id=user["user_id"],
        moderator_name=user.get("display_name", "Moderator"),
        moderator_role=user.get("role", "moderator"),
        note_id=note_id,
        comment_content=f"Created note '{body.topic_title}'",
    )
    return NoteDocument(**saved)


@router.put("/{note_id}", response_model=NoteDocument)
def update_note(
    note_id: str,
    request: Request,
    body: NoteUpsertRequest,
    user: dict = Depends(require_moderator),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): updates or upserts an existing course lecture note."""
    validate_csrf(request, expected_sub=user.get("google_sub_id"))
    check_rate_limit(request, action="notes_write", identifier=user["user_id"], max_requests=30, window_seconds=60)
    note_data = body.model_dump()
    clean_note_id = note_id.strip().lower()
    if not _VALID_NOTE_ID_RE.match(clean_note_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid note_id format: must contain only lowercase letters, numbers, and hyphens.",
        )
    note_data["note_id"] = clean_note_id
    note_data["last_updated"] = datetime.now(timezone.utc).isoformat()
    # Preserve server-managed publishing metadata and schema_version on routine Studio edits
    note_data.pop("content_format", None)
    note_data.pop("html_package", None)
    note_data.pop("schema_version", None)

    saved = repos.notes.upsert(clean_note_id, note_data)
    repos.comments.add_audit_log(
        action="updated_note",
        comment_id=f"note_{clean_note_id}",
        moderator_id=user["user_id"],
        moderator_name=user.get("display_name", "Moderator"),
        moderator_role=user.get("role", "moderator"),
        note_id=clean_note_id,
        comment_content=f"Updated note '{body.topic_title}'",
    )
    return NoteDocument(**saved)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(
    note_id: str,
    request: Request,
    user: dict = Depends(require_moderator),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): deletes a course lecture note."""
    validate_csrf(request, expected_sub=user.get("google_sub_id"))
    check_rate_limit(request, action="notes_write", identifier=user["user_id"], max_requests=30, window_seconds=60)
    clean_note_id = note_id.strip().lower()
    deleted = repos.notes.delete(clean_note_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Note '{clean_note_id}' not found.",
        )

    repos.comments.add_audit_log(
        action="deleted_note",
        comment_id=f"note_{clean_note_id}",
        moderator_id=user["user_id"],
        moderator_name=user.get("display_name", "Moderator"),
        moderator_role=user.get("role", "moderator"),
        note_id=clean_note_id,
        comment_content=f"Deleted note '{clean_note_id}'",
    )
