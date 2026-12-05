"""
Registers/activates a Git-released HTML lecture version (`content/published/<id>/v<N>`)
in `notes` metadata. For `local` or `s3` backends it also ensures the bundle is uploaded
to storage; for `worker_assets` no upload is performed because bundles ship via `wrangler deploy`.

Usage:
    python scripts/publish_lecture.py --id cn-t5-l06 [--version 1] [--actor cli-publisher]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from api.core.config import settings
from api.core.database import get_mongo_db
from api.repositories import get_repositories
from api.schemas.note import extract_term_number
from api.storage import (
    BundleValidationError,
    get_content_storage,
    publish_bundle_to_storage,
    verify_built_bundle,
)


def publish_lecture(
    note_id: str,
    version: Optional[int] = None,
    actor: str = "cli-publisher",
    published_dir: Optional[Path] = None,
) -> dict:
    clean_id = note_id.lower().strip()
    pub_root = Path(published_dir) if published_dir is not None else (ROOT_DIR / "content" / "published")
    index_path = pub_root / "index.json"
    if not index_path.is_file():
        raise FileNotFoundError(
            f"Missing published index at {index_path}. Run `npm run lecture:release -- --id {clean_id}` first."
        )

    index_data = json.loads(index_path.read_text(encoding="utf-8"))
    entries = (index_data.get("lectures") or {}).get(clean_id) or []
    if not entries:
        raise FileNotFoundError(
            f"Lecture '{clean_id}' is not in {index_path}. Run `npm run lecture:release -- --id {clean_id}` first."
        )

    if version is None:
        target_entry = max(entries, key=lambda e: int(e["version"]))
        target_version = int(target_entry["version"])
    else:
        target_version = int(version)
        target_entry = next((e for e in entries if int(e["version"]) == target_version), None)
        if not target_entry:
            raise FileNotFoundError(
                f"Version {target_version} for '{clean_id}' not found in {index_path}."
            )

    version_dir = pub_root / clean_id / f"v{target_version}"
    manifest = verify_built_bundle(version_dir, expected_note_id=clean_id)
    if manifest.get("bundle_checksum") != target_entry.get("bundle_checksum"):
        raise BundleValidationError(
            f"Checksum mismatch between {version_dir}/manifest.json and {index_path} for '{clean_id}' v{target_version}."
        )

    storage_prefix = f"lectures/{clean_id}/versions/{target_version}"
    backend = settings.LECTURE_STORAGE_BACKEND
    if backend in ("local", "s3"):
        storage = get_content_storage()
        manifest_key = f"{storage_prefix}/manifest.json"
        if storage.exists(manifest_key):
            existing_bytes = storage.get_object(manifest_key)
            existing_manifest = json.loads(existing_bytes.decode("utf-8")) if existing_bytes else {}
            if existing_manifest.get("bundle_checksum") != manifest["bundle_checksum"]:
                raise BundleValidationError(
                    f"Storage manifest checksum conflict at {manifest_key}."
                )
        else:
            publish_bundle_to_storage(
                storage=storage,
                note_id=clean_id,
                dist_dir=version_dir,
                version=target_version,
                created_by=actor,
            )

    now_iso = datetime.now(timezone.utc).isoformat()
    new_version_entry = {
        "version": target_version,
        "checksum": manifest["bundle_checksum"],
        "storage_prefix": storage_prefix,
        "entry_file": manifest.get("entry_file", "index.html"),
        "bridge_protocol_version": int(manifest.get("bridge_protocol_version", 1)),
        "status": "published",
        "created_at": now_iso,
        "created_by": actor,
    }

    repos = get_repositories()
    existing = repos.notes.get_by_id(clean_id) or {}
    existing_pkg = existing.get("html_package") or {}
    existing_versions = list(existing_pkg.get("versions") or [])

    matched = next((v for v in existing_versions if int(v.get("version", -1)) == target_version), None)
    if matched is not None:
        if matched.get("checksum") != manifest["bundle_checksum"]:
            raise BundleValidationError(
                f"Version {target_version} is already registered for '{clean_id}' with a different checksum."
            )
        versions_list = existing_versions
    else:
        versions_list = [*existing_versions, new_version_entry]

    term_label = manifest.get("term") or existing.get("term") or "Term 5"
    updated_doc = dict(existing)
    updated_doc.pop("_id", None)
    updated_doc.update(
        {
            "schema_version": 2,
            "note_id": clean_id,
            "term": term_label,
            "term_number": extract_term_number(term_label),
            "subject_code": manifest.get("subject_code") or existing.get("subject_code") or "CS",
            "topic_title": manifest.get("title") or existing.get("topic_title") or clean_id,
            "tags": existing.get("tags", []),
            "learning_objectives": existing.get("learning_objectives", []),
            "summary": existing.get("summary", ""),
            "key_takeaways": existing.get("key_takeaways", []),
            "sections": existing.get("sections", []),
            "approval_status": existing.get("approval_status", "approved"),
            "content_format": "html_package",
            "html_package": {
                "current_version": target_version,
                "storage_prefix": storage_prefix,
                "entry_file": new_version_entry["entry_file"],
                "content_checksum": manifest["bundle_checksum"],
                "bridge_protocol_version": new_version_entry["bridge_protocol_version"],
                "published_at": now_iso,
                "published_by": actor,
                "versions": versions_list,
            },
            "last_updated": now_iso,
        }
    )

    repos.notes.upsert(clean_id, updated_doc)
    return updated_doc


def main() -> int:
    parser = argparse.ArgumentParser(description="Register/activate a Git-released HTML lecture version.")
    parser.add_argument("--id", required=True, help="Lecture note_id (e.g. cn-t5-l06)")
    parser.add_argument("--version", type=int, default=None, help="Version number to activate (defaults to latest in content/published/index.json)")
    parser.add_argument("--actor", default="cli-publisher", help="Publisher identifier")
    args = parser.parse_args()

    get_mongo_db()
    result = publish_lecture(args.id, version=args.version, actor=args.actor)
    pkg = result["html_package"]
    print(
        f"Activated '{result['note_id']}' version {pkg['current_version']} "
        f"(checksum={pkg['content_checksum']}, backend={settings.LECTURE_STORAGE_BACKEND})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
