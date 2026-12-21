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


def _assert_error_security_headers(resp: dict, expected_status: int) -> None:
    assert resp["status"] == expected_status
    headers = resp["headers"]
    assert headers.get("cache-control") == "no-store"
    assert headers.get("x-content-type-options") == "nosniff"
    assert headers.get("referrer-policy") == "no-referrer"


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
        _assert_error_security_headers(d, 404)
        assert d["assets_calls"] == []

        # Empty token segment -> != 200, zero ASSETS calls
        e_tok = res[f"empty_tok_{idx}"]
        assert e_tok["status"] != 200
        assert e_tok["assets_calls"] == []

        # Tampered, wrong secret, expired, wrong note, wrong version -> 403, zero ASSETS calls
        for neg_prefix in ("tamper", "wrong_sec", "expired", "wrong_note", "wrong_ver"):
            n = res[f"{neg_prefix}_{idx}"]
            _assert_error_security_headers(n, 403)
            assert n["assets_calls"] == []

    assert res["head_valid"]["status"] == 200
    assert res["head_valid"]["body_len"] == 0

    for bad_id in ("trav_dotdot", "trav_slash", "trav_hidden", "trav_double", "trav_headers", "root_slash", "root_index"):
        assert res[bad_id]["status"] != 200
        assert res[bad_id]["assets_calls"] == []

    _assert_error_security_headers(res["missing_file"], 404)
    _assert_error_security_headers(res["post_method"], 405)
    assert res["post_method"]["headers"].get("allow") == "GET, HEAD, OPTIONS"
    assert res["post_method"]["assets_calls"] == []
    assert res["options_method"]["status"] == 204
    assert res["options_method"]["assets_calls"] == []
    assert res["options_method"]["headers"].get("x-content-type-options") == "nosniff"
    assert res["options_method"]["headers"].get("referrer-policy") == "no-referrer"
    assert "max-age=31536000" in (res["options_method"]["headers"].get("strict-transport-security") or "")

    # Missing secret -> 500 fail closed, zero ASSETS calls
    no_sec = _run_harness(
        public_dir,
        "",
        [{"id": "no_sec", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/index.html"}],
    )
    _assert_error_security_headers(no_sec["no_sec"], 500)
    assert no_sec["no_sec"]["assets_calls"] == []

    # Invalid APP_ORIGIN -> 500 fail closed, valid APP_ORIGIN with trailing path -> canonical origin in CSP
    bad_origin = _run_harness(
        public_dir,
        SECRET_40,
        [{"id": "bad_origin", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/index.html"}],
        app_origin="https://bad.test; script-src 'unsafe-inline'",
    )
    _assert_error_security_headers(bad_origin["bad_origin"], 500)
    assert bad_origin["bad_origin"]["assets_calls"] == []

    path_origin = _run_harness(
        public_dir,
        SECRET_40,
        [{"id": "path_origin", "method": "GET", "url": f"https://content.test/c/{tok_fix_v1}/lectures/fixture-assets/versions/1/index.html"}],
        app_origin="https://app.test/some/path",
    )
    assert path_origin["path_origin"]["status"] == 200
    path_csp = path_origin["path_origin"]["headers"]["content-security-policy"]
    assert "frame-ancestors https://app.test" in path_csp
    assert "/some/path" not in path_csp
    assert "base-uri 'none'" in path_csp
    assert "frame-src 'none'" in path_csp
    assert "sandbox allow-scripts" in path_csp

    # Cache-Control max-age capped to min(300, exp - nowSec)
    short_tok, _ = mint_content_capability("fixture-assets", 1, ttl_seconds=45)
    long_tok, _ = mint_content_capability("fixture-assets", 1, ttl_seconds=900)
    ttl_res = _run_harness(
        public_dir,
        SECRET_40,
        [
            {"id": "short_ttl", "method": "GET", "url": f"https://content.test/c/{short_tok}/lectures/fixture-assets/versions/1/index.html"},
            {"id": "long_ttl", "method": "GET", "url": f"https://content.test/c/{long_tok}/lectures/fixture-assets/versions/1/index.html"},
        ],
    )
    short_cc = ttl_res["short_ttl"]["headers"]["cache-control"]
    assert short_cc.startswith("private, max-age=")
    short_max_age = int(short_cc.split("max-age=", 1)[1])
    assert 0 <= short_max_age <= 45
    assert ttl_res["long_ttl"]["headers"]["cache-control"] == "private, max-age=300"

    # Direct unit test of verifyCapabilityWithDetails strict type validation & verifyCapability delegation
    now_sec = 1_800_000_000
    valid_tok = _forge_token("fixture-assets", 1, now_sec + 120, SECRET_40)

    def _forge_raw_payload(payload_obj: dict) -> str:
        payload_b64 = base64.urlsafe_b64encode(
            json.dumps(payload_obj, separators=(",", ":")).encode("utf-8")
        ).rstrip(b"=").decode("ascii")
        sig = hmac.new(SECRET_40.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
        sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
        return f"{payload_b64}.{sig_b64}"

    bad_type_tokens = [
        _forge_raw_payload({"n": 123, "v": 1, "exp": now_sec + 60}),
        _forge_raw_payload({"n": "fixture-assets", "v": "1", "exp": now_sec + 60}),
        _forge_raw_payload({"n": "fixture-assets", "v": 1.5, "exp": now_sec + 60}),
        _forge_raw_payload({"n": "fixture-assets", "v": 1, "exp": str(now_sec + 60)}),
        _forge_raw_payload({"n": "fixture-assets", "v": 1, "exp": now_sec + 60.5}),
        _forge_raw_payload({"n": "fixture-assets", "v": 1, "exp": now_sec - 1}),
    ]
    node_script = (
        "import worker, { verifyCapability, verifyCapabilityWithDetails } from './infra/cloudflare-worker/content-gateway.js';"
        f"const secret = {json.dumps(SECRET_40)};"
        f"const nowSec = {now_sec};"
        f"const validTok = {json.dumps(valid_tok)};"
        f"const liveTok = {json.dumps(tok_fix_v1)};"
        f"const badTokens = {json.dumps(bad_type_tokens)};"
        "const okDetails = await verifyCapabilityWithDetails(validTok, 'fixture-assets', 1, secret, nowSec);"
        "const okBool = await verifyCapability(validTok, 'fixture-assets', 1, secret, nowSec);"
        "const badResults = [];"
        "for (const t of badTokens) {"
        "  badResults.push({"
        "    details: await verifyCapabilityWithDetails(t, 'fixture-assets', 1, secret, nowSec),"
        "    bool: await verifyCapability(t, 'fixture-assets', 1, secret, nowSec),"
        "  });"
        "}"
        "const blankOriginRes = await worker.fetch("
        "  new Request(`https://content.test/c/${liveTok}/lectures/fixture-assets/versions/1/index.html`),"
        "  { CONTENT_CAPABILITY_SECRET: secret, APP_ORIGIN: '   ', ASSETS: { fetch: async () => new Response('ok', { status: 200 }) } }"
        ");"
        "const headLenRes = await worker.fetch("
        "  new Request(`https://content.test/c/${liveTok}/lectures/fixture-assets/versions/1/index.html`, { method: 'HEAD' }),"
        "  { CONTENT_CAPABILITY_SECRET: secret, APP_ORIGIN: 'https://app.test', ASSETS: { fetch: async () => new Response('hello', { status: 200, headers: { 'content-length': '5' } }) } }"
        ");"
        "console.log(JSON.stringify({"
        "  okDetails, okBool, badResults,"
        "  blankOriginStatus: blankOriginRes.status,"
        "  headStatus: headLenRes.status,"
        "  headContentLength: headLenRes.headers.get('content-length')"
        "}));"
    )
    unit_proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert unit_proc.returncode == 0, unit_proc.stderr or unit_proc.stdout
    unit_out = json.loads(unit_proc.stdout)
    assert unit_out["okDetails"] == {"valid": True, "exp": now_sec + 120}
    assert unit_out["okBool"] is True
    for item in unit_out["badResults"]:
        assert item["details"]["valid"] is False
        assert item["bool"] is False
    assert unit_out["blankOriginStatus"] == 500
    assert unit_out["headStatus"] == 200
    assert unit_out["headContentLength"] == "5"
