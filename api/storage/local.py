"""Local filesystem implementation of ContentStorageAdapter for development and tests."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from api.storage.base import StorageSecurityError, sanitize_storage_key


class LocalFilesystemStorage:
    """Stores immutable lecture bundles inside a configurable local directory."""

    def __init__(self, root_dir: str | Path):
        self._root = Path(root_dir).resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    @property
    def root_dir(self) -> Path:
        return self._root

    def _resolve_key(self, key: str) -> Path:
        clean_key = sanitize_storage_key(key)
        target = (self._root / clean_key).resolve()
        if self._root != target and self._root not in target.parents:
            raise StorageSecurityError(f"Resolved path escapes storage root: {key!r}")
        return target

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        del content_type
        target = self._resolve_key(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def get_object(self, key: str) -> Optional[bytes]:
        target = self._resolve_key(key)
        if not target.is_file():
            return None
        return target.read_bytes()

    def exists(self, key: str) -> bool:
        target = self._resolve_key(key)
        return target.is_file()

    def list_prefix(self, prefix: str) -> List[str]:
        clean_prefix = sanitize_storage_key(prefix.rstrip("/")) if prefix.strip("/") else ""
        base = self._resolve_key(clean_prefix) if clean_prefix else self._root
        if not base.exists():
            return []
        if base.is_file():
            return [clean_prefix]
        keys: List[str] = []
        for path in sorted(base.rglob("*")):
            if path.is_file():
                keys.append(path.relative_to(self._root).as_posix())
        return keys
