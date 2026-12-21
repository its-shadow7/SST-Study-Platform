"""Tests for versioned lecture storage, capability tokens, content gateway, and rollback."""

import hashlib
import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from api.content_gateway import content_app
from api.core.config import settings
from api.core.content_capability import mint_content_capability, verify_content_capability
from api.core.database import in_memory_store
from api.index import app
from api.storage import (
    BundleValidationError,
    LocalFilesystemStorage,
    S3CompatibleStorage,
    StorageSecurityError,
    publish_bundle_to_storage,
    sanitize_storage_key,
)


def _create_sample_dist(dist_dir, note_id="test-html-lec", html_body="<h1>Hello</h1>"):
    dist_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "assets").mkdir(exist_ok=True)

    html_bytes = html_body.encode("utf-8")
    js_bytes = b"console.log('lecture');"
    (dist_dir / "index.html").write_bytes(html_bytes)
    (dist_dir / "assets" / "main.js").write_bytes(js_bytes)

    files = [
        {"path": "assets/main.js", "bytes": len(js_bytes), "sha256": hashlib.sha256(js_bytes).hexdigest()},
        {"path": "index.html", "bytes": len(html_bytes), "sha256": hashlib.sha256(html_bytes).hexdigest()},
    ]
    files.sort(key=lambda x: x["path"])
    bundle_hasher = hashlib.sha256()
    for f in files:
        bundle_hasher.update(f"{f['path']}:{f['bytes']}:{f['sha256']}\n".encode("utf-8"))

    manifest = {
        "schema_version": 1,
        "note_id": note_id,
        "title": "Sample HTML Lecture",
        "subject_code": "CN",
        "term": "Term 5",
        "bridge_protocol_version": 1,
        "entry_file": "index.html",
        "bundle_checksum": bundle_hasher.hexdigest(),
        "files": files,
    }
    (dist_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def test_local_storage_and_path_traversal_protection(tmp_path):
    storage = LocalFilesystemStorage(tmp_path)
    storage.put_object("lectures/cn-t5-l06/versions/1/index.html", b"<html>ok</html>")
    assert storage.exists("lectures/cn-t5-l06/versions/1/index.html")
    assert storage.get_object("lectures/cn-t5-l06/versions/1/index.html") == b"<html>ok</html>"
    assert storage.list_prefix("lectures/cn-t5-l06/versions/1") == [
        "lectures/cn-t5-l06/versions/1/index.html"
    ]

    for bad_key in ("../secret.txt", "/etc/passwd", "lectures/../../x", "a\\b.txt", "a\x00b"):
        with pytest.raises(StorageSecurityError):
            sanitize_storage_key(bad_key)
        with pytest.raises(StorageSecurityError):
            storage.get_object(bad_key)


def test_s3_compatible_storage_sigv4_signing(monkeypatch):
    captured = {}

    class FakeResp:
        def __init__(self, status_code, content=b""):
            self.status_code = status_code
            self.content = content

    def fake_request(method, url, headers=None, data=None, timeout=None, allow_redirects=True):
        captured["method"] = method
        captured["url"] = url
        captured["headers"] = headers
        captured["data"] = data
        captured["timeout"] = timeout
        captured["allow_redirects"] = allow_redirects
        return FakeResp(200, b"ok")

    s3 = S3CompatibleStorage(
        endpoint_url="https://r2.example.invalid/custom-prefix/",
        bucket="sst-lectures private",
        access_key_id="AKIA_TEST",
        secret_access_key="SECRET_TEST",
    )
    monkeypatch.setattr(s3._session, "request", fake_request)
    s3.put_object("lectures/cn-t5-l06/versions/1/index.html", b"<h1>Hi</h1>", content_type="text/html")
    assert captured["method"] == "PUT"
    assert "AWS4-HMAC-SHA256" in captured["headers"]["Authorization"]
    assert "x-amz-content-sha256" in captured["headers"]
    assert captured["allow_redirects"] is False
    assert isinstance(captured["timeout"], tuple) and len(captured["timeout"]) == 2
    assert "/custom-prefix/sst-lectures%20private/lectures/cn-t5-l06/versions/1/index.html" in captured["url"]

    # Paginated list_prefix with NextContinuationToken & / prefix boundary
    pages = [
        FakeResp(
            200,
            (
                b'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                b"<IsTruncated>true</IsTruncated>"
                b"<NextContinuationToken>tok_page_2</NextContinuationToken>"
                b"<Contents><Key>lectures/cn-t5-l06/versions/1/index.html</Key></Contents>"
                b"<Contents><Key>lectures/cn-t5-l06/versions/10/index.html</Key></Contents>"
                b"</ListBucketResult>"
            ),
        ),
        FakeResp(
            200,
            (
                b'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                b"<IsTruncated>false</IsTruncated>"
                b"<Contents><Key>lectures/cn-t5-l06/versions/1/assets/main.js</Key></Contents>"
                b"</ListBucketResult>"
            ),
        ),
    ]
    list_urls = []

    def fake_list_request(method, url, headers=None, data=None, timeout=None, allow_redirects=True):
        list_urls.append(url)
        return pages.pop(0)

    monkeypatch.setattr(s3._session, "request", fake_list_request)
    listed = s3.list_prefix("lectures/cn-t5-l06/versions/1")
    assert listed == [
        "lectures/cn-t5-l06/versions/1/assets/main.js",
        "lectures/cn-t5-l06/versions/1/index.html",
    ]
    assert len(list_urls) == 2
    assert "continuation-token=tok_page_2" in list_urls[1]


def test_publish_bundle_validation_and_immutability(tmp_path):
    storage = LocalFilesystemStorage(tmp_path / "store")
    dist_v1 = tmp_path / "dist_v1"
    _create_sample_dist(dist_v1, note_id="test-html-lec")

    v1 = publish_bundle_to_storage(storage, "test-html-lec", dist_v1, version=1, created_by="admin")
    assert v1["version"] == 1
    assert storage.exists("lectures/test-html-lec/versions/1/index.html")
    assert storage.exists("lectures/test-html-lec/versions/1/assets/main.js")

    # Overwriting same immutable version must fail
    with pytest.raises(BundleValidationError):
        publish_bundle_to_storage(storage, "test-html-lec", dist_v1, version=1)

    # Tampered bundle file must fail checksum verification
    (dist_v1 / "index.html").write_bytes(b"<h1>Tampered</h1>")
    with pytest.raises(BundleValidationError):
        publish_bundle_to_storage(storage, "test-html-lec", dist_v1, version=2)


def test_bundle_containment_and_symlink_rejection(tmp_path, monkeypatch):
    """Bundle verification rejects traversal, symlink components, and out-of-root targets."""
    import json
    from api.storage.bundles import _resolve_contained_file, verify_built_bundle

    dist_dir = tmp_path / "dist_sym"
    _create_sample_dist(dist_dir, note_id="test-sym-lec")

    # Reject traversal paths in manifest
    manifest_path = dist_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"].append({"path": "../outside.txt", "bytes": 4, "sha256": "0" * 64})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(BundleValidationError):
        verify_built_bundle(dist_dir, expected_note_id="test-sym-lec")

    # Reset clean bundle and test symlink rejection (both real OS symlink if permitted & mocked Path.is_symlink)
    dist_clean = tmp_path / "dist_clean"
    _create_sample_dist(dist_clean, note_id="test-sym-lec")
    outside_secret = tmp_path / "host_secret.txt"
    outside_secret.write_text("SECRET_ENV", encoding="utf-8")

    # Normal file resolves inside root cleanly
    resolved_index = _resolve_contained_file(dist_clean, "index.html")
    assert resolved_index == (dist_clean / "index.html").resolve()

    # Simulated symlink component check (works regardless of Windows symlink privilege)
    orig_is_symlink = type(dist_clean).is_symlink
    monkeypatch.setattr(
        type(dist_clean),
        "is_symlink",
        lambda self: self.name == "index.html" or orig_is_symlink(self),
    )
    with pytest.raises(BundleValidationError, match="Symlink rejected"):
        _resolve_contained_file(dist_clean, "index.html")


def test_content_capability_and_isolated_gateway(tmp_path, monkeypatch):
    storage_dir = tmp_path / "gw_store"
    storage = LocalFilesystemStorage(storage_dir)
    dist_v1 = tmp_path / "dist_v1"
    _create_sample_dist(dist_v1, note_id="test-gw-lec", html_body='<html><script src="./assets/main.js"></script></html>')
    publish_bundle_to_storage(storage, "test-gw-lec", dist_v1, version=1)

    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "LECTURE_STORAGE_LOCAL_DIR", str(storage_dir))

    token, _ = mint_content_capability("test-gw-lec", 1, ttl_seconds=120)
    assert verify_content_capability(token, "test-gw-lec", 1) is True
    assert verify_content_capability(token, "other-lec", 1) is False
    assert verify_content_capability(token, "test-gw-lec", 2) is False
    assert verify_content_capability(token + "tamper", "test-gw-lec", 1) is False

    gw_client = TestClient(content_app)

    # Serves index.html and relative assets under same prefix without 403
    res_html = gw_client.get(f"/c/{token}/lectures/test-gw-lec/versions/1/index.html")
    assert res_html.status_code == 200
    assert res_html.headers["x-content-type-options"] == "nosniff"
    assert res_html.headers["referrer-policy"] == "no-referrer"
    assert "private" in res_html.headers["cache-control"]
    assert "connect-src 'none'" in res_html.headers["content-security-policy"]

    res_js = gw_client.get(f"/c/{token}/lectures/test-gw-lec/versions/1/assets/main.js")
    assert res_js.status_code == 200
    assert b"lecture" in res_js.content

    # Rejects cross-lecture or traversal attempts
    assert gw_client.get(f"/c/{token}/lectures/other-lec/versions/1/index.html").status_code == 403
    assert gw_client.get(f"/c/{token}/lectures/test-gw-lec/versions/1/..%5Csecret").status_code in (403, 404)


def test_content_session_and_rollback_authorization(tmp_path, monkeypatch):
    storage_dir = tmp_path / "api_store"
    storage = LocalFilesystemStorage(storage_dir)
    dist1 = tmp_path / "d1"
    dist2 = tmp_path / "d2"
    _create_sample_dist(dist1, note_id="test-session-lec", html_body="<h1>v1</h1>")
    _create_sample_dist(dist2, note_id="test-session-lec", html_body="<h1>v2</h1>")
    v1 = publish_bundle_to_storage(storage, "test-session-lec", dist1, version=1)
    v2 = publish_bundle_to_storage(storage, "test-session-lec", dist2, version=2)

    in_memory_store.save_note({
        "schema_version": 2,
        "note_id": "test-session-lec",
        "term": "Term 5",
        "term_number": 5,
        "subject_code": "CN",
        "topic_title": "HTML Session Lecture",
        "summary": "Summary",
        "sections": [],
        "approval_status": "approved",
        "content_format": "html_package",
        "html_package": {
            "current_version": 2,
            "storage_prefix": v2["storage_prefix"],
            "entry_file": "index.html",
            "content_checksum": v2["checksum"],
            "bridge_protocol_version": 1,
            "versions": [v1, v2],
        },
        "last_updated": "2026-12-03T00:00:00Z",
    })

    try:
        client = TestClient(app)
        login_student = client.post("/api/auth/google", json={"id_token": "mock:stu.25bcs901@sst.scaler.com"})
        assert login_student.status_code == 200
        stu_csrf = login_student.json()["csrf_token"]

        # Student gets capability for active version 2
        sess_res = client.post(
            "/api/notes/test-session-lec/content-session",
            headers={"x-csrf-token": stu_csrf},
        )
        assert sess_res.status_code == 200
        body = sess_res.json()
        assert body["version"] == 2
        assert "/lectures/test-session-lec/versions/2/index.html" in body["entry_url"]

        # Student cannot preview non-active version or rollback
        assert (
            client.post(
                "/api/notes/test-session-lec/content-session?version=1",
                headers={"x-csrf-token": stu_csrf},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/notes/test-session-lec/versions/1/rollback",
                headers={"x-csrf-token": stu_csrf},
            ).status_code
            == 403
        )

        # Admin can roll back to immutable version 1
        admin_client = TestClient(app)
        login_admin = admin_client.post(
            "/api/auth/google",
            json={"id_token": "mock:special-admin@example.invalid"},
        )
        assert login_admin.status_code == 200
        adm_csrf = login_admin.json()["csrf_token"]

        rb = admin_client.post(
            "/api/notes/test-session-lec/versions/1/rollback",
            headers={"x-csrf-token": adm_csrf},
        )
        assert rb.status_code == 200
        assert rb.json()["current_version"] == 1
        assert storage.exists("lectures/test-session-lec/versions/2/index.html")
    finally:
        in_memory_store.delete_note("test-session-lec")


def test_storage_and_gateway_hardening_regressions(tmp_path, monkeypatch):
    import os
    from api.storage import get_content_storage

    # 1. LocalFilesystemStorage rejects intermediate symlinks
    storage_root = tmp_path / "local_sec"
    local_store = LocalFilesystemStorage(storage_root)
    orig_is_symlink = type(storage_root).is_symlink
    with monkeypatch.context() as mp:
        mp.setattr(
            type(storage_root),
            "is_symlink",
            lambda self: self.name == "evil_dir" or orig_is_symlink(self),
        )
        with pytest.raises(StorageSecurityError, match="Symlink rejected"):
            local_store.put_object("evil_dir/index.html", b"bad")

    # 2. get_content_storage caches S3CompatibleStorage per configuration
    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "s3")
    monkeypatch.setattr(settings, "LECTURE_S3_ENDPOINT", "https://r2-cache.example.invalid")
    monkeypatch.setattr(settings, "LECTURE_S3_BUCKET", "bkt-cache")
    monkeypatch.setattr(settings, "LECTURE_S3_ACCESS_KEY_ID", "ak1")
    monkeypatch.setattr(settings, "LECTURE_S3_SECRET_ACCESS_KEY", "sk1")
    s3_a = get_content_storage()
    s3_b = get_content_storage()
    assert s3_a is s3_b
    monkeypatch.setattr(settings, "LECTURE_S3_BUCKET", "bkt-cache-2")
    s3_c = get_content_storage()
    assert s3_c is not s3_a

    # 3. content_capability enforces VERCEL_ENV=production & 32-char secret
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "CONTENT_CAPABILITY_SECRET", "too-short")
    with pytest.raises(RuntimeError, match="32 characters"):
        mint_content_capability("lec-1", 1)
    monkeypatch.delenv("VERCEL_ENV", raising=False)

    # 4. content_gateway HEAD support, CONTENT_ORIGIN-based CSP, TTL-capped Cache-Control, prod HSTS
    gw_dir = tmp_path / "gw_hardening"
    gw_store = LocalFilesystemStorage(gw_dir)
    dist1 = tmp_path / "d_hard1"
    dist2 = tmp_path / "d_hard2"
    _create_sample_dist(dist1, note_id="gw-hard-lec", html_body="<h1>v1</h1>")
    _create_sample_dist(dist2, note_id="gw-hard-lec", html_body="<h1>v2</h1>")
    v1 = publish_bundle_to_storage(gw_store, "gw-hard-lec", dist1, version=1)
    v1["entry_file"] = "custom-v1.html"
    v1["bridge_protocol_version"] = 2
    v2 = publish_bundle_to_storage(gw_store, "gw-hard-lec", dist2, version=2)

    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "LECTURE_STORAGE_LOCAL_DIR", str(gw_dir))
    monkeypatch.setattr(settings, "CONTENT_ORIGIN", "https://content-canon.example.dev/ignored-path")
    monkeypatch.setattr(settings, "APP_ORIGIN", "https://app-canon.example.dev/ignored-path")
    monkeypatch.setattr(settings, "CONTENT_CAPABILITY_SECRET", "x" * 40)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    short_tok, _ = mint_content_capability("gw-hard-lec", 1, ttl_seconds=40)
    gw_client = TestClient(content_app)

    head_res = gw_client.head(
        f"/c/{short_tok}/lectures/gw-hard-lec/versions/1/index.html",
        headers={"Host": "evil-attacker-host.invalid"},
    )
    assert head_res.status_code == 200
    assert head_res.content == b""
    assert int(head_res.headers["content-length"]) > 0
    assert "max-age=31536000" in head_res.headers["strict-transport-security"]
    csp = head_res.headers["content-security-policy"]
    assert "https://content-canon.example.dev/c/" in csp
    assert "evil-attacker-host.invalid" not in csp
    assert "frame-ancestors https://app-canon.example.dev" in csp
    assert "base-uri 'none'" in csp
    assert "frame-src 'none'" in csp
    assert "sandbox allow-scripts" in csp
    cc = head_res.headers["cache-control"]
    assert cc.startswith("private, max-age=")
    assert int(cc.split("max-age=")[1]) <= 40

    # 5. content-session version preview returns version-specific metadata + Cache-Control: no-store
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)
    in_memory_store.save_note({
        "schema_version": 2,
        "note_id": "gw-hard-lec",
        "term": "Term 5",
        "term_number": 5,
        "subject_code": "CN",
        "topic_title": "Preview Meta Test",
        "summary": "Summary",
        "sections": [],
        "approval_status": "approved",
        "content_format": "html_package",
        "html_package": {
            "current_version": 2,
            "storage_prefix": v2["storage_prefix"],
            "entry_file": "index.html",
            "content_checksum": v2["checksum"],
            "bridge_protocol_version": 1,
            "versions": [v1, v2],
        },
        "last_updated": "2026-12-03T00:00:00Z",
    })
    try:
        admin_client = TestClient(app)
        adm = admin_client.post("/api/auth/google", json={"id_token": "mock:special-admin@example.invalid"})
        adm_csrf = adm.json()["csrf_token"]
        preview = admin_client.post(
            "/api/notes/gw-hard-lec/content-session?version=1",
            headers={"x-csrf-token": adm_csrf},
        )
        assert preview.status_code == 200
        assert preview.headers.get("cache-control") == "no-store"
        p_data = preview.json()
        assert p_data["version"] == 1
        assert p_data["bridge_protocol_version"] == 2
        assert p_data["content_checksum"] == v1["checksum"]
        assert "/versions/1/custom-v1.html" in p_data["entry_url"]
    finally:
        in_memory_store.delete_note("gw-hard-lec")
        os.environ.pop("VERCEL_ENV", None)


def test_s3_canonical_host_sigv4_and_idempotent_retry(monkeypatch):
    """Canonicalizes Host (lowercase, default port stripped) in SigV4 and avoids blind PUT retries."""
    from types import SimpleNamespace
    from api.storage.s3 import S3CompatibleStorage

    monkeypatch.setattr("api.storage.s3.time.sleep", lambda *_a, **_k: None)
    storage = S3CompatibleStorage(
        endpoint_url="https://R2.Example.COM:443",
        bucket="sst-private",
        access_key_id="AKID",
        secret_access_key="SECRET",
    )
    calls = []

    class _FakeSession:
        def request(self, method, url, headers, data, timeout, allow_redirects):
            calls.append((method, url, headers))
            if method == "GET" and len(calls) == 1:
                return SimpleNamespace(status_code=503, content=b"")
            if method == "PUT":
                return SimpleNamespace(status_code=503, content=b"")
            return SimpleNamespace(status_code=200, content=b"ok")

    storage._get_session = lambda: _FakeSession()
    assert storage.get_object("lectures/cn/v1/index.html") == b"ok"
    assert len(calls) == 2
    assert calls[0][1] == "https://r2.example.com/sst-private/lectures/cn/v1/index.html"
    assert calls[0][2]["Host"] == "r2.example.com"
    assert ":443" not in calls[0][2]["Host"]

    calls.clear()
    with pytest.raises(RuntimeError, match="S3 PUT"):
        storage.put_object("lectures/cn/v1/index.html", b"hello")
    assert len(calls) == 1
