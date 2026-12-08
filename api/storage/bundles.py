"""Bundle validation and immutable version publishing helpers."""

from __future__ import annotations

import hashlib
import json
import mimetypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from api.storage.base import ContentStorageAdapter, StorageSecurityError, sanitize_storage_key


class BundleValidationError(ValueError):
    """Raised when a built lecture bundle fails manifest or integrity verification."""


def _resolve_contained_file(root_dir: Path, rel_path: str) -> Path:
    """
    Validates `rel_path` lexically, rejects symlinks inside `root_dir`, and enforces
    post-resolution containment inside `root_dir.resolve()`.
    """
    try:
        clean_rel = sanitize_storage_key(rel_path)
    except StorageSecurityError as exc:
        raise BundleValidationError(str(exc)) from exc

    root_resolved = root_dir.resolve()
    cursor = root_dir
    for part in clean_rel.split("/"):
        cursor = cursor / part
        if cursor.is_symlink():
            raise BundleValidationError(f"Symlink rejected in lecture bundle: {clean_rel}")

    target = (root_resolved / clean_rel).resolve()
    if target == root_resolved or not target.is_relative_to(root_resolved):
        raise BundleValidationError(f"Path escapes bundle root: {clean_rel}")
    return target


def _guess_content_type(rel_path: str) -> str:
    ext = Path(rel_path).suffix.lower()
    overrides = {
        ".html": "text/html; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
    }
    if ext in overrides:
        return overrides[ext]
    guessed, _ = mimetypes.guess_type(rel_path)
    return guessed or "application/octet-stream"


def verify_built_bundle(dist_dir: Path, expected_note_id: str) -> Dict[str, Any]:
    """Verifies manifest.json, file integrity, and overall bundle checksum."""
    manifest_path = _resolve_contained_file(dist_dir, "manifest.json")
    if not manifest_path.is_file():
        raise BundleValidationError(f"Missing manifest.json in {dist_dir}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise BundleValidationError(f"Invalid manifest.json: {exc}") from exc

    if manifest.get("note_id") != expected_note_id:
        raise BundleValidationError(
            f"Manifest note_id {manifest.get('note_id')!r} does not match {expected_note_id!r}."
        )

    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise BundleValidationError("Manifest contains no files.")

    has_index = False
    bundle_hasher = hashlib.sha256()
    for entry in files:
        raw_rel = str(entry.get("path", ""))
        file_path = _resolve_contained_file(dist_dir, raw_rel)
        rel = sanitize_storage_key(raw_rel)
        if rel == "index.html":
            has_index = True
        if not file_path.is_file():
            raise BundleValidationError(f"Manifest file missing on disk: {rel}")
        data = file_path.read_bytes()
        if len(data) != int(entry.get("bytes", -1)):
            raise BundleValidationError(f"Byte size mismatch for {rel}")
        actual_sha = hashlib.sha256(data).hexdigest()
        if actual_sha != entry.get("sha256"):
            raise BundleValidationError(f"SHA-256 checksum mismatch for {rel}")
        bundle_hasher.update(f"{rel}:{len(data)}:{actual_sha}\n".encode("utf-8"))

    if not has_index:
        raise BundleValidationError("Manifest must include index.html.")

    if bundle_hasher.hexdigest() != manifest.get("bundle_checksum"):
        raise BundleValidationError("Overall bundle_checksum mismatch.")

    return manifest


def publish_bundle_to_storage(
    storage: ContentStorageAdapter,
    note_id: str,
    dist_dir: str | Path,
    version: int,
    created_by: str = "",
) -> Dict[str, Any]:
    """
    Validates a built bundle and uploads it to immutable prefix:
    `lectures/{note_id}/versions/{version}/...`
    """
    if version < 1:
        raise BundleValidationError("Version must be >= 1.")

    dist_path = Path(dist_dir).resolve()
    manifest = verify_built_bundle(dist_path, expected_note_id=note_id)
    storage_prefix = sanitize_storage_key(f"lectures/{note_id}/versions/{version}")
    manifest_key = f"{storage_prefix}/manifest.json"

    if storage.exists(manifest_key):
        raise BundleValidationError(
            f"Immutable version {version} already exists at {storage_prefix}; publish a new version instead."
        )

    for entry in manifest["files"]:
        rel = sanitize_storage_key(entry["path"])
        data = _resolve_contained_file(dist_path, rel).read_bytes()
        storage.put_object(f"{storage_prefix}/{rel}", data, content_type=_guess_content_type(rel))

    manifest_bytes = _resolve_contained_file(dist_path, "manifest.json").read_bytes()
    storage.put_object(manifest_key, manifest_bytes, content_type="application/json; charset=utf-8")

    return {
        "version": version,
        "checksum": manifest["bundle_checksum"],
        "storage_prefix": storage_prefix,
        "entry_file": manifest.get("entry_file", "index.html"),
        "bridge_protocol_version": int(manifest.get("bridge_protocol_version", 1)),
        "status": "published",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": created_by,
    }
