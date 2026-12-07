#!/usr/bin/env python3
"""
Writes the final, non-secret release provenance record after Worker deployment
and MongoDB activation (keeping post-deploy IDs separate from embedded bundle files).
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
    worker_deployment_id: Optional[str],
    activation_data: Optional[Dict[str, Any]],
    rollback_performed: bool = False,
) -> Dict[str, Any]:
    index_data = json.loads(published_index_path.read_text(encoding="utf-8"))
    entries = (index_data.get("lectures") or {}).get(lecture_id) or []
    if not entries:
        raise ValueError(f"Lecture '{lecture_id}' not found in {published_index_path}")

    target_version = (
        int(activation_data["version"])
        if activation_data and activation_data.get("version") is not None
        else int(entries[-1]["version"])
    )
    entry = next((e for e in entries if int(e.get("version", -1)) == target_version), entries[-1])

    return {
        "schema_version": 2,
        "lecture_id": lecture_id,
        "version": int(entry["version"]),
        "bundle_checksum": entry["bundle_checksum"],
        "private_content_repo": private_content_repo or entry.get("source_repo"),
        "private_source_commit": entry.get("source_commit"),
        "private_source_sha256": entry.get("source_sha256"),
        "public_tool_commit": public_tool_commit or entry.get("tool_commit"),
        "built_at": entry.get("released_at"),
        "node_version": entry.get("node_version"),
        "release_actor": release_actor,
        "release_note": (release_note or "").strip() or None,
        "worker_deployment_id": (worker_deployment_id or "").strip() or None,
        "mongodb_activation": {
            "status": (
                "rolled_back"
                if rollback_performed
                else ("activated" if activation_data else "not_run")
            ),
            "activated_at": activation_data.get("activated_at") if activation_data else None,
            "revision": activation_data.get("activated_revision") if activation_data else None,
            "previous_version": activation_data.get("previous_version") if activation_data else None,
            "rollback_performed": rollback_performed,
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
    parser.add_argument("--worker-deployment-id", default="")
    parser.add_argument("--activation-json", default="")
    parser.add_argument("--rollback-performed", action="store_true")
    args = parser.parse_args()

    activation_data = None
    if args.activation_json and Path(args.activation_json).is_file():
        activation_data = json.loads(Path(args.activation_json).read_text(encoding="utf-8"))

    record = build_release_record(
        published_index_path=Path(args.published_index),
        lecture_id=args.lecture_id.strip().lower(),
        private_content_repo=args.private_repo.strip() or None,
        public_tool_commit=args.public_commit.strip() or None,
        release_actor=args.actor.strip(),
        release_note=args.release_note,
        worker_deployment_id=args.worker_deployment_id,
        activation_data=activation_data,
        rollback_performed=args.rollback_performed,
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote release record to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
