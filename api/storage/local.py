"""Local filesystem implementation of ContentStorageAdapter for development and tests."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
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
        cursor = self._root
        for part in clean_key.split("/"):
            cursor = cursor / part
            if cursor.is_symlink():
                raise StorageSecurityError(f"Symlink rejected in storage key: {key!r}")
        target = (self._root / clean_key).resolve()
        if self._root != target and self._root not in target.parents:
            raise StorageSecurityError(f"Resolved path escapes storage root: {key!r}")
        return target

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        del content_type
        target = self._resolve_key(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(target.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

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
        if base.is_symlink():
            raise StorageSecurityError(f"Symlink rejected in storage prefix: {prefix!r}")
        if not base.exists():
            return []
        if base.is_file():
            return [clean_prefix]
        keys: List[str] = []
        for path in sorted(base.rglob("*")):
            if path.is_symlink():
                raise StorageSecurityError(f"Symlink rejected in storage prefix: {prefix!r}")
            if path.name.startswith(".tmp_"):
                continue
            if path.is_file():
                resolved = path.resolve()
                if not resolved.is_relative_to(self._root):
                    raise StorageSecurityError(f"Resolved path escapes storage root: {path!r}")
                keys.append(path.relative_to(self._root).as_posix())
        return keys
