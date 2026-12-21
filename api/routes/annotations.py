"""Personal annotation, highlighting, and collection endpoints."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool

from api.core.config import settings
from api.core.dependencies import (
    authenticate_and_require_note_access,
    get_current_student,
    require_note_access,
)
from api.core.rate_limiter import enforce_rate_limit
from api.core.security import validate_csrf
from api.core.timing import measure_sequential_db
from api.repositories import RepositoryBundle, get_repositories
from api.repositories.base import QuotaExceededError
from api.schemas.annotation import (
    AnnotationCollectionListResponse,
    AnnotationCollectionResponse,
    AnnotationListResponse,
    AnnotationResponse,
    AnnotationStatus,
    CreateAnnotationRequest,
    CreateCollectionRequest,
    HighlightColor,
    UpdateAnnotationRequest,
)

router = APIRouter(tags=["Annotations"])


@router.get("/api/annotations", response_model=AnnotationListResponse)
async def list_user_annotations(
    q: Optional[str] = Query(None, max_length=120),
    lecture_id: Optional[str] = Query(None, max_length=80),
    color: Optional[HighlightColor] = Query(None),
    tag: Optional[str] = Query(None, max_length=32),
    collection_id: Optional[str] = Query(None, max_length=80),
    ann_status: Optional[AnnotationStatus] = Query(None, alias="status"),
    has_note: Optional[bool] = Query(None),
    sort: Literal["newest", "oldest"] = Query("newest"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    cursor: Optional[str] = Query(None, max_length=512),
    include_total: Optional[bool] = Query(None),
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    if q and q.strip():
        await enforce_rate_limit(
            limiter_key=f"rate_limit:annotation_search:{user['user_id']}",
            max_requests=20,
            window_seconds=60,
            detail="Too many annotation search requests. Please slow down.",
        )
    else:
        await enforce_rate_limit(
            limiter_key=f"rate_limit:annotation_list:{user['user_id']}",
            max_requests=60,
            window_seconds=60,
            detail="Too many annotation requests. Please slow down.",
        )
    try:
        items, total, next_cursor, has_more = await run_in_threadpool(
            lambda: repos.annotations.list_for_user_cursor(
                user_id=user["user_id"],
                lecture_id=lecture_id.lower().strip() if lecture_id else None,
                q=q,
                color=color,
                tag=tag,
                collection_id=collection_id,
                status=ann_status,
                has_note=has_note,
                sort=sort,
                limit=limit,
                offset=offset,
                cursor=cursor,
                include_total=include_total,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AnnotationListResponse(
        items=[AnnotationResponse(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
        has_more=has_more,
        next_cursor=next_cursor,
    )


@router.get("/api/notes/{note_id}/annotations", response_model=AnnotationListResponse)
def list_lecture_annotations(
    note_id: str,
    request: Request,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    cursor: Optional[str] = Query(None, max_length=512),
    include_total: Optional[bool] = Query(None),
    repos: RepositoryBundle = Depends(get_repositories),
):
    clean_id = note_id.lower().strip()
    user, _ = authenticate_and_require_note_access(request, clean_id, repos, metadata_only=True)
    try:
        with measure_sequential_db("db_note"):
            items, total, next_cursor, has_more = repos.annotations.list_for_user_cursor(
                user_id=user["user_id"],
                lecture_id=clean_id,
                sort="oldest",
                limit=limit,
                offset=offset,
                cursor=cursor,
                include_total=include_total,
            )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AnnotationListResponse(
        items=[AnnotationResponse(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
        has_more=has_more,
        next_cursor=next_cursor,
    )


@router.post("/api/annotations", response_model=AnnotationResponse, status_code=status.HTTP_201_CREATED)
async def create_annotation(
    body: CreateAnnotationRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    await run_in_threadpool(validate_csrf, request, expected_sub=user["google_sub_id"])
    await enforce_rate_limit(
        limiter_key=f"rate_limit:annotation_write:{user['user_id']}",
        max_requests=settings.RATE_LIMIT_ANNOTATION_WRITE_MAX,
        window_seconds=settings.RATE_LIMIT_ANNOTATION_WRITE_WINDOW,
        detail="Too many annotation changes. Please slow down.",
    )
    clean_lecture_id = body.lecture_id.lower().strip()
    await run_in_threadpool(require_note_access, clean_lecture_id, user, repos, metadata_only=True)

    payload = body.model_dump()
    payload["lecture_id"] = clean_lecture_id
    try:
        created = await run_in_threadpool(
            lambda: repos.annotations.create(
                user_id=user["user_id"],
                payload=payload,
                max_per_user=settings.MAX_ANNOTATIONS_PER_USER,
                max_per_lecture=settings.MAX_ANNOTATIONS_PER_LECTURE,
            )
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found.") from exc
    except QuotaExceededError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return AnnotationResponse(**created)


@router.patch("/api/annotations/{annotation_id}", response_model=AnnotationResponse)
async def update_annotation(
    annotation_id: str,
    body: UpdateAnnotationRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    await run_in_threadpool(validate_csrf, request, expected_sub=user["google_sub_id"])
    await enforce_rate_limit(
        limiter_key=f"rate_limit:annotation_write:{user['user_id']}",
        max_requests=settings.RATE_LIMIT_ANNOTATION_WRITE_MAX,
        window_seconds=settings.RATE_LIMIT_ANNOTATION_WRITE_WINDOW,
        detail="Too many annotation changes. Please slow down.",
    )
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields provided to update.")

    try:
        updated = await run_in_threadpool(
            repos.annotations.update,
            annotation_id=annotation_id,
            user_id=user["user_id"],
            updates=updates,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found.") from exc
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annotation not found.")
    return AnnotationResponse(**updated)


@router.delete("/api/annotations/{annotation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_annotation(
    annotation_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    await run_in_threadpool(validate_csrf, request, expected_sub=user["google_sub_id"])
    await enforce_rate_limit(
        limiter_key=f"rate_limit:annotation_write:{user['user_id']}",
        max_requests=settings.RATE_LIMIT_ANNOTATION_WRITE_MAX,
        window_seconds=settings.RATE_LIMIT_ANNOTATION_WRITE_WINDOW,
        detail="Too many annotation changes. Please slow down.",
    )
    deleted = await run_in_threadpool(repos.annotations.delete, annotation_id=annotation_id, user_id=user["user_id"])
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annotation not found.")
    return None


@router.get("/api/annotation-collections", response_model=AnnotationCollectionListResponse)
def list_annotation_collections(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    cols = repos.annotations.list_collections(user["user_id"])
    return AnnotationCollectionListResponse(
        collections=[AnnotationCollectionResponse(**c) for c in cols]
    )


@router.post(
    "/api/annotation-collections",
    response_model=AnnotationCollectionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_annotation_collection(
    body: CreateCollectionRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    await run_in_threadpool(validate_csrf, request, expected_sub=user["google_sub_id"])
    await enforce_rate_limit(
        limiter_key=f"rate_limit:annotation_collection_write:{user['user_id']}",
        max_requests=settings.RATE_LIMIT_COLLECTION_WRITE_MAX,
        window_seconds=settings.RATE_LIMIT_COLLECTION_WRITE_WINDOW,
        detail="Too many collection changes. Please slow down.",
    )
    try:
        col = await run_in_threadpool(
            lambda: repos.annotations.create_collection(
                user_id=user["user_id"],
                name=body.name,
                description=body.description,
                max_collections=settings.MAX_ANNOTATION_COLLECTIONS_PER_USER,
            )
        )
    except QuotaExceededError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return AnnotationCollectionResponse(**col)


@router.delete("/api/annotation-collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_annotation_collection(
    collection_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    await run_in_threadpool(validate_csrf, request, expected_sub=user["google_sub_id"])
    await enforce_rate_limit(
        limiter_key=f"rate_limit:annotation_collection_write:{user['user_id']}",
        max_requests=settings.RATE_LIMIT_COLLECTION_WRITE_MAX,
        window_seconds=settings.RATE_LIMIT_COLLECTION_WRITE_WINDOW,
        detail="Too many collection changes. Please slow down.",
    )
    deleted = await run_in_threadpool(
        repos.annotations.delete_collection, collection_id=collection_id, user_id=user["user_id"]
    )
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found.")
    return None
