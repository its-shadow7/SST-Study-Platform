import logging
from fastapi import APIRouter, Depends, HTTPException, Request, status

from api.core.dependencies import get_current_student
from api.core.security import validate_csrf
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.comment import NotificationItem, NotificationListResponse

logger = logging.getLogger("api.routes.notifications")

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("", response_model=NotificationListResponse)
async def get_user_notifications(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Retrieves the latest 20 notifications for the authenticated student and unread count."""
    raw_items, unread_count = repos.notifications.list_for_user(user["user_id"], limit=20)
    return NotificationListResponse(
        notifications=[NotificationItem(**n) for n in raw_items],
        unread_count=unread_count,
    )


@router.patch("/{notif_id}/read")
async def mark_notification_as_read(
    notif_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request)
    clean_id = notif_id.strip()
    if not repos.notifications.mark_read(clean_id, user["user_id"]):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    return {"success": True, "id": clean_id}


@router.post("/mark-all-read")
async def mark_all_notifications_read(
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request)
    count = repos.notifications.mark_all_read(user["user_id"])
    return {"success": True, "marked_count": count}
