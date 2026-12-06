"""Contract tests for the Cloudflare Worker Static Assets gateway (`content-gateway.js`) via Node harness."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import shutil
import subprocess
import time
from pathlib import Path

from api.core.config import settings
from api.core.content_capability import mint_content_capability
from scripts.lecture_fixtures import add_published_version, fixture_asset_files

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = REPO_ROOT / "scripts" / "lectures" / "cli.mjs"
HARNESS_PATH = REPO_ROOT / "infra" / "cloudflare-worker" / "test" / "harness.mjs"
SECRET_40 = "worker-test-capability-secret-0123456789abcd"

EXPECTED_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".json": "application/json; charset=utf-8",
}


def _forge_token(note_id: str, version: int, exp: int, secret: str) -> str:
    payload = json.dumps({"n": note_id, "v": version, "exp": exp}, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
    return f"{payload_b64}.{sig_b64}"


def _run_harness(assets_dir: Path, secret: str, requests: list[dict], app_origin: str = "https://app.test") -> dict[str, dict]:
    proc = subprocess.run(
        [
            "node",
            str(HARNESS_PATH),
            "--assets",
            str(assets_dir),
            "--secret",
            secret,
            "--app-origin",
            app_origin,
        ],
        input=json.dumps(requests),
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    rows = json.loads(proc.stdout)
    return {row["id"]: row for row in rows}


def test_worker_static_assets_gateway_authorization_and_security(tmp_path, monkeypatch):
    pub_dir = tmp_path / "pub"
    if (REPO_ROOT / "content" / "published" / "index.json").is_file():
        shutil.copytree(REPO_ROOT / "content" / "published", pub_dir)
    else:
        add_published_version(pub_dir, "cn-t5-l06", 1, fixture_asset_files("cn-v1"))
    add_published_version(pub_dir, "fixture-assets", 1, fixture_asset_files("v1"))
    add_published_version(pub_dir, "fixture-assets", 2, fixture_asset_files("v2"))

    public_dir = tmp_path / "public"
    assemble = subprocess.run(
        ["node", str(CLI_PATH), "worker-assets", "--published-dir", str(pub_dir), "--out", str(public_dir)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert assemble.returncode == 0, assemble.stderr or assemble.stdout

    monkeypatch.setattr(settings, "CONTENT_CAPABILITY_SECRET", SECRET_40)

    tok_fix_v1, _ = mint_content_capability("fixture-assets", 1, ttl_seconds=120)
    tok_cn_v1, _ = mint_content_capability("cn-t5-l06", 1, ttl_seconds=120)
    expired_tok = _forge_token("fixture-assets", 1, int(time.time()) - 60, SECRET_40)
    wrong_secret_tok = _forge_token("fixture-assets", 1, int(time.time()) + 120, "wrong-" + SECRET_40)

    # Collect every asset file for fixture-assets v1 and cn-t5-l06 v1
    targets: list[tuple[str, int, str, str, Path]] = []
    for note_id, ver, tok in (("fixture-assets", 1, tok_fix_v1), ("cn-t5-l06", 1, tok_cn_v1)):
        ver_dir = public_dir / "lectures" / note_id / "versions" / str(ver)
        manifest = json.loads((ver_dir / "manifest.json").read_text(encoding="utf-8"))
        paths = [f["path"] for f in manifest["files"]] + ["manifest.json"]
        for rel in paths:
            targets.append((note_id, ver, tok, rel, ver_dir / rel))

    reqs: list[dict] = []
    for idx, (note_id, ver, tok, rel, _) in enumerate(targets):
        other_tok = tok_cn_v1 if note_id == "fixture-assets" else tok_fix_v1
        reqs.extend([
            {"id": f"valid_{idx}", "method": "GET", "url": f"https://content.test/c/{tok}/lectures/{note_id}/versions/{ver}/{rel}"},
            {"id": f"direct_{idx}", "method": "GET", "url": f"https://content.test/lectures/{note_id}/versions/{ver}/{rel}"},
            {"id": f"empty_tok_{idx}", "method": "GET", "url": f"https://content.test/c//lectures/{note_id}/versions/{ver}/{rel}"},
            {"id": f"tamper_{idx}", "method": "GET", "url": f"https://content.test/c/{tok}tamper/lectures/{note_id}/versions/{ver}/{rel}"},
            {"id": f"wrong_sec_{idx}", "method": "GET", "url": f"https://content.test/c/{wrong_secret_tok}/lectures/{note_id}/versions/{ver}/{rel}"},
            {"id": f"expired_{idx}", "method": "GET", "url": f"https://content.test/c/{expired_tok}/lectures/{note_id}/versions/{ver}/{rel}"},
            {"id": f"wrong_note_{idx}", "method": "GET", "url": f"https://content.test/c/{other_tok}/lectures/{note_id}/versions/{ver}/{rel}"},
            {"id": f"wrong_ver_{idx}", "method": "GET", "url": f"https://content.test/c/{tok}/lectures/{note_id}/versions/2/{rel}"},
        ])

    # Extra protocol/traversal cases
    reqs.extend([
        {"id": "head_valid", "method": "HEAD", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/index.html"},
        {"id": "trav_dotdot", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/%2e%2e/%2e%2e/%2e%2e/%2e%2e/secret.txt"},
        {"id": "trav_slash", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/assets%2fapp.js"},
        {"id": "trav_hidden", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/.hidden"},
        {"id": "trav_double", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/assets//app.js"},
        {"id": "trav_headers", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/_headers"},
        {"id": "root_slash", "method": "GET", "url": "https://content.test/"},
        {"id": "root_index", "method": "GET", "url": "https://content.test/index.html"},
        {"id": "missing_file", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/does-not-exist.js"},
        {"id": "post_method", "method": "POST", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/index.html"},
        {"id": "options_method", "method": "OPTIONS", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/index.html"},
    ])

    res = _run_harness(public_dir, SECRET_40, reqs)

    for idx, (note_id, ver, _, rel, file_path) in enumerate(targets):
        v = res[f"valid_{idx}"]
        expected_sha = hashlib.sha256(file_path.read_bytes()).hexdigest()
        assert v["status"] == 200
        assert v["body_sha256"] == expected_sha
        assert v["assets_calls"] == [f"/lectures/{note_id}/versions/{ver}/{rel}"]
        assert v["headers"]["access-control-allow-origin"] == "*"
        assert v["headers"]["x-content-type-options"] == "nosniff"
        assert v["headers"]["referrer-policy"] == "no-referrer"
        assert "private" in v["headers"]["cache-control"]
        csp = v["headers"]["content-security-policy"]
        assert "frame-ancestors https://app.test" in csp
        assert "connect-src 'none'" in csp
        ext = Path(rel).suffix.lower()
        assert v["headers"]["content-type"] == EXPECTED_MIME[ext]

        # Direct URL -> 404, zero ASSETS calls
        d = res[f"direct_{idx}"]
        assert d["status"] == 404
        assert d["assets_calls"] == []

        # Empty token segment -> != 200, zero ASSETS calls
        e_tok = res[f"empty_tok_{idx}"]
        assert e_tok["status"] != 200
        assert e_tok["assets_calls"] == []

        # Tampered, wrong secret, expired, wrong note, wrong version -> 403, zero ASSETS calls
        for neg_prefix in ("tamper", "wrong_sec", "expired", "wrong_note", "wrong_ver"):
            n = res[f"{neg_prefix}_{idx}"]
            assert n["status"] == 403, f"Expected 403 for {neg_prefix}_{idx}, got {n['status']}"
            assert n["assets_calls"] == []

    assert res["head_valid"]["status"] == 200
    assert res["head_valid"]["body_len"] == 0

    for bad_id in ("trav_dotdot", "trav_slash", "trav_hidden", "trav_double", "trav_headers", "root_slash", "root_index"):
        assert res[bad_id]["status"] != 200
        assert res[bad_id]["assets_calls"] == []

    assert res["missing_file"]["status"] == 404
    assert res["post_method"]["status"] == 405
    assert res["post_method"]["assets_calls"] == []
    assert res["options_method"]["status"] == 204
    assert res["options_method"]["assets_calls"] == []

    # Missing secret -> 500 fail closed, zero ASSETS calls
    no_sec = _run_harness(
        public_dir,
        "",
        [{"id": "no_sec", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/index.html"}],
    )
    assert no_sec["no_sec"]["status"] == 500
    assert no_sec["no_sec"]["assets_calls"] == []
