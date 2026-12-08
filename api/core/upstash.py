"""Unified Upstash Redis REST client (sync & async) using pooled httpx clients."""
import logging
import threading
from typing import Any, List, Optional
import httpx
from fastapi import HTTPException

from api.core.config import settings

logger = logging.getLogger("api.core.upstash")

_CLIENT_LIMITS = httpx.Limits(max_connections=20, max_keepalive_connections=10)
_sync_client: Optional[httpx.Client] = None
_async_client: Optional[httpx.AsyncClient] = None
_sync_client_lock = threading.Lock()


def _get_sync_client() -> httpx.Client:
    global _sync_client
    if _sync_client is not None and not _sync_client.is_closed:
        return _sync_client
    with _sync_client_lock:
        if _sync_client is None or _sync_client.is_closed:
            _sync_client = httpx.Client(limits=_CLIENT_LIMITS)
        return _sync_client


def _get_async_client() -> httpx.AsyncClient:
    global _async_client
    if _async_client is None or _async_client.is_closed:
        _async_client = httpx.AsyncClient(limits=_CLIENT_LIMITS)
    return _async_client


async def close_upstash_clients() -> None:
    """Closes pooled Upstash sync and async HTTP clients cleanly during shutdown."""
    global _sync_client, _async_client
    with _sync_client_lock:
        if _sync_client is not None and not _sync_client.is_closed:
            _sync_client.close()
        _sync_client = None
    if _async_client is not None and not _async_client.is_closed:
        await _async_client.aclose()
    _async_client = None


def is_upstash_configured() -> bool:
    return bool(
        (settings.UPSTASH_REDIS_REST_URL or "").strip()
        and (settings.UPSTASH_REDIS_REST_TOKEN or "").strip()
    )


def _auth_headers() -> dict:
    return {"Authorization": f"Bearer {settings.UPSTASH_REDIS_REST_TOKEN}"}


def upstash_exec(cmd: list, timeout: float = 3.0, raise_on_error: bool = False) -> Any:
    """
    Executes a single Redis command synchronously via Upstash REST API.
    Logs quota exhaustion/HTTP errors via _raise_on_upstash_http_error.
    """
    if not is_upstash_configured():
        return None
    url = f"{settings.UPSTASH_REDIS_REST_URL.rstrip('/')}/"
    try:
        client = _get_sync_client()
        resp = client.post(url, json=cmd, headers=_auth_headers(), timeout=timeout)
        return _parse_command_response(resp)
    except HTTPException:
        if raise_on_error:
            raise
    except Exception as exc:
        logger.warning("Upstash command error: %s", exc)
        if raise_on_error:
            raise HTTPException(
                status_code=503,
                detail="Rate limit service temporarily unavailable. Please try again shortly.",
            )
    return None


def _raise_on_upstash_http_error(resp: httpx.Response) -> None:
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
    _raise_on_upstash_http_error(resp)
    return []


def _parse_command_response(resp: httpx.Response) -> Any:
    if resp.status_code == 200:
        data = resp.json()
        if isinstance(data, dict) and "error" in data:
            logger.error("Upstash command error: %s", data["error"])
            raise RuntimeError(f"Upstash command error: {data['error']}")
        return data.get("result") if isinstance(data, dict) else data
    _raise_on_upstash_http_error(resp)
    return None


async def _post_upstash_async(path_suffix: str, payload: Any, parser, timeout: float = 5.0) -> Any:
    url = f"{settings.UPSTASH_REDIS_REST_URL.rstrip('/')}{path_suffix}"
    try:
        client = _get_async_client()
        resp = await client.post(url, json=payload, headers=_auth_headers(), timeout=timeout)
        return parser(resp)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Upstash Redis request error: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Rate limit service temporarily unavailable. Please try again shortly.",
        )


def _post_upstash_sync(path_suffix: str, payload: Any, parser, timeout: float = 5.0) -> Any:
    url = f"{settings.UPSTASH_REDIS_REST_URL.rstrip('/')}{path_suffix}"
    try:
        client = _get_sync_client()
        resp = client.post(url, json=payload, headers=_auth_headers(), timeout=timeout)
        return parser(resp)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Upstash Redis request error: %s", exc)
        raise HTTPException(
            status_code=503,
            detail="Rate limit service temporarily unavailable. Please try again shortly.",
        )


async def post_upstash_command_async(command: List[Any], timeout: float = 5.0) -> Any:
    """Executes a single Upstash REST Redis command asynchronously. Raises 503 on failure/quota."""
    return await _post_upstash_async("/", command, _parse_command_response, timeout=timeout)


def post_upstash_command_sync(command: List[Any], timeout: float = 5.0) -> Any:
    """Executes a single Upstash REST Redis command synchronously. Raises 503 on failure/quota."""
    return _post_upstash_sync("/", command, _parse_command_response, timeout=timeout)


async def post_upstash_pipeline_async(commands: List[List[str]], timeout: float = 5.0) -> List[Any]:
    """Executes an Upstash REST pipeline asynchronously. Raises 503 on failure/quota."""
    return await _post_upstash_async("/pipeline", commands, _parse_pipeline_response, timeout=timeout)


def post_upstash_pipeline_sync(commands: List[List[str]], timeout: float = 5.0) -> List[Any]:
    """Synchronous Upstash REST pipeline for legacy sync callers. Raises 503 on failure/quota."""
    return _post_upstash_sync("/pipeline", commands, _parse_pipeline_response, timeout=timeout)
