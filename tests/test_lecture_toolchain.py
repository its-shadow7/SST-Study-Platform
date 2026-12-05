"""Tests for the reproducible HTML lecture CLI (scaffold, validate, deterministic build)."""

import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = REPO_ROOT / "scripts" / "lectures" / "cli.mjs"


def _run_cli(args):
    return subprocess.run(
        ["node", str(CLI_PATH), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


def test_scaffold_validate_and_deterministic_build(tmp_path):
    lectures_dir = tmp_path / "lectures"

    # 1. Scaffold both templates
    res_basic = _run_cli(
        [
            "new",
            "--id",
            "test-basic-01",
            "--template",
            "basic",
            "--title",
            "Basic Test",
            "--lectures-dir",
            str(lectures_dir),
        ]
    )
    assert res_basic.returncode == 0, res_basic.stderr

    res_inter = _run_cli(
        [
            "new",
            "--id",
            "test-inter-01",
            "--template",
            "interactive",
            "--title",
            "Interactive Test",
            "--lectures-dir",
            str(lectures_dir),
        ]
    )
    assert res_inter.returncode == 0, res_inter.stderr

    # 2. Validate both
    for lec_id in ("test-basic-01", "test-inter-01"):
        val_res = _run_cli(["validate", "--id", lec_id, "--lectures-dir", str(lectures_dir)])
        assert val_res.returncode == 0, val_res.stderr or val_res.stdout

    # 3. Build interactive twice -> verify deterministic checksum and relative assets
    build1 = _run_cli(["build", "--id", "test-inter-01", "--lectures-dir", str(lectures_dir)])
    assert build1.returncode == 0, build1.stderr or build1.stdout
    manifest_path = lectures_dir / "test-inter-01" / "dist" / "manifest.json"
    assert manifest_path.exists()
    m1 = json.loads(manifest_path.read_text(encoding="utf-8"))

    build2 = _run_cli(["build", "--id", "test-inter-01", "--lectures-dir", str(lectures_dir)])
    assert build2.returncode == 0, build2.stderr or build2.stdout
    m2 = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert m1["bundle_checksum"] == m2["bundle_checksum"]
    html_out = (lectures_dir / "test-inter-01" / "dist" / "index.html").read_text(encoding="utf-8")
    assert "./assets/" in html_out

    # 4. Validator rejects duplicate block IDs and external CDN URLs
    bad_html_path = lectures_dir / "test-basic-01" / "index.html"
    bad_html = bad_html_path.read_text(encoding="utf-8")
    bad_html = bad_html.replace("blk-02-mechanics", "blk-01-intro")
    bad_html = bad_html.replace("</head>", '<script src="https://cdn.example.com/lib.js"></script></head>')
    bad_html_path.write_text(bad_html, encoding="utf-8")

    bad_val = _run_cli(["validate", "--id", "test-basic-01", "--lectures-dir", str(lectures_dir)])
    assert bad_val.returncode != 0
    assert "Duplicate data-sst-block-id" in bad_val.stderr
    assert "External URL is forbidden" in bad_val.stderr
