"""Lecture bundle storage factory and helpers."""

from __future__ import annotations

from api.core.config import settings
from api.storage.base import ContentStorageAdapter, StorageSecurityError, sanitize_storage_key
from api.storage.bundles import BundleValidationError, publish_bundle_to_storage, verify_built_bundle
from api.storage.local import LocalFilesystemStorage
from api.storage.s3 import S3CompatibleStorage


def get_content_storage() -> ContentStorageAdapter:
    """Returns the configured ContentStorageAdapter (local filesystem, worker_assets mirror, or optional S3/R2)."""
    if settings.LECTURE_STORAGE_BACKEND == "s3":
        return S3CompatibleStorage(
            endpoint_url=settings.LECTURE_S3_ENDPOINT,
            bucket=settings.LECTURE_S3_BUCKET,
            access_key_id=settings.LECTURE_S3_ACCESS_KEY_ID,
            secret_access_key=settings.LECTURE_S3_SECRET_ACCESS_KEY,
            region=settings.LECTURE_S3_REGION,
        )
    if settings.LECTURE_STORAGE_BACKEND == "worker_assets":
        return LocalFilesystemStorage(settings.LECTURE_WORKER_ASSETS_DIR)
    return LocalFilesystemStorage(settings.LECTURE_STORAGE_LOCAL_DIR)


__all__ = [
    "BundleValidationError",
    "ContentStorageAdapter",
    "LocalFilesystemStorage",
    "S3CompatibleStorage",
    "StorageSecurityError",
    "get_content_storage",
    "publish_bundle_to_storage",
    "sanitize_storage_key",
    "verify_built_bundle",
]
