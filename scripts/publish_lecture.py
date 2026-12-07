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
from api.core.content_capability import mint_content_capability
from api.core.database import get_mongo_db
from api.repositories import get_repositories
from api.schemas.note import extract_term_number
from api.storage import (
    BundleValidationError,
    get_content_storage,
    publish_bundle_to_storage,
    verify_built_bundle,
)


def _verify_worker_assets_live(
    note_id: str,
    version: int,
    expected_checksum: str,
    *,
    require_configured: bool = False,
) -> None:
    origin = (settings.CONTENT_ORIGIN or "").rstrip("/")
    secret = (settings.CONTENT_CAPABILITY_SECRET or "").strip()
    if not origin or not secret:
        if require_configured:
            raise BundleValidationError(
                "CONTENT_ORIGIN and CONTENT_CAPABILITY_SECRET are required for live Worker verification."
            )
        return
    if not require_configured and ("127.0.0.1" in origin or "localhost" in origin):
        return
    import requests

    token, _ = mint_content_capability(note_id, version, ttl_seconds=120)
    manifest_url = f"{origin}/c/{token}/lectures/{note_id}/versions/{version}/manifest.json"
    res = requests.get(manifest_url, timeout=10)
    if res.status_code != 200:
        raise BundleValidationError(
            f"Worker live verification failed for '{note_id}' v{version}: HTTP {res.status_code} from {origin}."
        )
    remote_manifest = res.json()
    if remote_manifest.get("bundle_checksum") != expected_checksum:
        raise BundleValidationError(
            f"Worker live manifest checksum mismatch for '{note_id}' v{version} "
            f"(expected {expected_checksum}, got {remote_manifest.get('bundle_checksum')})."
        )


def _load_and_verify_published_target(
    clean_id: str,
    version: Optional[int],
    published_dir: Optional[Path],
) -> tuple[int, dict, Path]:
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
    return target_version, manifest, version_dir


def verify_worker_bundle(
    note_id: str,
    version: Optional[int] = None,
    published_dir: Optional[Path] = None,
) -> tuple[int, str]:
    clean_id = note_id.lower().strip()
    target_version, manifest, _ = _load_and_verify_published_target(clean_id, version, published_dir)
    _verify_worker_assets_live(
        clean_id,
        target_version,
        manifest["bundle_checksum"],
        require_configured=True,
    )
    return target_version, manifest["bundle_checksum"]


def rollback_lecture_cli(
    note_id: str,
    version: int,
    *,
    actor: str = "cli-publisher",
    expected_revision: Optional[int] = None,
    reason: Optional[str] = None,
) -> dict:
    clean_id = note_id.lower().strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    repos = get_repositories()
    updated = repos.notes.rollback_html_package_version(
        clean_id,
        int(version),
        actor=actor,
        now_iso=now_iso,
        expected_revision=expected_revision,
    )
    repos.comments.add_audit_log(
        action="lecture_version_rollback",
        comment_id=f"lecture:{clean_id}:v{version}",
        moderator_id=actor,
        moderator_name=actor,
        moderator_role="publisher",
        note_id=clean_id,
        reason=reason or f"Compensating CAS rollback to immutable version {version}",
    )
    return updated


def publish_lecture(
    note_id: str,
    version: Optional[int] = None,
    actor: str = "cli-publisher",
    published_dir: Optional[Path] = None,
    verify_live_worker: bool = False,
    json_out: Optional[Path] = None,
) -> dict:
    clean_id = note_id.lower().strip()
    target_version, manifest, version_dir = _load_and_verify_published_target(
        clean_id, version, published_dir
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

    else:
        if verify_live_worker:
            _verify_worker_assets_live(clean_id, target_version, manifest["bundle_checksum"])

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
    previous_version = existing_pkg.get("current_version")
    previous_revision = existing_pkg.get("revision")
    term_label = manifest.get("term") or existing.get("term") or "Term 5"
    try:
        saved = repos.notes.publish_html_package_version(
            clean_id,
            term=term_label,
            term_number=extract_term_number(term_label),
            subject_code=manifest.get("subject_code") or existing.get("subject_code") or "CS",
            topic_title=manifest.get("title") or existing.get("topic_title") or clean_id,
            version_entry=new_version_entry,
            now_iso=now_iso,
            actor=actor,
        )
    except ValueError as exc:
        raise BundleValidationError(str(exc)) from exc

    try:
        repos.comments.add_audit_log(
            action="lecture_version_publish",
            comment_id=f"lecture:{clean_id}:v{target_version}",
            moderator_id=actor,
            moderator_name=actor,
            moderator_role="publisher",
            note_id=clean_id,
            reason=f"Activated HTML lecture v{target_version} (checksum={manifest['bundle_checksum'][:12]}, backend={backend})",
        )
    except Exception:
        pass

    if json_out is not None:
        saved_pkg = saved.get("html_package") or {}
        summary = {
            "note_id": clean_id,
            "version": int(saved_pkg.get("current_version", target_version)),
            "bundle_checksum": saved_pkg.get("content_checksum", manifest["bundle_checksum"]),
            "previous_version": int(previous_version) if previous_version is not None else None,
            "previous_revision": int(previous_revision) if previous_revision is not None else None,
            "activated_revision": int(saved_pkg.get("revision", 1)),
            "activated_at": now_iso,
            "actor": actor,
        }
        out_path = Path(json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description="Register/activate a released HTML lecture version.")
    parser.add_argument("--id", required=True, help="Lecture note_id (e.g. cn-t5-l06)")
    parser.add_argument("--version", type=int, default=None, help="Version number to activate (defaults to latest in content/published/index.json)")
    parser.add_argument("--actor", default="cli-publisher", help="Publisher identifier")
    parser.add_argument("--published-dir", default=None, help="Override path to published bundles directory")
    parser.add_argument("--skip-live-check", action="store_true", help="Skip live Worker manifest checksum verification in worker_assets mode")
    parser.add_argument("--verify-worker-only", action="store_true", help="Verify published bundle and live Worker manifest checksum without mutating MongoDB")
    parser.add_argument("--json-out", default=None, help="Write structured activation metadata JSON to this path")
    parser.add_argument("--rollback-to", type=int, default=None, help="Perform a CAS-guarded rollback to the specified immutable version")
    parser.add_argument("--expected-revision", type=int, default=None, help="Expected html_package.revision for CAS-guarded rollback")
    parser.add_argument("--reason", default="", help="Audit reason for rollback")
    args = parser.parse_args()

    pub_dir = Path(args.published_dir) if args.published_dir else None
    try:
        if args.verify_worker_only:
            ver, chk = verify_worker_bundle(args.id, version=args.version, published_dir=pub_dir)
            print(f"Verified live Worker manifest for '{args.id.lower().strip()}' v{ver} (checksum={chk})")
            return 0

        get_mongo_db()
        if args.rollback_to is not None:
            rb = rollback_lecture_cli(
                args.id,
                args.rollback_to,
                actor=args.actor,
                expected_revision=args.expected_revision,
                reason=args.reason or None,
            )
            pkg = rb["html_package"]
            print(
                f"Rolled back '{rb['note_id']}' to version {pkg['current_version']} "
                f"(revision={pkg.get('revision')}, checksum={pkg['content_checksum']})"
            )
            return 0

        result = publish_lecture(
            args.id,
            version=args.version,
            actor=args.actor,
            published_dir=pub_dir,
            verify_live_worker=not args.skip_live_check,
            json_out=Path(args.json_out) if args.json_out else None,
        )
    except (BundleValidationError, FileNotFoundError, KeyError, LookupError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    pkg = result["html_package"]
    print(
        f"Activated '{result['note_id']}' version {pkg['current_version']} "
        f"(revision={pkg.get('revision')}, checksum={pkg['content_checksum']}, backend={settings.LECTURE_STORAGE_BACKEND})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
