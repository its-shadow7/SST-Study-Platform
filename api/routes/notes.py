import logging
from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from api.core.config import settings
from api.core.dependencies import get_current_student, require_moderator
from api.core.security import extract_batch_info, is_special_email, validate_csrf
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.note import NoteDocument, NoteIndexItem, NoteUpsertRequest, extract_term_number

logger = logging.getLogger("api.routes.notes")

router = APIRouter(prefix="/api/notes", tags=["Notes"])


def _get_user_max_allowed_term(user: dict) -> int:
    """Calculates max allowed curriculum term for user, with moderator/admin full bypass."""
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


@router.get("", response_model=List[NoteIndexItem])
async def list_notes(
    include_drafts: bool = Query(False, description="Include draft notes (moderator/admin only)"),
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Returns catalogue index of available course notes filtered by student's active term eligibility."""
    is_elevated = user.get("role") in ("moderator", "admin")
    can_include_drafts = include_drafts and is_elevated
    max_term = None if is_elevated else _get_user_max_allowed_term(user)

    items = repos.notes.list_notes(
        max_allowed_term=max_term,
        include_drafts=can_include_drafts,
    )
    return [NoteIndexItem(**item) for item in items]


@router.get("/{note_id}", response_model=NoteDocument)
async def get_note_by_id(
    note_id: str,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Fetches complete lecture note by note_id with term and draft gating."""
    is_elevated = user.get("role") in ("moderator", "admin")
    max_term = _get_user_max_allowed_term(user)

    doc = repos.notes.get_by_id(note_id)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Lecture note '{note_id}' not found.",
        )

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
            detail=f"Access denied: Lecture note '{note_id}' is currently unpublished.",
        )

    doc["term_number"] = term_num
    return NoteDocument(**doc)


@router.post("", response_model=NoteDocument, status_code=status.HTTP_201_CREATED)
async def create_note(
    request: Request,
    body: NoteUpsertRequest,
    user: dict = Depends(require_moderator),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Creates a new course lecture note directly in the repository."""
    validate_csrf(request)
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
async def update_note(
    note_id: str,
    request: Request,
    body: NoteUpsertRequest,
    user: dict = Depends(require_moderator),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Updates or upserts an existing course lecture note."""
    validate_csrf(request)
    note_data = body.model_dump()
    note_data["note_id"] = note_id
    note_data["last_updated"] = datetime.now(timezone.utc).isoformat()
    note_data["schema_version"] = 1

    saved = repos.notes.upsert(note_id, note_data)
    repos.comments.add_audit_log(
        action="updated_note",
        comment_id=f"note_{note_id}",
        moderator_id=user["user_id"],
        moderator_name=user.get("display_name", "Moderator"),
        moderator_role=user.get("role", "moderator"),
        note_id=note_id,
        comment_content=f"Updated note '{body.topic_title}'",
    )
    return NoteDocument(**saved)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_note(
    note_id: str,
    request: Request,
    user: dict = Depends(require_moderator),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Deletes a course lecture note from the repository."""
    validate_csrf(request)
    deleted = repos.notes.delete(note_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Note '{note_id}' not found.",
        )

    repos.comments.add_audit_log(
        action="deleted_note",
        comment_id=f"note_{note_id}",
        moderator_id=user["user_id"],
        moderator_name=user.get("display_name", "Moderator"),
        moderator_role=user.get("role", "moderator"),
        note_id=note_id,
        comment_content=f"Deleted note '{note_id}'",
    )
