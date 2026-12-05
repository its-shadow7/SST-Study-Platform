"""Tests for Git-frozen `content/published/` release, verification, and `worker-assets` assembly."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.lecture_fixtures import add_published_version, fixture_asset_files, write_bundle

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = REPO_ROOT / "scripts" / "lectures" / "cli.mjs"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["node", str(CLI_PATH), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


def test_repo_verify_published_passes():
    if not (REPO_ROOT / "content" / "published" / "index.json").is_file():
        pytest.skip("Private content/published/ is excluded from Git")
    res = _run_cli("verify-published")
    assert res.returncode == 0, res.stderr or res.stdout


def test_verify_published_detects_tampering(tmp_path):
    pub_copy = tmp_path / "pub1"
    add_published_version(pub_copy, "demo-lec", 1, fixture_asset_files("v1"))
    assert _run_cli("verify-published", "--published-dir", str(pub_copy)).returncode == 0

    # Tamper 1 byte of a published file
    html_path = pub_copy / "demo-lec" / "v1" / "index.html"
    raw = html_path.read_bytes()
    html_path.write_bytes(raw[:-1] + (b"X" if raw[-1:] != b"X" else b"Y"))
    assert _run_cli("verify-published", "--published-dir", str(pub_copy)).returncode != 0

    # Tamper index checksum
    pub_copy2 = tmp_path / "pub2"
    add_published_version(pub_copy2, "demo-lec", 1, fixture_asset_files("v1"))
    idx_path = pub_copy2 / "index.json"
    idx = json.loads(idx_path.read_text(encoding="utf-8"))
    idx["lectures"]["demo-lec"][0]["bundle_checksum"] = "0" * 64
    idx_path.write_text(json.dumps(idx, indent=2) + "\n", encoding="utf-8")
    assert _run_cli("verify-published", "--published-dir", str(pub_copy2)).returncode != 0


def test_release_idempotency_and_immutable_v2(tmp_path):
    lectures_dir = tmp_path / "lectures"
    pub_dir = tmp_path / "published"
    dist_dir = lectures_dir / "demo-lec" / "dist"

    write_bundle(dist_dir, "demo-lec", fixture_asset_files("v1"), title="Demo Lecture")

    r1 = _run_cli("release", "--id", "demo-lec", "--lectures-dir", str(lectures_dir), "--published-dir", str(pub_dir))
    assert r1.returncode == 0, r1.stderr or r1.stdout
    v1_bytes = (pub_dir / "demo-lec" / "v1" / "index.html").read_bytes()

    # Identical release is a no-op
    r2 = _run_cli("release", "--id", "demo-lec", "--lectures-dir", str(lectures_dir), "--published-dir", str(pub_dir))
    assert r2.returncode == 0, r2.stderr or r2.stdout
    assert "unchanged" in r2.stdout.lower()
    idx = json.loads((pub_dir / "index.json").read_text(encoding="utf-8"))
    assert len(idx["lectures"]["demo-lec"]) == 1

    # Changed dist creates v2 while v1 remains byte-identical
    write_bundle(dist_dir, "demo-lec", fixture_asset_files("v2"), title="Demo Lecture")
    r3 = _run_cli("release", "--id", "demo-lec", "--lectures-dir", str(lectures_dir), "--published-dir", str(pub_dir))
    assert r3.returncode == 0, r3.stderr or r3.stdout
    idx2 = json.loads((pub_dir / "index.json").read_text(encoding="utf-8"))
    assert [e["version"] for e in idx2["lectures"]["demo-lec"]] == [1, 2]
    assert (pub_dir / "demo-lec" / "v1" / "index.html").read_bytes() == v1_bytes


def test_worker_assets_enforces_limits_and_safe_names(tmp_path):
    pub_dir = tmp_path / "pub"
    add_published_version(pub_dir, "lim-lec", 1, fixture_asset_files("v1"))
    out_dir = tmp_path / "out"

    # File size limit
    r_size = _run_cli("worker-assets", "--published-dir", str(pub_dir), "--out", str(out_dir), "--max-file-bytes", "10")
    assert r_size.returncode != 0

    # File count limit
    r_cnt = _run_cli("worker-assets", "--published-dir", str(pub_dir), "--out", str(out_dir), "--max-files", "1")
    assert r_cnt.returncode != 0

    # Forbidden _headers filename
    pub_bad1 = tmp_path / "pub_bad1"
    files_bad1 = fixture_asset_files("v1")
    files_bad1["_headers"] = b"/*\n  X-Test: 1\n"
    add_published_version(pub_bad1, "bad-lec-one", 1, files_bad1)
    assert _run_cli("worker-assets", "--published-dir", str(pub_bad1), "--out", str(out_dir)).returncode != 0

    # Unsafe filename with space
    pub_bad2 = tmp_path / "pub_bad2"
    files_bad2 = fixture_asset_files("v1")
    files_bad2["assets/my file.png"] = b"png"
    add_published_version(pub_bad2, "bad-lec-two", 1, files_bad2)
    assert _run_cli("worker-assets", "--published-dir", str(pub_bad2), "--out", str(out_dir)).returncode != 0
