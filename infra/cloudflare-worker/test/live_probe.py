"""Live workerd (`wrangler dev`) probe verifying Workers Static Assets + run_worker_first."""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

WORKER_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = WORKER_DIR.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _forge_token(note_id: str, version: int, exp: int, secret: str) -> str:
    payload = json.dumps({"n": note_id, "v": version, "exp": exp}, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url(payload)
    sig = hmac.new(secret.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url(sig)}"


def _http_get(url: str) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, headers, resp.read()
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return exc.code, headers, exc.read()


def cmd_prepare() -> int:
    from scripts.lecture_fixtures import add_published_version, fixture_asset_files

    pub_src = REPO_ROOT / "content" / "published"
    if not (pub_src / "index.json").is_file():
        print("ERROR: content/published/index.json does not exist. Run lecture:release first.", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="sst-worker-probe-") as tmp:
        tmp_pub = Path(tmp) / "published"
        shutil.copytree(pub_src, tmp_pub)
        add_published_version(tmp_pub, "fixture-assets", 1, fixture_asset_files("v1"))

        cli = REPO_ROOT / "scripts" / "lectures" / "cli.mjs"
        out_dir = WORKER_DIR / "public"
        res = subprocess.run(
            ["node", str(cli), "worker-assets", "--published-dir", str(tmp_pub), "--out", str(out_dir)],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            print(res.stdout, res.stderr, file=sys.stderr)
            return res.returncode
        print(res.stdout.strip())
    return 0


def cmd_probe(base_url: str, secret: str) -> int:
    os.environ["CONTENT_CAPABILITY_SECRET"] = secret
    from api.core.content_capability import mint_content_capability

    base = base_url.rstrip("/")
    public_dir = WORKER_DIR / "public"
    targets = [
        ("cn-t5-l06", 1),
        ("fixture-assets", 1),
    ]

    results: list[tuple[str, bool, str]] = []

    def record(name: str, ok: bool, detail: str) -> None:
        results.append((name, ok, detail))

    for note_id, ver in targets:
        ver_dir = public_dir / "lectures" / note_id / "versions" / str(ver)
        manifest = json.loads((ver_dir / "manifest.json").read_text(encoding="utf-8"))
        asset_paths = [f["path"] for f in manifest["files"]] + ["manifest.json"]
        token, _ = mint_content_capability(note_id, ver, ttl_seconds=120)

        for rel in asset_paths:
            expected_sha = hashlib.sha256((ver_dir / rel).read_bytes()).hexdigest()
            st, hdrs, body = _http_get(f"{base}/c/{token}/lectures/{note_id}/versions/{ver}/{rel}")
            actual_sha = hashlib.sha256(body).hexdigest()
            ok = (
                st == 200
                and actual_sha == expected_sha
                and hdrs.get("access-control-allow-origin") == "*"
                and "frame-ancestors" in hdrs.get("content-security-policy", "")
            )
            record(f"VALID {note_id}/v{ver}/{rel}", ok, f"status={st} sha_match={actual_sha == expected_sha}")

            st_dir, _, _ = _http_get(f"{base}/lectures/{note_id}/versions/{ver}/{rel}")
            record(f"DIRECT /lectures/{note_id}/v{ver}/{rel}", st_dir != 200, f"status={st_dir} (expected != 200)")

    # Root paths must not return 200
    for root_path in ("/", "/index.html", "/lectures/"):
        st_r, _, _ = _http_get(f"{base}{root_path}")
        record(f"DIRECT {root_path}", st_r != 200, f"status={st_r} (expected != 200)")

    # Negative token cases
    valid_tok, _ = mint_content_capability("cn-t5-l06", 1, ttl_seconds=120)
    expired_tok = _forge_token("cn-t5-l06", 1, int(time.time()) - 60, secret)
    wrong_secret_tok = _forge_token("cn-t5-l06", 1, int(time.time()) + 120, "x" * 40)
    wrong_note_tok, _ = mint_content_capability("fixture-assets", 1, ttl_seconds=120)
    wrong_ver_tok, _ = mint_content_capability("cn-t5-l06", 2, ttl_seconds=120)

    neg_cases = [
        ("TAMPERED", f"{base}/c/{valid_tok}tamper/lectures/cn-t5-l06/versions/1/index.html"),
        ("EXPIRED", f"{base}/c/{expired_tok}/lectures/cn-t5-l06/versions/1/index.html"),
        ("WRONG_SECRET", f"{base}/c/{wrong_secret_tok}/lectures/cn-t5-l06/versions/1/index.html"),
        ("WRONG_NOTE", f"{base}/c/{wrong_note_tok}/lectures/cn-t5-l06/versions/1/index.html"),
        ("WRONG_VERSION", f"{base}/c/{wrong_ver_tok}/lectures/cn-t5-l06/versions/1/index.html"),
    ]
    for label, url in neg_cases:
        st_n, _, _ = _http_get(url)
        record(label, st_n == 403, f"status={st_n} (expected 403)")

    failed = 0
    for name, ok, detail in results:
        tag = "PASS" if ok else "FAIL"
        if not ok:
            failed += 1
        print(f"[{tag}] {name:<48} {detail}")

    print(f"\nSummary: {len(results) - failed}/{len(results)} passed, {failed} failed.")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare and probe live wrangler dev Worker.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare")
    probe_p = sub.add_parser("probe")
    probe_p.add_argument("--base", default="http://127.0.0.1:8787")
    probe_p.add_argument("--secret", required=True)
    args = parser.parse_args()

    if args.cmd == "prepare":
        return cmd_prepare()
    return cmd_probe(args.base, args.secret)


if __name__ == "__main__":
    raise SystemExit(main())
