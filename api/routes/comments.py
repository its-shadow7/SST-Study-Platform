import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool

from api.core.config import settings
from api.core.dependencies import (
    authenticate_and_require_note_access,
    get_current_student,
    require_note_access,
)
from api.core.moderation_providers import default_moderation_pipeline
from api.core.rate_limiter import enforce_rate_limit
from api.core.security import validate_csrf
from api.core.timing import measure_stage
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.comment import (
    CommentListResponse,
    CreateCommentRequest,
    DeleteCommentResponse,
    PublicCommentResponse,
    ReportCommentRequest,
    ReportCommentResponse,
    VoteCommentRequest,
    VoteCommentResponse,
    to_public_comment,
)

logger = logging.getLogger("api.routes.comments")

router = APIRouter(tags=["comments"])


def sanitize_comment_content(raw_text: str) -> str:
    """
    Preserves submitted Markdown, math, and angle-bracket code expressions (e.g. C++
    generics or comparison operators) while removing null bytes and enforcing the
    maximum comment length. XSS protection is enforced by the frontend Markdown AST
    sanitization pipeline (rehype-sanitize without rehype-raw).
    """
    if not raw_text:
        return ""
    return raw_text.replace("\x00", "").strip()[:1000]


async def check_comment_rate_limit(user_id: str) -> None:
    """Enforces rate limit: maximum 10 comments per minute per user_id."""
    max_requests = getattr(settings, "RATE_LIMIT_COMMENT_MAX", 10)
    window_seconds = getattr(settings, "RATE_LIMIT_COMMENT_WINDOW", 60)
    await enforce_rate_limit(
        limiter_key=f"rate_limit:comment:{user_id}",
        max_requests=max_requests,
        window_seconds=window_seconds,
        detail=f"Too Many Requests: Maximum {max_requests} comments per minute allowed.",
    )


async def check_content_safety(text: str) -> List[str]:
    """Validates comment text via the configured pluggable moderation pipeline."""
    return await default_moderation_pipeline.evaluate(text)


check_openai_moderation = check_content_safety


@router.get("/api/notes/{note_id}/comments", response_model=CommentListResponse)
def get_comments_for_note(
    note_id: str,
    request: Request,
    sort: str = Query("top", pattern="^(newest|top)$"),
    limit: int = Query(20, ge=1, le=50),
    cursor: Optional[str] = Query(None),
    comment_id: Optional[str] = Query(None),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): returns paginated root threads + bounded reply previews."""
    user, note = authenticate_and_require_note_access(
        request, note_id, repos, metadata_only=True
    )
    clean_target = comment_id.strip() if comment_id and comment_id.strip() else None
    try:
        with measure_stage("db_wait"):
            raw_comments, next_cursor, has_more = repos.comments.list_for_note_paginated(
                note["note_id"],
                sort=sort,
                limit=limit,
                cursor=cursor,
                target_comment_id=clean_target,
            )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    viewer_id = user.get("user_id")
    with measure_stage("ser"):
        comments = [to_public_comment(c, viewer_id) for c in raw_comments]
        return CommentListResponse(
            comments=comments,
            total=len(comments),
            next_cursor=next_cursor,
            has_more=has_more,
        )


@router.get(
    "/api/notes/{note_id}/comments/{parent_id}/replies",
    response_model=CommentListResponse,
)
def get_comment_replies(
    note_id: str,
    parent_id: str,
    request: Request,
    limit: int = Query(20, ge=1, le=50),
    cursor: Optional[str] = Query(None),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): loads cursor-paginated direct replies for a parent comment."""
    user, note = authenticate_and_require_note_access(
        request, note_id, repos, metadata_only=True
    )
    clean_parent_id = parent_id.strip()
    with measure_stage("db_wait"):
        parent = repos.comments.get_by_id(clean_parent_id)
    if not parent or parent.get("note_id") != note["note_id"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Parent comment '{clean_parent_id}' not found.",
        )

    try:
        with measure_stage("db_wait"):
            raw_replies, next_cursor, has_more = repos.comments.list_replies_paginated(
                note["note_id"],
                parent_id=clean_parent_id,
                limit=limit,
                cursor=cursor,
            )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    viewer_id = user.get("user_id")
    with measure_stage("ser"):
        comments = [to_public_comment(c, viewer_id) for c in raw_replies]
        return CommentListResponse(
            comments=comments,
            total=len(comments),
            next_cursor=next_cursor,
            has_more=has_more,
        )


def _validate_comment_request(
    request: Request,
    note_id: str,
    user: dict,
    repos: RepositoryBundle,
) -> dict:
    validate_csrf(request, expected_sub=user.get("google_sub_id"))
    return require_note_access(note_id, user, repos, metadata_only=True)


def _persist_comment_and_notify(
    repos: RepositoryBundle,
    clean_note_id: str,
    user: dict,
    cleaned_content: str,
    comment_status: str,
    flagged_reasons: List[str],
    clean_parent_id: Optional[str],
) -> dict:
    user_id = user["user_id"]
    parent = None
    if clean_parent_id:
        parent = repos.comments.get_by_id(clean_parent_id)
        if not parent or parent.get("status", "published") not in ("published", "reported"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Parent comment not found.",
            )
        if parent.get("note_id") != clean_note_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Parent comment does not belong to this lecture note.",
            )

    created = repos.comments.create(
        note_id=clean_note_id,
        user_id=user_id,
        content=cleaned_content,
        parent_id=clean_parent_id,
        status=comment_status,
        moderation_reasons=flagged_reasons,
    )
    comment_id = created["id"]

    parent_uid = parent.get("user_id") if parent else None
    if (
        clean_parent_id
        and parent
        and parent_uid not in (None, "", "[deleted]")
        and parent_uid != user_id
        and comment_status != "quarantined"
    ):
        try:
            repos.notifications.create(
                user_id=parent_uid,
                notif_type="reply",
                title="New Reply",
                message=f"@{user.get('username', 'Student')} replied to your comment on '{clean_note_id}'.",
                link=f"/read/{clean_note_id}?commentId={comment_id}#comment-{comment_id}",
            )
        except Exception as exc:
            logger.warning(
                "Comment created cleanly, but reply notification failed [comment_id=%s, note_id=%s]: %s",
                comment_id,
                clean_note_id,
                type(exc).__name__,
            )
    return created


@router.post(
    "/api/notes/{note_id}/comments",
    response_model=PublicCommentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_comment(
    note_id: str,
    payload: CreateCommentRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """
    Async handler: validates CSRF/note access via run_in_threadpool, awaits async
    rate limit and moderation providers, and persists the comment via run_in_threadpool.
    """
    note = await run_in_threadpool(_validate_comment_request, request, note_id, user, repos)
    clean_note_id = note["note_id"]
    user_id = user["user_id"]

    await check_comment_rate_limit(user_id)

    cleaned_content = sanitize_comment_content(payload.content)
    if not cleaned_content:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Comment content cannot be empty after sanitization.",
        )

    evaluation = await default_moderation_pipeline.evaluate_detailed(cleaned_content)
    flagged_reasons = evaluation.reasons
    comment_status = "quarantined" if evaluation.should_quarantine else "published"
    clean_parent_id = payload.parent_id.strip() if payload.parent_id else None

    created = await run_in_threadpool(
        _persist_comment_and_notify,
        repos,
        clean_note_id,
        user,
        cleaned_content,
        comment_status,
        flagged_reasons,
        clean_parent_id,
    )
    comment_id = created["id"]

    return PublicCommentResponse(
        id=comment_id,
        note_id=clean_note_id,
        user_id=user_id,
        content=cleaned_content,
        parent_id=clean_parent_id,
        score=0,
        user_vote=None,
        status=comment_status,
        reply_count=0,
        has_more_replies=False,
        created_at=created["created_at"],
        updated_at=created["updated_at"],
        username=user.get("username"),
        avatar_url=user.get("avatar_url"),
        author_role=user.get("role", "student"),
    )


def _vote_comment_sync(
    clean_id: str,
    action: str,
    user: dict,
    repos: RepositoryBundle,
) -> VoteCommentResponse:
    """Synchronous DB read/access check/vote mutation executed in threadpool."""
    target = repos.comments.get_by_id(clean_id)
    if not target or target.get("status", "published") not in ("published", "reported"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment '{clean_id}' not found.",
        )
    if target.get("note_id"):
        require_note_access(target["note_id"], user, repos, metadata_only=True)

    res = repos.comments.vote(clean_id, user["user_id"], action)
    if res is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment '{clean_id}' not found.",
        )
    user_vote, final_score = res
    return VoteCommentResponse(id=clean_id, score=final_score, user_vote=user_vote)


@router.post("/api/comments/{comment_id}/vote", response_model=VoteCommentResponse)
async def vote_comment(
    comment_id: str,
    payload: VoteCommentRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: validates CSRF & DB vote via threadpool and enforces vote rate limit."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    max_requests = getattr(settings, "RATE_LIMIT_COMMENT_VOTE_MAX", 60)
    window_seconds = getattr(settings, "RATE_LIMIT_COMMENT_VOTE_WINDOW", 60)
    await enforce_rate_limit(
        limiter_key=f"rate_limit:comment_vote:{user['user_id']}",
        max_requests=max_requests,
        window_seconds=window_seconds,
        detail=f"Too Many Requests: Maximum {max_requests} comment votes per minute allowed.",
    )
    return await run_in_threadpool(
        _vote_comment_sync,
        comment_id.strip(),
        payload.action,
        user,
        repos,
    )


def _delete_comment_sync(
    clean_id: str,
    user: dict,
    repos: RepositoryBundle,
) -> DeleteCommentResponse:
    """Synchronous DB read/access check/delete mutation executed in threadpool."""
    is_privileged = user.get("role") in ("admin", "moderator")

    target = repos.comments.get_by_id(clean_id)
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment '{clean_id}' not found.",
        )
    if not is_privileged and target.get("note_id"):
        require_note_access(target["note_id"], user, repos, metadata_only=True)

    try:
        del_status = repos.comments.delete(clean_id, user["user_id"], is_privileged=is_privileged)
    except PermissionError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You can only delete your own comments.",
        )

    if not del_status:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment '{clean_id}' not found.",
        )

    return DeleteCommentResponse(status=del_status, id=clean_id)


@router.delete("/api/comments/{comment_id}", response_model=DeleteCommentResponse)
async def delete_comment(
    comment_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: validates CSRF, enforces delete rate limit, and deletes/redacts via threadpool."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    await enforce_rate_limit(
        limiter_key=f"rate_limit:comment_delete:{user['user_id']}",
        max_requests=30,
        window_seconds=60,
        detail="Too Many Requests: Maximum 30 comment deletions per minute allowed.",
    )
    return await run_in_threadpool(_delete_comment_sync, comment_id.strip(), user, repos)


def _report_comment_sync(
    clean_id: str,
    raw_reason: str,
    user: dict,
    repos: RepositoryBundle,
) -> ReportCommentResponse:
    """Synchronous DB read/access check/report persistence executed in threadpool."""
    target = repos.comments.get_by_id(clean_id)
    if not target or target.get("status", "published") not in ("published", "reported"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment '{clean_id}' not found.",
        )
    if target.get("note_id"):
        require_note_access(target["note_id"], user, repos, metadata_only=True)

    reason = raw_reason.strip()
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Report reason cannot be empty.",
        )

    try:
        updated, newly_quarantined = repos.comments.report(
            comment_id=clean_id,
            user_id=user["user_id"],
            reason=reason,
            threshold=settings.AUTO_QUARANTINE_REPORT_THRESHOLD,
            window_hours=settings.AUTO_QUARANTINE_WINDOW_HOURS,
        )
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Comment '{clean_id}' not found.",
        )

    if newly_quarantined:
        note_ref = updated.get("note_id", "general")
        quarantine_reason = (
            f"auto_quarantine: reached {settings.AUTO_QUARANTINE_REPORT_THRESHOLD} distinct reports "
            f"within {settings.AUTO_QUARANTINE_WINDOW_HOURS}h"
        )
        repos.comments.add_audit_log(
            action="auto_quarantined",
            comment_id=clean_id,
            moderator_id="system",
            moderator_name="Automated Moderation",
            moderator_role="admin",
            note_id=note_ref,
            comment_content=updated.get("content", "")[:150],
            reason=quarantine_reason,
        )
        author_id = updated.get("user_id")
        if author_id not in (None, "", "[deleted]"):
            repos.notifications.create(
                user_id=author_id,
                notif_type="comment_status",
                title="Comment Quarantined",
                message=f"Your comment on '{note_ref}' was automatically quarantined due to multiple community reports.",
                link=f"/read/{note_ref}?commentId={clean_id}#comment-{clean_id}",
            )

    final_status = updated.get("status", "reported")
    return ReportCommentResponse(
        message=(
            "Comment has been automatically quarantined due to community reports."
            if final_status == "quarantined"
            else "Comment has been reported for review."
        ),
        status=final_status,
        id=clean_id,
    )


@router.post("/api/comments/{comment_id}/report", response_model=ReportCommentResponse)
async def report_comment(
    comment_id: str,
    payload: ReportCommentRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Async handler: validates CSRF & DB report via threadpool and enforces report rate limit."""
    await run_in_threadpool(validate_csrf, request, expected_sub=user.get("google_sub_id"))
    max_requests = getattr(settings, "RATE_LIMIT_COMMENT_REPORT_MAX", 10)
    window_seconds = getattr(settings, "RATE_LIMIT_COMMENT_REPORT_WINDOW", 60)
    await enforce_rate_limit(
        limiter_key=f"rate_limit:comment_report:{user['user_id']}",
        max_requests=max_requests,
        window_seconds=window_seconds,
        detail=f"Too Many Requests: Maximum {max_requests} comment reports per minute allowed.",
    )
    return await run_in_threadpool(
        _report_comment_sync,
        comment_id.strip(),
        payload.reason,
        user,
        repos,
    )
