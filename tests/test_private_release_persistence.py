"""
Regression tests for Phase 1 & Phase 2:
- Durable private lecture release persistence across separate clean Git checkouts.
- Idempotent retry after a failed deployment (no duplicate versions/commits).
- Fail-closed behavior when remote private repo advances (no force-push).
- Distinct provenance fields (private source_commit vs public tool_commit, released_by).
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from scripts.lectures.write_release_record import build_release_record

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_JS = REPO_ROOT / "scripts" / "lectures" / "cli.mjs"
PERSIST_JS = REPO_ROOT / "scripts" / "lectures" / "persist_release.mjs"


def _run(cmd: list[str], cwd: Path) -> str:
    res = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    assert res.returncode == 0, (
        f"Command failed: {' '.join(cmd)}\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
    )
    return res.stdout.strip()


def _init_private_clone(bare_remote: Path, dest: Path, branch: str = "main") -> None:
    _run(["git", "clone", str(bare_remote), str(dest)], bare_remote.parent)
    _run(["git", "checkout", "-B", branch], dest)
    _run(["git", "config", "user.name", "Test Author"], dest)
    _run(["git", "config", "user.email", "author@example.com"], dest)


def test_two_checkout_consecutive_releases_and_retry_idempotency(tmp_path: Path):
    bare_remote = tmp_path / "private-lectures.git"
    bare_remote.mkdir()
    _run(["git", "init", "--bare", "--initial-branch=main", str(bare_remote)], tmp_path)

    public_head = _run(["git", "rev-parse", "HEAD"], REPO_ROOT)
    lecture_id = "rel-t5-l01"

    # --- Checkout #1: create lecture source, release v1, persist to bare remote ---
    c1 = tmp_path / "checkout1"
    _init_private_clone(bare_remote, c1)
    _run(
        [
            "node",
            str(CLI_JS),
            "new",
            "--id",
            lecture_id,
            "--template",
            "basic",
            "--title",
            "Release Persistence Test",
            "--subject",
            "CS",
            "--term",
            "Term 5",
            "--lectures-dir",
            str(c1 / "lectures"),
        ],
        REPO_ROOT,
    )
    _run(["git", "add", "lectures"], c1)
    _run(["git", "commit", "-m", "Add initial lecture source"], c1)
    _run(["git", "push", "-u", "origin", "main"], c1)
    src_rev_1 = _run(["git", "rev-parse", "HEAD"], c1)

    _run(["node", str(CLI_JS), "validate", "--id", lecture_id, "--lectures-dir", str(c1 / "lectures")], REPO_ROOT)
    _run(["node", str(CLI_JS), "build", "--id", lecture_id, "--lectures-dir", str(c1 / "lectures")], REPO_ROOT)
    _run(
        [
            "node",
            str(CLI_JS),
            "release",
            "--id",
            lecture_id,
            "--lectures-dir",
            str(c1 / "lectures"),
            "--published-dir",
            str(c1 / "published"),
            "--source-repo",
            "org/private-lectures",
            "--actor",
            "alice",
        ],
        REPO_ROOT,
    )
    _run(
        [
            "node",
            str(PERSIST_JS),
            "--repo-dir",
            str(c1),
            "--id",
            lecture_id,
            "--actor",
            "alice",
            "--branch",
            "main",
        ],
        REPO_ROOT,
    )

    # Simulate failed Worker deploy and retry: re-running release + persist must be idempotent
    _run(
        [
            "node",
            str(CLI_JS),
            "release",
            "--id",
            lecture_id,
            "--lectures-dir",
            str(c1 / "lectures"),
            "--published-dir",
            str(c1 / "published"),
            "--source-repo",
            "org/private-lectures",
            "--actor",
            "alice",
        ],
        REPO_ROOT,
    )
    retry_out = _run(
        [
            "node",
            str(PERSIST_JS),
            "--repo-dir",
            str(c1),
            "--id",
            lecture_id,
            "--actor",
            "alice",
            "--branch",
            "main",
        ],
        REPO_ROOT,
    )
    assert "already persisted" in retry_out.lower() or "up to date" in retry_out.lower()

    # --- Checkout #2: fresh clone must already contain v1 and release v2 after edit ---
    c2 = tmp_path / "checkout2"
    _init_private_clone(bare_remote, c2)
    idx_v1 = json.loads((c2 / "published" / "index.json").read_text(encoding="utf-8"))
    assert len(idx_v1["lectures"][lecture_id]) == 1
    v1_entry = idx_v1["lectures"][lecture_id][0]
    assert v1_entry["version"] == 1
    assert v1_entry["source_commit"] == src_rev_1
    assert v1_entry["source_commit"] != public_head
    assert v1_entry["tool_commit"] == public_head
    assert v1_entry["source_repo"] == "org/private-lectures"
    assert v1_entry["released_by"] == "alice"

    # Modify lecture source in fresh checkout and release v2
    src_ts = c2 / "lectures" / lecture_id / "src" / "main.ts"
    src_ts.write_text(src_ts.read_text(encoding="utf-8") + "\nconsole.log('v2-update');\n", encoding="utf-8")
    _run(["git", "add", "lectures"], c2)
    _run(["git", "commit", "-m", "Update lecture content for v2"], c2)
    _run(["git", "push", "origin", "main"], c2)
    src_rev_2 = _run(["git", "rev-parse", "HEAD"], c2)
    assert src_rev_2 != src_rev_1

    _run(["node", str(CLI_JS), "validate", "--id", lecture_id, "--lectures-dir", str(c2 / "lectures")], REPO_ROOT)
    _run(["node", str(CLI_JS), "build", "--id", lecture_id, "--lectures-dir", str(c2 / "lectures")], REPO_ROOT)
    _run(
        [
            "node",
            str(CLI_JS),
            "release",
            "--id",
            lecture_id,
            "--lectures-dir",
            str(c2 / "lectures"),
            "--published-dir",
            str(c2 / "published"),
            "--source-commit",
            src_rev_2,
            "--source-repo",
            "org/private-lectures",
            "--actor",
            "bob",
        ],
        REPO_ROOT,
    )
    _run(
        [
            "node",
            str(PERSIST_JS),
            "--repo-dir",
            str(c2),
            "--id",
            lecture_id,
            "--actor",
            "bob",
            "--branch",
            "main",
        ],
        REPO_ROOT,
    )

    # --- Checkout #3: verify v1 intact, v2 added, checksums valid, final release record ---
    c3 = tmp_path / "checkout3"
    _init_private_clone(bare_remote, c3)
    _run(["node", str(CLI_JS), "verify-published", "--published-dir", str(c3 / "published")], REPO_ROOT)

    idx_v2 = json.loads((c3 / "published" / "index.json").read_text(encoding="utf-8"))
    entries = idx_v2["lectures"][lecture_id]
    assert [e["version"] for e in entries] == [1, 2]
    assert entries[0]["bundle_checksum"] == v1_entry["bundle_checksum"]
    assert entries[1]["bundle_checksum"] != v1_entry["bundle_checksum"]
    assert entries[1]["source_commit"] == src_rev_2
    assert entries[1]["released_by"] == "bob"

    record = build_release_record(
        published_index_path=c3 / "published" / "index.json",
        lecture_id=lecture_id,
        private_content_repo="org/private-lectures",
        public_tool_commit=public_head,
        release_actor="bob",
        release_note="Post-audit test release",
        worker_deploy_status="succeeded",
        worker_deployment_id="cf-ver-123",
        activation_status="succeeded",
        activation_data={
            "version": 2,
            "activated_at": "2026-12-07T10:00:00+00:00",
            "activated_revision": 2,
            "previous_version": 1,
            "had_html_package": True,
            "note_existed": True,
        },
        smoke_check_status="passed",
    )
    assert record["private_source_commit"] == src_rev_2
    assert record["public_tool_commit"] == public_head
    assert record["release_actor"] == "bob"
    assert record["worker_deployment"]["deployment_id"] == "cf-ver-123"
    assert record["mongodb_activation"]["status"] == "succeeded"

    # Remote divergence guard: advance remote from c3, then try persisting stale c1 -> must fail closed
    (c3 / "README.md").write_text("concurrent remote change\n", encoding="utf-8")
    _run(["git", "add", "README.md"], c3)
    _run(["git", "commit", "-m", "Concurrent remote commit"], c3)
    _run(["git", "push", "origin", "main"], c3)

    stale_src = c1 / "lectures" / lecture_id / "src" / "main.ts"
    stale_src.write_text(stale_src.read_text(encoding="utf-8") + "\nconsole.log('stale');\n", encoding="utf-8")
    _run(["node", str(CLI_JS), "build", "--id", lecture_id, "--lectures-dir", str(c1 / "lectures")], REPO_ROOT)
    _run(
        [
            "node",
            str(CLI_JS),
            "release",
            "--id",
            lecture_id,
            "--lectures-dir",
            str(c1 / "lectures"),
            "--published-dir",
            str(c1 / "published"),
        ],
        REPO_ROOT,
    )
    fail_res = subprocess.run(
        [
            "node",
            str(PERSIST_JS),
            "--repo-dir",
            str(c1),
            "--id",
            lecture_id,
            "--actor",
            "alice",
            "--branch",
            "main",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )
    assert fail_res.returncode != 0
    assert "force-push" in (fail_res.stderr + fail_res.stdout).lower()

    # Verify .git/config in checkouts never holds credentials and durable record persistence works + cleans up GIT_ASKPASS
    git_cfg = _run(["git", "config", "--local", "--list"], c3)
    assert "extraheader" not in git_cfg.lower() and "password" not in git_cfg.lower()

    rec_file = tmp_path / "final-record.json"
    rec_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    before_askpass = set(Path(tempfile.gettempdir()).glob("sst-git-askpass-*"))
    secret_tok = "ghp_dummy_private_token_value_1234567890"
    env_with_tok = {**os.environ, "PRIVATE_REPO_TOKEN": secret_tok}
    rec_res = subprocess.run(
        [
            "node",
            str(PERSIST_JS),
            "--repo-dir",
            str(c3),
            "--id",
            lecture_id,
            "--actor",
            "bob",
            "--branch",
            "main",
            "--record-only",
            "--record-file",
            str(rec_file),
            "--record-dest",
            f"releases/{lecture_id}/run-1.json",
        ],
        cwd=str(REPO_ROOT),
        env=env_with_tok,
        capture_output=True,
        text=True,
    )
    assert rec_res.returncode == 0, rec_res.stderr
    assert secret_tok not in (rec_res.stdout + rec_res.stderr)
    after_askpass = set(Path(tempfile.gettempdir()).glob("sst-git-askpass-*"))
    assert after_askpass == before_askpass

    # Verify durable record arrived in bare remote via fresh clone #4
    c4 = tmp_path / "checkout4"
    _init_private_clone(bare_remote, c4)
    persisted_rec = json.loads((c4 / "releases" / lecture_id / "run-1.json").read_text(encoding="utf-8"))
    assert persisted_rec["private_source_commit"] == src_rev_2
    assert persisted_rec["worker_deployment"]["deployment_id"] == "cf-ver-123"
