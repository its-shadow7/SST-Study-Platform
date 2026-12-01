"""Unified Upstash Redis REST client (sync & async) using httpx."""
import logging
from typing import Any, List
import httpx
from fastapi import HTTPException

from api.core.config import settings

logger = logging.getLogger("api.core.upstash")


def is_upstash_configured() -> bool:
    return bool(settings.UPSTASH_REDIS_REST_URL and settings.UPSTASH_REDIS_REST_TOKEN)


def _auth_headers() -> dict:
    return {"Authorization": f"Bearer {settings.UPSTASH_REDIS_REST_TOKEN}"}


def upstash_exec(cmd: list, timeout: float = 3.0) -> Any:
    """Executes a single Redis command synchronously via Upstash REST API."""
    if not is_upstash_configured():
        return None
    url = f"{settings.UPSTASH_REDIS_REST_URL.rstrip('/')}/"
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, json=cmd, headers=_auth_headers())
        if resp.status_code == 200:
            return resp.json().get("result")
    except Exception as exc:
        logger.warning("Upstash command error: %s", exc)
    return None


def _parse_pipeline_response(resp: httpx.Response) -> List[Any]:
    if resp.status_code == 200:
        data = resp.json()
        if isinstance(data, list):
            for idx, item in enumerate(data):
                if isinstance(item, dict) and "error" in item:
                    logger.error("Upstash pipeline command %d error: %s", idx, item["error"])
                    raise RuntimeError(f"Upstash command error: {item['error']}")
            return data
        return []
    if resp.status_code == 429 or "quota" in resp.text.lower() or "limit exceeded" in resp.text.lower():
        logger.critical(
            "UPSTASH REDIS QUOTA EXCEEDED: status=%d, body=%s. Enforcing fail-closed 503.",
            resp.status_code,
            resp.text,
        )
        raise HTTPException(
            status_code=503,
            detail="Rate limit service temporarily unavailable due to upstream quota exhaustion. Please try again shortly.",
        )
    logger.error("Upstash response error: status=%d, body=%s", resp.status_code, resp.text)
    raise RuntimeError(f"Upstash status {resp.status_code}")


async def post_upstash_pipeline_async(commands: List[List[str]], timeout: float = 5.0) -> List[Any]:
    """Executes an Upstash REST pipeline asynchronously. Raises 503 on failure/quota."""
    url = f"{settings.UPSTASH_REDIS_REST_URL.rstrip('/')}/pipeline"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, json=commands, headers=_auth_headers())
        return _parse_pipeline_response(resp)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Upstash Redis pipeline error: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Rate limit service temporarily unavailable. Please try again shortly.",
        )


def post_upstash_pipeline_sync(commands: List[List[str]], timeout: float = 5.0) -> List[Any]:
    """Synchronous Upstash REST pipeline for legacy sync callers. Raises 503 on failure/quota."""
    url = f"{settings.UPSTASH_REDIS_REST_URL.rstrip('/')}/pipeline"
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, json=commands, headers=_auth_headers())
        return _parse_pipeline_response(resp)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Upstash Redis pipeline error: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Rate limit service temporarily unavailable. Please try again shortly.",
        )
