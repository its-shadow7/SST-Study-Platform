import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from api.core.dependencies import require_roles
from api.core.rate_limiter import check_rate_limit
from api.core.security import validate_csrf
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.comment import (
    ModerationAuditLogItem,
    ModerationAuditLogResponse,
    ModerationCommentResponse,
    ModerationQueueResponse,
    ResolveModerationRequest,
    ResolveModerationResponse,
)

logger = logging.getLogger("api.routes.moderation")

router = APIRouter(prefix="/api/moderation", tags=["moderation"])


@router.get("/queue", response_model=ModerationQueueResponse)
def get_moderation_queue(
    mod_status: Optional[Literal["reported", "quarantined"]] = Query(None, alias="status"),
    limit: int = Query(25, ge=1, le=100),
    cursor: Optional[str] = Query(None, max_length=512),
    user: dict = Depends(require_roles(["moderator", "admin"])),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): retrieves comments awaiting moderation."""
    try:
        raw_items, total, next_cursor, has_more = repos.comments.list_moderation_queue_paginated(
            status=mod_status,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    comments = [ModerationCommentResponse(**item) for item in raw_items]
    return ModerationQueueResponse(
        queue=comments,
        total=total,
        next_cursor=next_cursor,
        has_more=has_more,
    )


@router.post("/queue/{comment_id}/resolve", response_model=ResolveModerationResponse)
def resolve_moderation_item(
    comment_id: str,
    payload: ResolveModerationRequest,
    request: Request,
    user: dict = Depends(require_roles(["moderator", "admin"])),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): resolves a flagged or quarantined comment."""
    validate_csrf(request, expected_sub=user.get("google_sub_id"))
    check_rate_limit(request, action="moderation_resolve", identifier=user["user_id"], max_requests=60, window_seconds=60)
    clean_id = comment_id.strip()
    action = payload.action

    target = repos.comments.get_by_id(clean_id)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment '{clean_id}' not found.",
        )

    try:
        resolved = repos.comments.resolve_moderation(clean_id, action)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment '{clean_id}' not found.",
        )
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid moderation action '{action}'.",
        )

    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Comment has already been resolved by another moderation action.",
        )

    new_status = resolved.get("status", "published" if action == "approve" else "deleted")
    mod_id = user["user_id"]
    mod_name = user.get("display_name") or user.get("username", "Moderator")
    mod_role = user.get("role", "moderator")
    note_id = target.get("note_id", "general")

    repos.comments.add_audit_log(
        action=f"{action}d",
        comment_id=clean_id,
        moderator_id=mod_id,
        moderator_name=mod_name,
        moderator_role=mod_role,
        note_id=note_id,
        comment_content=target.get("content", ""),
        reason=f"Manually resolved as {action}d by {mod_role}",
    )

    author_id = target.get("user_id")
    if author_id and author_id != "[deleted]" and author_id != mod_id:
        if action == "approve":
            repos.notifications.create(
                user_id=author_id,
                notif_type="comment_status",
                title="Comment Approved",
                message=f"Your comment on '{note_id}' has been approved by the moderation team.",
                link=f"/read/{note_id}?commentId={clean_id}#comment-{clean_id}",
            )
        else:
            repos.notifications.create(
                user_id=author_id,
                notif_type="comment_status",
                title="Comment Removed",
                message=f"Your comment on '{note_id}' was removed for violating community guidelines.",
                link=f"/read/{note_id}#comments",
            )

    reporter_notifications = [
        {
            "user_id": rep_id,
            "notif_type": "report_resolved",
            "title": "Report Resolved",
            "message": f"A comment you reported on '{note_id}' has been reviewed and resolved.",
            "link": f"/read/{note_id}?commentId={clean_id}#comment-{clean_id}",
        }
        for rep_id in target.get("reported_by", [])
        if rep_id and rep_id != "[deleted]" and rep_id != mod_id and rep_id != author_id
    ]
    if reporter_notifications:
        repos.notifications.create_many(reporter_notifications)

    logger.info("Moderation item resolved: comment_id=%s, action=%s, moderator=%s", clean_id, action, mod_id)
    return ResolveModerationResponse(
        message=f"Comment {action}d successfully.",
        status=new_status,
        id=clean_id,
    )


@router.get("/audit-log", response_model=ModerationAuditLogResponse)
def get_moderation_audit_log(
    limit: int = Query(50, ge=1, le=100),
    cursor: Optional[str] = Query(None, max_length=512),
    user: dict = Depends(require_roles(["moderator", "admin"])),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): returns moderation audit trail."""
    try:
        raw_logs, total, next_cursor, has_more = repos.comments.list_audit_logs_paginated(
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    logs = [ModerationAuditLogItem(**entry) for entry in raw_logs]
    return ModerationAuditLogResponse(
        logs=logs,
        total=total,
        next_cursor=next_cursor,
        has_more=has_more,
    )
