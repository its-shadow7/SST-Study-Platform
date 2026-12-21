"""S3-compatible (Cloudflare R2 / AWS S3) adapter using lightweight AWS SigV4 over `requests`."""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from datetime import datetime, timezone
from typing import List, Optional, Set
from urllib.parse import quote, urlparse
import xml.etree.ElementTree as ET

import requests
from requests.adapters import HTTPAdapter

from api.storage.base import sanitize_storage_key

_RETRYABLE_IDEMPOTENT_STATUSES = frozenset({429, 500, 502, 503, 504})


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    return _sign(k_service, "aws4_request")


class S3CompatibleStorage:
    """Private S3/R2 object storage adapter using path-style SigV4 requests."""

    def __init__(
        self,
        endpoint_url: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        region: str = "auto",
        timeout_seconds: float = 15.0,
    ):
        if not (endpoint_url and bucket and access_key_id and secret_access_key):
            raise ValueError("S3CompatibleStorage requires endpoint_url, bucket, access_key_id, and secret_access_key.")
        self._endpoint = endpoint_url.rstrip("/")
        self._bucket = bucket.strip("/")
        self._access_key_id = access_key_id
        self._secret_access_key = secret_access_key
        self._region = region or "auto"
        self._timeout = float(timeout_seconds)
        self._init_thread_id = threading.get_ident()
        self._session = self._build_session()
        self._session_local = threading.local()

    @staticmethod
    def _build_session() -> requests.Session:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=10, pool_maxsize=20, max_retries=0)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        return sess

    def _get_session(self) -> requests.Session:
        if threading.get_ident() == self._init_thread_id:
            return self._session
        sess = getattr(self._session_local, "session", None)
        if sess is None:
            sess = self._build_session()
            self._session_local.session = sess
        return sess

    @staticmethod
    def _canonical_host(parsed) -> str:
        hostname = (parsed.hostname or "").lower()
        if ":" in hostname and not hostname.startswith("["):
            hostname = f"[{hostname}]"
        try:
            port = parsed.port
        except ValueError:
            return parsed.netloc.lower()
        scheme = (parsed.scheme or "https").lower()
        if port is not None and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
            return f"{hostname}:{port}"
        return hostname

    def _request(
        self,
        method: str,
        key: str = "",
        query_params: Optional[dict] = None,
        body: bytes = b"",
        content_type: Optional[str] = None,
    ) -> requests.Response:
        upper_method = method.upper()
        clean_key = sanitize_storage_key(key) if key else ""
        parsed = urlparse(self._endpoint)
        scheme = (parsed.scheme or "https").lower()
        host = self._canonical_host(parsed)
        base_path = parsed.path.rstrip("/")
        encoded_bucket = quote(self._bucket, safe="")
        if clean_key:
            encoded_key = quote(clean_key, safe="/")
            canonical_uri = f"{base_path}/{encoded_bucket}/{encoded_key}"
        else:
            canonical_uri = f"{base_path}/{encoded_bucket}"
        url = f"{scheme}://{host}{canonical_uri}"

        canonical_query = ""
        if query_params:
            canonical_query = "&".join(
                f"{quote(str(k), safe='')}={quote(str(v), safe='')}"
                for k, v in sorted(query_params.items())
            )
            url = f"{url}?{canonical_query}"

        payload_hash = hashlib.sha256(body).hexdigest()
        connect_timeout = min(5.0, self._timeout)
        max_attempts = 3 if upper_method in ("GET", "HEAD") else 1
        session = self._get_session()

        for attempt in range(max_attempts):
            now = datetime.now(timezone.utc)
            amz_date = now.strftime("%Y%m%dT%H%M%SZ")
            date_stamp = now.strftime("%Y%m%d")

            headers_map = {
                "host": host,
                "x-amz-content-sha256": payload_hash,
                "x-amz-date": amz_date,
            }
            if content_type:
                headers_map["content-type"] = content_type

            signed_headers = ";".join(sorted(headers_map.keys()))
            canonical_headers = "".join(f"{k}:{headers_map[k]}\n" for k in sorted(headers_map.keys()))
            canonical_request = "\n".join(
                [
                    upper_method,
                    canonical_uri,
                    canonical_query,
                    canonical_headers,
                    signed_headers,
                    payload_hash,
                ]
            )
            credential_scope = f"{date_stamp}/{self._region}/s3/aws4_request"
            string_to_sign = "\n".join(
                [
                    "AWS4-HMAC-SHA256",
                    amz_date,
                    credential_scope,
                    hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
                ]
            )
            signing_key = _signing_key(self._secret_access_key, date_stamp, self._region)
            signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

            auth_header = (
                f"AWS4-HMAC-SHA256 Credential={self._access_key_id}/{credential_scope}, "
                f"SignedHeaders={signed_headers}, Signature={signature}"
            )
            req_headers = {
                "Host": host,
                "x-amz-date": amz_date,
                "x-amz-content-sha256": payload_hash,
                "Authorization": auth_header,
            }
            if content_type:
                req_headers["Content-Type"] = content_type

            try:
                resp = session.request(
                    method=upper_method,
                    url=url,
                    headers=req_headers,
                    data=body if body else None,
                    timeout=(connect_timeout, self._timeout),
                    allow_redirects=False,
                )
            except requests.RequestException:
                if attempt + 1 >= max_attempts:
                    raise
                time.sleep(min(1.0, 0.2 * (2 ** attempt)))
                continue

            if resp.status_code in _RETRYABLE_IDEMPOTENT_STATUSES and attempt + 1 < max_attempts:
                time.sleep(min(1.0, 0.2 * (2 ** attempt)))
                continue
            return resp

        raise RuntimeError(f"S3 {upper_method} failed after retries.")

    def put_object(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        resp = self._request("PUT", key=key, body=data, content_type=content_type)
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"S3 PUT {key} failed with status {resp.status_code}")

    def get_object(self, key: str) -> Optional[bytes]:
        resp = self._request("GET", key=key)
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise RuntimeError(f"S3 GET {key} failed with status {resp.status_code}")
        return resp.content

    def exists(self, key: str) -> bool:
        resp = self._request("HEAD", key=key)
        if resp.status_code == 404:
            return False
        if resp.status_code != 200:
            raise RuntimeError(f"S3 HEAD {key} failed with status {resp.status_code}")
        return True

    def delete_object(self, key: str) -> None:
        resp = self._request("DELETE", key=key)
        if resp.status_code not in (200, 204, 404):
            raise RuntimeError(f"S3 DELETE {key} failed with status {resp.status_code}")

    def list_prefix(self, prefix: str) -> List[str]:
        clean_prefix = sanitize_storage_key(prefix.rstrip("/")) if prefix.strip("/") else ""
        query_prefix = f"{clean_prefix}/" if clean_prefix else ""
        keys: List[str] = []
        continuation_token: Optional[str] = None
        seen_tokens: Set[str] = set()

        while True:
            params = {"list-type": "2", "prefix": query_prefix}
            if continuation_token:
                params["continuation-token"] = continuation_token
            resp = self._request("GET", query_params=params)
            if resp.status_code != 200:
                raise RuntimeError(f"S3 ListObjectsV2 failed with status {resp.status_code}")

            root = ET.fromstring(resp.content)
            is_truncated = False
            next_token: Optional[str] = None
            for elem in root.iter():
                if elem.tag.endswith("Key") and elem.text:
                    key_text = elem.text
                    if (
                        not clean_prefix
                        or key_text == clean_prefix
                        or key_text.startswith(f"{clean_prefix}/")
                    ):
                        keys.append(key_text)
                elif elem.tag.endswith("IsTruncated") and elem.text:
                    is_truncated = elem.text.strip().lower() == "true"
                elif elem.tag.endswith("NextContinuationToken") and elem.text:
                    next_token = elem.text.strip()

            if not is_truncated or not next_token or next_token in seen_tokens:
                break
            seen_tokens.add(next_token)
            continuation_token = next_token

        return sorted(keys)
