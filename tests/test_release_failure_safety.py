"""
Regression tests for Phase 3 release failure boundaries and CAS compensating rollback:
- Worker live verification fails closed when misconfigured, unavailable, or checksum-mismatched.
- Post-activation failure triggers CAS-guarded rollback to previous version with audit log.
- Concurrent publish advancing revision blocks compensating rollback instead of overwriting.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.core.database import in_memory_store
from api.repositories import get_repositories
from api.storage import BundleValidationError
from scripts import publish_lecture as pub_mod

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_JS = REPO_ROOT / "scripts" / "lectures" / "cli.mjs"


def _build_and_release_temp(tmp_path: Path, lecture_id: str, suffix: str = "") -> Path:
    lectures_dir = tmp_path / "lectures"
    published_dir = tmp_path / "published"
    if not (lectures_dir / lecture_id).exists():
        res = subprocess.run(
            [
                "node",
                str(CLI_JS),
                "new",
                "--id",
                lecture_id,
                "--template",
                "basic",
                "--title",
                "Failure Safety Test",
                "--subject",
                "CS",
                "--term",
                "Term 5",
                "--lectures-dir",
                str(lectures_dir),
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, res.stderr

    if suffix:
        main_ts = lectures_dir / lecture_id / "src" / "main.ts"
        main_ts.write_text(main_ts.read_text(encoding="utf-8") + f"\nconsole.log({suffix!r});\n", encoding="utf-8")

    for cmd in ("validate", "build"):
        r = subprocess.run(
            ["node", str(CLI_JS), cmd, "--id", lecture_id, "--lectures-dir", str(lectures_dir)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr

    r_rel = subprocess.run(
        [
            "node",
            str(CLI_JS),
            "release",
            "--id",
            lecture_id,
            "--lectures-dir",
            str(lectures_dir),
            "--published-dir",
            str(published_dir),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert r_rel.returncode == 0, r_rel.stderr
    return published_dir


def test_verify_worker_only_fails_closed_on_missing_or_mismatched_worker(tmp_path: Path, monkeypatch):
    lecture_id = "fail-safe-l01"
    pub_dir = _build_and_release_temp(tmp_path, lecture_id)

    monkeypatch.setattr(pub_mod.settings, "CONTENT_ORIGIN", "")
    monkeypatch.setattr(pub_mod.settings, "CONTENT_CAPABILITY_SECRET", "")
    with pytest.raises(BundleValidationError, match="CONTENT_ORIGIN"):
        pub_mod.verify_worker_bundle(lecture_id, published_dir=pub_dir)

    monkeypatch.setattr(pub_mod.settings, "CONTENT_ORIGIN", "https://content.example.workers.dev")
    monkeypatch.setattr(pub_mod.settings, "CONTENT_CAPABILITY_SECRET", "s" * 64)

    import requests

    monkeypatch.setattr(
        requests,
        "get",
        lambda url, timeout=10: SimpleNamespace(status_code=200, json=lambda: {"bundle_checksum": "wrong"}),
    )
    with pytest.raises(BundleValidationError, match="checksum mismatch"):
        pub_mod.verify_worker_bundle(lecture_id, published_dir=pub_dir)


def test_post_activation_compensating_cas_rollback_and_concurrency_guard(tmp_path: Path, monkeypatch):
    lecture_id = "fail-safe-l02"
    try:
        monkeypatch.setattr(pub_mod.settings, "LECTURE_STORAGE_BACKEND", "worker_assets")
        monkeypatch.setattr(pub_mod.settings, "CONTENT_ORIGIN", "http://127.0.0.1:8001")
        monkeypatch.setattr(pub_mod.settings, "CONTENT_CAPABILITY_SECRET", "s" * 64)

        pub_dir = _build_and_release_temp(tmp_path, lecture_id)
        v1_doc = pub_mod.publish_lecture(
            lecture_id,
            version=1,
            actor="ci-bot",
            published_dir=pub_dir,
            verify_live_worker=False,
        )
        v1_chk = v1_doc["html_package"]["content_checksum"]

        # Publish v2 and capture activation JSON
        _build_and_release_temp(tmp_path, lecture_id, suffix="v2")
        act_json_path = tmp_path / "activation.json"
        v2_doc = pub_mod.publish_lecture(
            lecture_id,
            version=2,
            actor="ci-bot",
            published_dir=pub_dir,
            verify_live_worker=False,
            json_out=act_json_path,
        )
        act_meta = json.loads(act_json_path.read_text(encoding="utf-8"))
        assert act_meta["previous_version"] == 1
        assert act_meta["version"] == 2
        assert act_meta["activated_revision"] == v2_doc["html_package"]["revision"]

        # Simulate post-activation smoke failure -> compensating CAS rollback succeeds
        rolled = pub_mod.rollback_lecture_cli(
            lecture_id,
            act_meta["previous_version"],
            actor="ci-bot",
            expected_revision=act_meta["activated_revision"],
            reason="Post-activation smoke failure",
        )
        assert rolled["html_package"]["current_version"] == 1
        assert rolled["html_package"]["content_checksum"] == v1_chk

        repos = get_repositories()
        logs = repos.comments.list_audit_logs(limit=10)
        assert any(
            log.get("action") == "lecture_version_rollback" and log.get("note_id") == lecture_id
            for log in logs
        )

        # If a concurrent publish changed revision, compensating rollback using stale revision must fail
        with pytest.raises(RuntimeError, match="Concurrent modification detected"):
            pub_mod.rollback_lecture_cli(
                lecture_id,
                2,
                actor="ci-bot",
                expected_revision=act_meta["activated_revision"],
            )
    finally:
        in_memory_store.delete_note(lecture_id)
