"""
Standalone separate-origin content gateway for serving immutable HTML lecture bundles.

Run locally on http://127.0.0.1:8001:
    uvicorn api.content_gateway:content_app --reload --port 8001
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response, status

from api.core.config import settings
from api.core.content_capability import verify_content_capability
from api.storage import StorageSecurityError, get_content_storage, sanitize_storage_key

content_app = FastAPI(title="SST Study Platform — Isolated Content Gateway")

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_FORBIDDEN_SEGMENT_NAMES = {"_headers", "_redirects", "_worker.js", ".assetsignore"}


def _guess_media_type(asset_path: str) -> str:
    ext = Path(asset_path).suffix.lower()
    overrides = {
        ".html": "text/html; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
    }
    if ext in overrides:
        return overrides[ext]
    guessed, _ = mimetypes.guess_type(asset_path)
    return guessed or "application/octet-stream"


@content_app.get("/health")
def gateway_health():
    return {"status": "ok", "service": "sst-content-gateway"}


@content_app.options("/c/{token}/lectures/{note_id}/versions/{version}/{asset_path:path}")
def preflight_lecture_asset(
    token: str,
    note_id: str,
    version: int,
    asset_path: str,
):
    return Response(
        status_code=status.HTTP_204_NO_CONTENT,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Cross-Origin-Resource-Policy": "cross-origin",
        },
    )


@content_app.get("/c/{token}/lectures/{note_id}/versions/{version}/{asset_path:path}")
def serve_lecture_asset(
    token: str,
    note_id: str,
    version: int,
    asset_path: str,
    request: Request,
):
    clean_id = note_id.lower().strip()
    if not verify_content_capability(token, expected_note_id=clean_id, expected_version=version):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid, expired, or scope-mismatched content capability.",
        )

    rel_asset = asset_path.strip() or "index.html"
    segments = rel_asset.split("/")
    if any(
        not seg or seg in (".", "..") or not _SAFE_SEGMENT_RE.match(seg) or seg in _FORBIDDEN_SEGMENT_NAMES
        for seg in segments
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unsafe asset path segment.")
    try:
        safe_key = sanitize_storage_key(f"lectures/{clean_id}/versions/{version}/{rel_asset}")
    except StorageSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    storage = get_content_storage()
    content = storage.get_object(safe_key)
    if content is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found.")

    origin = str(request.base_url).rstrip("/")
    prefix_url = f"{origin}/c/{token}/lectures/{clean_id}/versions/{version}/"
    app_origin = (settings.APP_ORIGIN or "http://localhost:5173").rstrip("/")
    csp = (
        f"default-src {prefix_url}; "
        f"script-src {prefix_url}; "
        f"style-src {prefix_url} 'unsafe-inline'; "
        f"img-src {prefix_url} data: blob:; "
        f"font-src {prefix_url} data:; "
        f"connect-src 'none'; "
        f"object-src 'none'; "
        f"base-uri 'self'; "
        f"form-action 'none'; "
        f"frame-ancestors {app_origin};"
    )

    return Response(
        content=content,
        media_type=_guess_media_type(rel_asset),
        headers={
            "Access-Control-Allow-Origin": "*",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Cache-Control": "private, max-age=300",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": csp,
        },
    )
