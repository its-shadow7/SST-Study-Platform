"""Personal annotation, highlighting, and collection endpoints."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from api.core.dependencies import get_current_student, require_note_access
from api.core.security import validate_csrf
from api.repositories import RepositoryBundle, get_repositories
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
def list_user_annotations(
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
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    items, total = repos.annotations.list_for_user(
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
    )
    return AnnotationListResponse(
        items=[AnnotationResponse(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )


@router.get("/api/notes/{note_id}/annotations", response_model=AnnotationListResponse)
def list_lecture_annotations(
    note_id: str,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    clean_id = note_id.lower().strip()
    require_note_access(clean_id, user, repos, metadata_only=True)
    items, total = repos.annotations.list_for_user(
        user_id=user["user_id"],
        lecture_id=clean_id,
        sort="oldest",
        limit=limit,
        offset=offset,
    )
    return AnnotationListResponse(
        items=[AnnotationResponse(**item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )


@router.post("/api/annotations", response_model=AnnotationResponse, status_code=status.HTTP_201_CREATED)
def create_annotation(
    body: CreateAnnotationRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request, expected_sub=user["google_sub_id"])
    clean_lecture_id = body.lecture_id.lower().strip()
    require_note_access(clean_lecture_id, user, repos, metadata_only=True)

    payload = body.model_dump()
    payload["lecture_id"] = clean_lecture_id
    created = repos.annotations.create(user_id=user["user_id"], payload=payload)
    return AnnotationResponse(**created)


@router.patch("/api/annotations/{annotation_id}", response_model=AnnotationResponse)
def update_annotation(
    annotation_id: str,
    body: UpdateAnnotationRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request, expected_sub=user["google_sub_id"])
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields provided to update.")

    updated = repos.annotations.update(annotation_id=annotation_id, user_id=user["user_id"], updates=updates)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annotation not found.")
    return AnnotationResponse(**updated)


@router.delete("/api/annotations/{annotation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_annotation(
    annotation_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request, expected_sub=user["google_sub_id"])
    deleted = repos.annotations.delete(annotation_id=annotation_id, user_id=user["user_id"])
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
def create_annotation_collection(
    body: CreateCollectionRequest,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request, expected_sub=user["google_sub_id"])
    try:
        col = repos.annotations.create_collection(
            user_id=user["user_id"],
            name=body.name,
            description=body.description,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return AnnotationCollectionResponse(**col)


@router.delete("/api/annotation-collections/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_annotation_collection(
    collection_id: str,
    request: Request,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    validate_csrf(request, expected_sub=user["google_sub_id"])
    deleted = repos.annotations.delete_collection(collection_id=collection_id, user_id=user["user_id"])
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found.")
    return None
