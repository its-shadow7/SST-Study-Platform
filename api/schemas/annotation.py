"""Pydantic schemas for W3C-inspired lecture annotations and personal collections."""

from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

HighlightColor = Literal["yellow", "blue", "green", "pink"]
AnnotationStatus = Literal["anchored", "detached"]
AnnotationSourceType = Literal["html_package", "legacy_json"]


class CreateAnnotationRequest(BaseModel):
    lecture_id: str = Field(..., min_length=1, max_length=80)
    source_type: AnnotationSourceType = Field("html_package")
    section_id: str = Field(..., min_length=1, max_length=120)
    block_id: str = Field(..., min_length=1, max_length=120)
    selected_text: str = Field(..., min_length=1, max_length=2000)
    prefix: str = Field("", max_length=120)
    suffix: str = Field("", max_length=120)
    start_offset: int = Field(0, ge=0)
    end_offset: int = Field(0, ge=0)
    content_version: int = Field(1, ge=1)
    color: HighlightColor = Field("yellow")
    note: str = Field("", max_length=5000)
    tags: List[str] = Field(default_factory=list, max_length=15)
    collection_id: Optional[str] = Field(None, max_length=80)

    @field_validator("selected_text")
    @classmethod
    def validate_selected_text(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("selected_text cannot be empty.")
        return cleaned

    @field_validator("collection_id")
    @classmethod
    def validate_collection_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v: List[str]) -> List[str]:
        cleaned: List[str] = []
        seen = set()
        for raw in v:
            tag = raw.strip().lower()[:32]
            if tag and tag not in seen:
                seen.add(tag)
                cleaned.append(tag)
        return cleaned

    @model_validator(mode="after")
    def validate_offsets(self) -> "CreateAnnotationRequest":
        if self.end_offset < self.start_offset:
            raise ValueError("end_offset must be greater than or equal to start_offset.")
        return self


class UpdateAnnotationRequest(BaseModel):
    color: Optional[HighlightColor] = None
    note: Optional[str] = Field(None, max_length=5000)
    tags: Optional[List[str]] = Field(None, max_length=15)
    collection_id: Optional[str] = Field(None, max_length=80)
    status: Optional[AnnotationStatus] = None

    @field_validator("collection_id")
    @classmethod
    def validate_update_collection_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        cleaned: List[str] = []
        seen = set()
        for raw in v:
            tag = raw.strip().lower()[:32]
            if tag and tag not in seen:
                seen.add(tag)
                cleaned.append(tag)
        return cleaned

    @model_validator(mode="after")
    def validate_non_nullable_updates(self) -> "UpdateAnnotationRequest":
        for field_name in ("color", "note", "tags", "status"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class AnnotationResponse(BaseModel):
    id: str
    user_id: str
    lecture_id: str
    source_type: AnnotationSourceType
    section_id: str
    block_id: str
    selected_text: str
    prefix: str
    suffix: str
    start_offset: int
    end_offset: int
    content_version: int
    color: HighlightColor
    note: str
    tags: List[str]
    collection_id: Optional[str] = None
    status: AnnotationStatus
    created_at: str
    updated_at: str


class AnnotationListResponse(BaseModel):
    items: List[AnnotationResponse]
    total: Optional[int] = None
    limit: int
    offset: int
    has_more: bool
    next_cursor: Optional[str] = None


class CreateCollectionRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    description: str = Field("", max_length=240)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Collection name cannot be empty.")
        return cleaned


class AnnotationCollectionResponse(BaseModel):
    id: str
    user_id: str
    name: str
    description: str
    created_at: str


class AnnotationCollectionListResponse(BaseModel):
    collections: List[AnnotationCollectionResponse]
