from datetime import datetime, timezone
from typing import Any, Optional, List, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from api.schemas.auth import sanitize_stored_avatar_url

class CreateCommentRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=1000, description="Comment body (max 1000 characters)")
    parent_id: Optional[str] = Field(None, description="Optional parent comment ID for threaded replies")

class VoteCommentRequest(BaseModel):
    action: Literal["upvote", "downvote"] = Field(..., description="Vote action: upvote or downvote")

class VoteCommentResponse(BaseModel):
    id: str
    score: int
    user_vote: Optional[str] = Field(None, description="'upvote', 'downvote', or None if unvoted")

class CommentDocument(BaseModel):
    id: str = Field(..., description="Stringified MongoDB ObjectId")
    note_id: str = Field(..., description="Identifier of the lecture note")
    user_id: str = Field(..., description="Stringified user ID mapping to Users collection _id")
    content: str = Field(..., max_length=1000, description="Sanitized comment content")
    parent_id: Optional[str] = Field(None, description="Parent comment ID for threaded replies")
    score: int = Field(0, description="Aggregate vote score (upvotes minus downvotes)")
    upvoted_by: List[str] = Field(default_factory=list, description="List of user IDs who upvoted")
    downvoted_by: List[str] = Field(default_factory=list, description="List of user IDs who downvoted")
    status: Literal["published", "quarantined", "reported", "deleted"] = Field("published", description="Moderation status")
    moderation_reasons: List[str] = Field(default_factory=list, description="OpenAI flags or user report reasons")
    reported_by: List[str] = Field(default_factory=list, description="User IDs who reported this comment")
    report_history: List[dict] = Field(default_factory=list, description="Timestamped report events for audit and velocity quarantine")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    updated_at: str = Field(..., description="ISO 8601 update timestamp")
    username: Optional[str] = Field(None, description="Author's public handle joined from Users")
    avatar_url: Optional[str] = Field(None, description="Author's avatar URL joined from Users")
    author_role: Optional[Literal["student", "moderator", "admin"]] = Field("student", description="Author's role joined from Users")

    @field_validator("avatar_url", mode="before")
    @classmethod
    def _safe_avatar_url(cls, value: Any) -> Optional[str]:
        return sanitize_stored_avatar_url(value)


class PublicCommentResponse(BaseModel):
    """Student-facing comment response omitting voter lists, reporters, and moderation reasons."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(..., description="Stringified MongoDB ObjectId")
    note_id: str = Field(..., description="Identifier of the lecture note")
    user_id: str = Field(..., description="Stringified author ID for ownership controls")
    content: str = Field(..., max_length=1000, description="Sanitized comment content")
    parent_id: Optional[str] = Field(None, description="Parent comment ID for threaded replies")
    score: int = Field(0, description="Aggregate vote score (upvotes minus downvotes)")
    user_vote: Optional[Literal["upvote", "downvote"]] = Field(
        None, description="Current viewer's vote ('upvote', 'downvote', or None)"
    )
    status: Literal["published", "quarantined", "reported", "deleted"] = Field(
        "published", description="Public comment lifecycle status"
    )
    reply_count: int = Field(0, description="Direct replies count under this comment")
    has_more_replies: bool = Field(
        False, description="True if more replies exist beyond the preview slice"
    )
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    updated_at: str = Field(..., description="ISO 8601 update timestamp")
    username: Optional[str] = Field(None, description="Author's public handle joined from Users")
    avatar_url: Optional[str] = Field(None, description="Author's avatar URL joined from Users")
    author_role: Optional[Literal["student", "moderator", "admin"]] = Field(
        "student", description="Author's role joined from Users"
    )

    @field_validator("avatar_url", mode="before")
    @classmethod
    def _safe_avatar_url(cls, value: Any) -> Optional[str]:
        return sanitize_stored_avatar_url(value)


class ModerationCommentResponse(CommentDocument):
    """Moderator/admin-only comment schema retaining internal vote, report, and moderation metadata."""


def compute_viewer_vote(
    doc: dict, viewer_user_id: Optional[str]
) -> Optional[Literal["upvote", "downvote"]]:
    """Resolves the active viewer's vote state from stored voter lists."""
    if not viewer_user_id:
        return None
    if viewer_user_id in (doc.get("upvoted_by") or []):
        return "upvote"
    if viewer_user_id in (doc.get("downvoted_by") or []):
        return "downvote"
    return None


def to_public_comment(doc: dict, viewer_user_id: Optional[str]) -> PublicCommentResponse:
    """Projects an internal comment document into a student-safe PublicCommentResponse."""
    safe = {
        k: v
        for k, v in doc.items()
        if k
        not in (
            "upvoted_by",
            "downvoted_by",
            "reported_by",
            "report_history",
            "moderation_reasons",
        )
    }
    safe["user_vote"] = compute_viewer_vote(doc, viewer_user_id)
    return PublicCommentResponse(**safe)


class CommentListResponse(BaseModel):
    comments: List[PublicCommentResponse]
    total: int
    next_cursor: Optional[str] = None
    has_more: bool = False

class DeleteCommentResponse(BaseModel):
    status: str
    id: str

class ReportCommentRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=500, description="Reason for reporting this comment")

class ReportCommentResponse(BaseModel):
    message: str
    status: str
    id: str

class ResolveModerationRequest(BaseModel):
    action: Literal["approve", "delete"] = Field(..., description="Action to take: approve or delete")

class ResolveModerationResponse(BaseModel):
    message: str
    status: str
    id: str

class ModerationQueueResponse(BaseModel):
    queue: List[ModerationCommentResponse]
    total: int
    next_cursor: Optional[str] = None
    has_more: bool = False

class ModerationAuditLogItem(BaseModel):
    id: str = Field(..., description="Audit log ID")
    action: Literal[
        "approved",
        "deleted",
        "auto_quarantined",
        "quarantined",
        "created_note",
        "updated_note",
        "deleted_note",
        "lecture_version_publish",
        "lecture_version_rollback",
    ] = Field(..., description="Action performed")
    comment_id: str = Field(..., description="Target comment ID")
    note_id: Optional[str] = Field(None, description="Course note ID")
    comment_content: Optional[str] = Field(None, description="Snippet of comment content")
    moderator_id: str = Field(..., description="User ID of moderator or 'system'")
    moderator_name: str = Field(..., description="Name or handle of moderator")
    moderator_role: str = Field(..., description="Role of moderator")
    reason: Optional[str] = Field(None, description="Resolution or auto-quarantine reason")
    created_at: str = Field(..., description="ISO timestamp")

class ModerationAuditLogResponse(BaseModel):
    logs: List[ModerationAuditLogItem]
    total: int
    next_cursor: Optional[str] = None
    has_more: bool = False

class NotificationItem(BaseModel):
    id: str = Field(..., description="Notification ID")
    user_id: str = Field(..., description="Recipient user ID")
    type: Literal["reply", "report_resolved", "comment_status", "system"] = Field(..., description="Notification category")
    title: str = Field(..., description="Short notification title")
    message: str = Field(..., description="Notification body")
    link: Optional[str] = Field(None, description="Target note URL or link")
    read: bool = Field(False, description="Read status")
    created_at: str = Field(..., description="ISO timestamp")

class NotificationListResponse(BaseModel):
    notifications: List[NotificationItem]
    unread_count: int
