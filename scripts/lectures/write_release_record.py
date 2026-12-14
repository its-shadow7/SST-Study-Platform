#!/usr/bin/env python3
"""
Writes the final, non-secret release provenance record after Worker deployment,
MongoDB activation, smoke verification, and any compensating rollback.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Optional


def build_release_record(
    *,
    published_index_path: Path,
    lecture_id: str,
    private_content_repo: Optional[str],
    public_tool_commit: Optional[str],
    release_actor: str,
    release_note: Optional[str],
    build_and_persist_status: str = "succeeded",
    worker_deploy_status: str = "not_run",
    worker_deployment_id: Optional[str] = None,
    activation_status: str = "not_run",
    activation_data: Optional[Dict[str, Any]] = None,
    candidate_version: Optional[int] = None,
    smoke_check_status: str = "not_run",
    rollback_attempted: bool = False,
    rollback_succeeded: bool = False,
    rollback_error: Optional[str] = None,
    failure_reason: Optional[str] = None,
    durable_persistence_status: str = "pending",
    durable_persistence_path: Optional[str] = None,
) -> Dict[str, Any]:
    index_data = (
        json.loads(published_index_path.read_text(encoding="utf-8"))
        if published_index_path.is_file()
        else {}
    )
    entries = (index_data.get("lectures") or {}).get(lecture_id) or []

    entry: Optional[Dict[str, Any]] = None
    resolved_version: Optional[int] = candidate_version

    if activation_data and activation_data.get("version") is not None:
        target_version = int(activation_data["version"])
        entry = next((e for e in entries if int(e.get("version", -1)) == target_version), entries[-1] if entries else None)
        resolved_version = int(entry["version"]) if entry else target_version
    elif build_and_persist_status != "succeeded":
        if not entries and activation_status == "succeeded":
            raise ValueError(f"Lecture '{lecture_id}' not found in {published_index_path}")
        if candidate_version is not None:
            entry = next((e for e in entries if int(e.get("version", -1)) == candidate_version), None)
            resolved_version = candidate_version
        else:
            entry = None
            resolved_version = None
    elif not entries:
        if activation_status == "succeeded" or (worker_deploy_status == "not_run" and activation_status == "not_run" and not failure_reason):
            raise ValueError(f"Lecture '{lecture_id}' not found in {published_index_path}")
        entry = None
        resolved_version = candidate_version
    else:
        if candidate_version is not None:
            entry = next((e for e in entries if int(e.get("version", -1)) == candidate_version), entries[-1])
        else:
            entry = entries[-1]
        resolved_version = int(entry["version"])

    clean_deploy_id = (worker_deployment_id or "").strip() or None
    prev_version = activation_data.get("previous_version") if activation_data else None
    had_html_pkg = bool(activation_data.get("had_html_package")) if activation_data else False
    prev_format = activation_data.get("previous_content_format") if activation_data else None
    note_existed = bool(activation_data.get("note_existed")) if activation_data else False

    if rollback_attempted and rollback_succeeded:
        if had_html_pkg and prev_version is not None:
            final_active_version: Optional[int] = int(prev_version)
            final_content_format: Optional[str] = "html_package"
        else:
            final_active_version = None
            final_content_format = (prev_format or "legacy_json") if note_existed else "legacy_json"
        rollback_mode = "version_rollback" if (had_html_pkg and prev_version is not None) else "first_activation_deactivation"
    elif activation_status == "succeeded" and activation_data:
        final_active_version = int(activation_data["version"])
        final_content_format = "html_package"
        rollback_mode = None
    else:
        final_active_version = int(prev_version) if prev_version is not None else None
        final_content_format = prev_format if activation_data else None
        rollback_mode = None

    return {
        "schema_version": 3,
        "lecture_id": lecture_id,
        "version": resolved_version,
        "intended_version": candidate_version if candidate_version is not None else resolved_version,
        "bundle_checksum": entry["bundle_checksum"] if entry else None,
        "private_content_repo": private_content_repo or (entry.get("source_repo") if entry else None),
        "private_source_commit": entry.get("source_commit") if entry else None,
        "private_source_sha256": entry.get("source_sha256") if entry else None,
        "public_tool_commit": public_tool_commit or (entry.get("tool_commit") if entry else None),
        "built_at": entry.get("released_at") if entry else None,
        "node_version": entry.get("node_version") if entry else None,
        "release_actor": release_actor,
        "release_note": (release_note or "").strip() or None,
        "build_and_persist_status": build_and_persist_status,
        "worker_deployment": {
            "status": worker_deploy_status,
            "deployment_id": clean_deploy_id,
            "id_status": "available" if clean_deploy_id else "unavailable",
        },
        "mongodb_activation": {
            "status": activation_status,
            "activated_version": int(activation_data["version"]) if activation_data and activation_status == "succeeded" else None,
            "activated_at": activation_data.get("activated_at") if activation_data else None,
            "revision": activation_data.get("activated_revision") if activation_data else None,
            "previous_version": prev_version,
        },
        "smoke_check": {
            "status": smoke_check_status,
        },
        "rollback": {
            "attempted": rollback_attempted,
            "succeeded": rollback_succeeded,
            "mode": rollback_mode,
            "error": (rollback_error or "").strip() or None,
        },
        "final_known_active_version": final_active_version,
        "final_known_content_format": final_content_format,
        "failure_reason": (failure_reason or "").strip() or None,
        "durable_persistence": {
            "status": durable_persistence_status,
            "path": (durable_persistence_path or "").strip() or None,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Write final non-secret release record.")
    parser.add_argument("--published-index", required=True)
    parser.add_argument("--lecture-id", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--private-repo", default="")
    parser.add_argument("--public-commit", default="")
    parser.add_argument("--actor", required=True)
    parser.add_argument("--release-note", default="")
    parser.add_argument("--build-persist-status", default="succeeded")
    parser.add_argument("--worker-deploy-status", default="not_run")
    parser.add_argument("--worker-deployment-id", default="")
    parser.add_argument("--activation-status", default="not_run")
    parser.add_argument("--activation-json", default="")
    parser.add_argument("--candidate-version", default="")
    parser.add_argument("--smoke-check-status", default="not_run")
    parser.add_argument("--rollback-attempted", action="store_true")
    parser.add_argument("--rollback-succeeded", action="store_true")
    parser.add_argument("--rollback-error", default="")
    parser.add_argument("--failure-reason", default="")
    parser.add_argument("--durable-persistence-status", default="pending")
    parser.add_argument("--durable-persistence-path", default="")
    args = parser.parse_args()

    activation_data = None
    if args.activation_json and Path(args.activation_json).is_file():
        activation_data = json.loads(Path(args.activation_json).read_text(encoding="utf-8"))

    candidate_version = None
    raw_cand = (args.candidate_version or "").strip()
    if raw_cand:
        candidate_version = int(raw_cand)

    record = build_release_record(
        published_index_path=Path(args.published_index),
        lecture_id=args.lecture_id.strip().lower(),
        private_content_repo=args.private_repo.strip() or None,
        public_tool_commit=args.public_commit.strip() or None,
        release_actor=args.actor.strip(),
        release_note=args.release_note,
        build_and_persist_status=args.build_persist_status,
        worker_deploy_status=args.worker_deploy_status,
        worker_deployment_id=args.worker_deployment_id,
        activation_status=args.activation_status,
        activation_data=activation_data,
        candidate_version=candidate_version,
        smoke_check_status=args.smoke_check_status,
        rollback_attempted=args.rollback_attempted,
        rollback_succeeded=args.rollback_succeeded,
        rollback_error=args.rollback_error,
        failure_reason=args.failure_reason,
        durable_persistence_status=args.durable_persistence_status,
        durable_persistence_path=args.durable_persistence_path,
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote release record to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
