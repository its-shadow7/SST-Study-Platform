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
        lambda url, timeout=10: SimpleNamespace(
            status_code=200,
            json=lambda: {"note_id": lecture_id, "bundle_checksum": "wrong"},
        ),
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


def test_remote_worker_asset_verification_matrix(tmp_path: Path, monkeypatch):
    import hashlib
    import requests

    lecture_id = "worker-ver-l01"
    pub_dir = _build_and_release_temp(tmp_path, lecture_id)
    v1_dir = pub_dir / lecture_id / "v1"
    manifest = json.loads((v1_dir / "manifest.json").read_text(encoding="utf-8"))

    monkeypatch.setattr(pub_mod.settings, "CONTENT_ORIGIN", "https://content.example.workers.dev")
    monkeypatch.setattr(pub_mod.settings, "CONTENT_CAPABILITY_SECRET", "s" * 64)

    def _serve_from_disk(overrides: dict | None = None, manifest_override: dict | None = None):
        overrides = overrides or {}

        def _fake_get(url: str, timeout: float = 10.0):
            rel = url.split(f"/lectures/{lecture_id}/versions/1/", 1)[1]
            if rel == "manifest.json":
                m = manifest_override if manifest_override is not None else manifest
                return SimpleNamespace(status_code=200, json=lambda: m)
            if rel in overrides:
                return overrides[rel]
            file_bytes = (v1_dir / rel).read_bytes()
            return SimpleNamespace(status_code=200, content=file_bytes)

        return _fake_get

    # 1. All manifest & asset checks pass
    monkeypatch.setattr(requests, "get", _serve_from_disk())
    ver, chk = pub_mod.verify_worker_bundle(lecture_id, published_dir=pub_dir)
    assert ver == 1 and chk == manifest["bundle_checksum"]

    # 2. Missing JS file -> fails before MongoDB activation
    js_rel = next(f["path"] for f in manifest["files"] if f["path"].endswith(".js"))
    monkeypatch.setattr(requests, "get", _serve_from_disk({js_rel: SimpleNamespace(status_code=404, content=b"")}))
    with pytest.raises(BundleValidationError, match="missing or unreachable asset"):
        pub_mod.verify_worker_bundle(lecture_id, published_dir=pub_dir)

    # 3. Corrupted CSS checksum (with matching byte length or mismatched content)
    css_entry = next((f for f in manifest["files"] if f["path"].endswith(".css")), None)
    if css_entry is not None:
        bad_css = b"x" * int(css_entry["bytes"])
        assert hashlib.sha256(bad_css).hexdigest() != css_entry["sha256"]
        monkeypatch.setattr(
            requests,
            "get",
            _serve_from_disk({css_entry["path"]: SimpleNamespace(status_code=200, content=bad_css)}),
        )
        with pytest.raises(BundleValidationError, match="SHA-256 mismatch"):
            pub_mod.verify_worker_bundle(lecture_id, published_dir=pub_dir)

    # 4. Missing entry HTML
    monkeypatch.setattr(
        requests,
        "get",
        _serve_from_disk({"index.html": SimpleNamespace(status_code=404, content=b"")}),
    )
    with pytest.raises(BundleValidationError, match="index.html"):
        pub_mod.verify_worker_bundle(lecture_id, published_dir=pub_dir)

    # 5. Worker unavailable (network exception) — never leak token in error
    def _raise_conn(url: str, timeout: float = 10.0):
        raise requests.ConnectionError("connection refused")

    monkeypatch.setattr(requests, "get", _raise_conn)
    with pytest.raises(BundleValidationError, match="Worker unavailable") as exc_info:
        pub_mod.verify_worker_bundle(lecture_id, published_dir=pub_dir)
    assert "/c/" not in str(exc_info.value)

    # 6. Expired or rejected capability (403)
    monkeypatch.setattr(
        requests,
        "get",
        lambda url, timeout=10.0: SimpleNamespace(status_code=403, content=b"forbidden"),
    )
    with pytest.raises(BundleValidationError, match="rejected or expired") as exp_exc:
        pub_mod.verify_worker_bundle(lecture_id, published_dir=pub_dir)
    assert "/c/" not in str(exp_exc.value)


def test_first_html_package_activation_rollback_and_release_record_states(tmp_path: Path, monkeypatch):
    from scripts.lectures.write_release_record import build_release_record

    monkeypatch.setattr(pub_mod.settings, "LECTURE_STORAGE_BACKEND", "worker_assets")
    monkeypatch.setattr(pub_mod.settings, "CONTENT_ORIGIN", "http://127.0.0.1:8001")
    monkeypatch.setattr(pub_mod.settings, "CONTENT_CAPABILITY_SECRET", "s" * 64)

    legacy_id = "first-rb-legacy"
    brand_new_id = "first-rb-new"
    try:
        # A. Legacy JSON note receiving first HTML-package activation -> compensates back to legacy_json
        repos = get_repositories()
        repos.notes.create(
            {
                "note_id": legacy_id,
                "schema_version": 1,
                "term": "Term 5",
                "term_number": 5,
                "subject_code": "CN",
                "topic_title": "Legacy Note",
                "summary": "Keep this legacy summary",
                "sections": [{"section_id": "s1", "heading": "Sec 1", "body": "Legacy body"}],
                "approval_status": "approved",
                "content_format": "legacy_json",
            }
        )
        pub_dir_leg = _build_and_release_temp(tmp_path / "leg", legacy_id)
        act_leg_path = tmp_path / "act-leg.json"
        pub_mod.publish_lecture(
            legacy_id,
            version=1,
            actor="ci-bot",
            published_dir=pub_dir_leg,
            verify_live_worker=False,
            json_out=act_leg_path,
        )
        act_leg = json.loads(act_leg_path.read_text(encoding="utf-8"))
        assert act_leg["note_existed"] is True
        assert act_leg["had_html_package"] is False
        assert act_leg["previous_content_format"] == "legacy_json"

        restored = pub_mod.compensate_from_activation(act_leg, actor="ci-bot", reason="Smoke failed")
        assert restored["content_format"] == "legacy_json"
        assert restored["schema_version"] == 1
        assert "html_package" not in restored
        assert restored["summary"] == "Keep this legacy summary"
        assert len(restored["sections"]) == 1

        # Concurrent modification blocks first-activation compensation
        pub_mod.publish_lecture(
            legacy_id,
            version=1,
            actor="ci-bot",
            published_dir=pub_dir_leg,
            verify_live_worker=False,
            json_out=act_leg_path,
        )
        act_leg2 = json.loads(act_leg_path.read_text(encoding="utf-8"))
        # Advance revision concurrently
        pub_dir_leg_v2 = _build_and_release_temp(tmp_path / "leg", legacy_id, suffix="v2")
        pub_mod.publish_lecture(
            legacy_id,
            version=2,
            actor="other-bot",
            published_dir=pub_dir_leg_v2,
            verify_live_worker=False,
        )
        with pytest.raises(RuntimeError, match="Concurrent modification detected"):
            pub_mod.compensate_from_activation(act_leg2, actor="ci-bot")

        # B. Brand-new note receiving first HTML-package activation -> demotes to draft legacy_json
        pub_dir_new = _build_and_release_temp(tmp_path / "new", brand_new_id)
        act_new_path = tmp_path / "act-new.json"
        pub_mod.publish_lecture(
            brand_new_id,
            version=1,
            actor="ci-bot",
            published_dir=pub_dir_new,
            verify_live_worker=False,
            json_out=act_new_path,
        )
        act_new = json.loads(act_new_path.read_text(encoding="utf-8"))
        assert act_new["note_existed"] is False
        assert act_new["had_html_package"] is False

        demoted = pub_mod.compensate_from_activation(act_new, actor="ci-bot")
        assert demoted["content_format"] == "legacy_json"
        assert demoted["approval_status"] == "draft"
        assert "html_package" not in demoted

        # C. Final release record matrix (success w/o deploy ID, pre-activation failure, first-release rollback, failed CAS rollback, durable push failure)
        idx_path = pub_dir_new / "index.json"
        rec_no_id = build_release_record(
            published_index_path=idx_path,
            lecture_id=brand_new_id,
            private_content_repo="org/private",
            public_tool_commit="abc123",
            release_actor="alice",
            release_note="",
            worker_deploy_status="succeeded",
            worker_deployment_id="",
            activation_status="succeeded",
            activation_data=act_new,
            smoke_check_status="passed",
            durable_persistence_status="persisted",
            durable_persistence_path="releases/run-1.json",
        )
        assert rec_no_id["worker_deployment"]["deployment_id"] is None
        assert rec_no_id["worker_deployment"]["id_status"] == "unavailable"
        assert rec_no_id["final_known_active_version"] == 1

        rec_first_rb = build_release_record(
            published_index_path=idx_path,
            lecture_id=brand_new_id,
            private_content_repo="org/private",
            public_tool_commit="abc123",
            release_actor="alice",
            release_note="",
            worker_deploy_status="succeeded",
            worker_deployment_id="dep-1",
            activation_status="succeeded",
            activation_data=act_new,
            smoke_check_status="failed",
            rollback_attempted=True,
            rollback_succeeded=True,
            failure_reason="Smoke failed",
            durable_persistence_status="failed",
        )
        assert rec_first_rb["rollback"]["mode"] == "first_activation_deactivation"
        assert rec_first_rb["final_known_active_version"] is None
        assert rec_first_rb["final_known_content_format"] == "legacy_json"
        assert rec_first_rb["durable_persistence"]["status"] == "failed"

        rec_failed_rb = build_release_record(
            published_index_path=idx_path,
            lecture_id=brand_new_id,
            private_content_repo="org/private",
            public_tool_commit="abc123",
            release_actor="alice",
            release_note="",
            worker_deploy_status="succeeded",
            worker_deployment_id="dep-1",
            activation_status="succeeded",
            activation_data=act_new,
            smoke_check_status="failed",
            rollback_attempted=True,
            rollback_succeeded=False,
            rollback_error="Concurrent modification",
            failure_reason="Rollback failed",
        )
        assert rec_failed_rb["rollback"]["attempted"] is True
        assert rec_failed_rb["rollback"]["succeeded"] is False
        assert rec_failed_rb["final_known_active_version"] == 1

        rec_pre_fail = build_release_record(
            published_index_path=idx_path,
            lecture_id=brand_new_id,
            private_content_repo="org/private",
            public_tool_commit="abc123",
            release_actor="alice",
            release_note="",
            worker_deploy_status="failed",
            activation_status="not_run",
            smoke_check_status="not_run",
            failure_reason="Wrangler failed",
        )
        assert rec_pre_fail["final_known_active_version"] is None
        assert rec_pre_fail["mongodb_activation"]["status"] == "not_run"

        # Pre-registration failure for brand-new lecture absent from index.json must succeed cleanly
        rec_new_fail = build_release_record(
            published_index_path=tmp_path / "nonexistent-index.json",
            lecture_id="brand-new-missing-l01",
            private_content_repo="org/private",
            public_tool_commit="abc123",
            release_actor="alice",
            release_note="",
            build_and_persist_status="failed",
            failure_reason="Validation failed before build",
        )
        assert rec_new_fail["version"] is None
        assert rec_new_fail["bundle_checksum"] is None
        assert rec_new_fail["final_known_active_version"] is None
        assert rec_new_fail["build_and_persist_status"] == "failed"

        # Existing lecture v2 build failure must NOT misattribute failure to published v1
        rec_v2_fail = build_release_record(
            published_index_path=idx_path,
            lecture_id=brand_new_id,
            private_content_repo="org/private",
            public_tool_commit="abc123",
            release_actor="alice",
            release_note="",
            build_and_persist_status="failed",
            candidate_version=2,
            failure_reason="Build failed for v2",
        )
        assert rec_v2_fail["version"] == 2
        assert rec_v2_fail["intended_version"] == 2
        assert rec_v2_fail["bundle_checksum"] is None
    finally:
        in_memory_store.delete_note(legacy_id)
        in_memory_store.delete_note(brand_new_id)
