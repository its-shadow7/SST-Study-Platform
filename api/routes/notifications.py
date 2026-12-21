import logging
from fastapi import APIRouter, Depends, HTTPException, Request, status

from api.core.dependencies import get_current_student
from api.core.rate_limiter import check_rate_limit
from api.core.security import validate_csrf
from api.core.timing import measure_sequential_db
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.comment import NotificationItem, NotificationListResponse

logger = logging.getLogger("api.routes.notifications")

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("", response_model=NotificationListResponse)
def get_user_notifications(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): retrieves latest 20 notifications and unread count."""
    with measure_sequential_db("db_note"):
        raw_items, unread_count = repos.notifications.list_for_user(user["user_id"], limit=20)
    return NotificationListResponse(
        notifications=[NotificationItem(**n) for n in raw_items],
        unread_count=unread_count,
    )


@router.patch("/{notif_id}/read")
def mark_notification_as_read(
    notif_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): marks a notification as read."""
    validate_csrf(request, expected_sub=user.get("google_sub_id"))
    check_rate_limit(request, action="notification_read", identifier=user["user_id"], max_requests=60, window_seconds=60)
    clean_id = notif_id.strip()
    if not repos.notifications.mark_read(clean_id, user["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    return {"success": True, "id": clean_id}


@router.post("/mark-all-read")
def mark_all_notifications_read(
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool): marks all user notifications as read."""
    validate_csrf(request, expected_sub=user.get("google_sub_id"))
    check_rate_limit(request, action="notification_read", identifier=user["user_id"], max_requests=60, window_seconds=60)
    count = repos.notifications.mark_all_read(user["user_id"])
    return {"success": True, "marked_count": count}
