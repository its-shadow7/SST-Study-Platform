"""Storage adapter protocol and path-safety primitives for versioned lecture bundles."""

from __future__ import annotations

import posixpath
from typing import List, Optional, Protocol


class StorageSecurityError(ValueError):
    """Raised when a storage key violates path containment or normalization rules."""


def sanitize_storage_key(raw_key: str) -> str:
    """
    Validates and normalizes a relative POSIX object key.
    Rejects traversal (`..`), backslashes, leading slashes, null bytes, and empty segments.
    """
    if not isinstance(raw_key, str) or not raw_key:
        raise StorageSecurityError("Storage key must be a non-empty string.")
    if "\x00" in raw_key or "\\" in raw_key:
        raise StorageSecurityError("Storage key contains illegal characters.")
    if raw_key.startswith("/"):
        raise StorageSecurityError("Storage key must be relative.")
    if any(ord(ch) < 32 for ch in raw_key):
        raise StorageSecurityError("Storage key contains control characters.")

    parts = raw_key.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise StorageSecurityError(f"Unsafe storage key segment in {raw_key!r}.")

    normalized = posixpath.normpath(raw_key)
    if normalized.startswith("..") or normalized.startswith("/"):
        raise StorageSecurityError(f"Path traversal detected in {raw_key!r}.")
    return normalized


class ContentStorageAdapter(Protocol):
    """Backend-agnostic storage contract for immutable lecture version artifacts."""

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        ...

    def get_object(self, key: str) -> Optional[bytes]:
        ...

    def exists(self, key: str) -> bool:
        ...

    def list_prefix(self, prefix: str) -> List[str]:
        ...
