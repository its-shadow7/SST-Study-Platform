"""Unified sliding-window rate limiter supporting Upstash Redis (async/sync) and in-memory fallback."""
import hashlib
import logging
import os
import secrets
import threading
import time
from collections import defaultdict
from typing import Any, List
from fastapi import HTTPException, Request, status

from api.core.config import settings
from api.core.upstash import (
    is_upstash_configured,
    post_upstash_command_async,
    post_upstash_command_sync,
)

logger = logging.getLogger("api.core.rate_limiter")

_local_rate_limit_store = defaultdict(list)
_local_rate_limit_lock = threading.Lock()

# Atomic Redis Lua sliding-window check-and-insert: only adds timestamp if under limit.
_SLIDING_WINDOW_LUA_SCRIPT = """
redis.call("ZREMRANGEBYSCORE", KEYS[1], "0", ARGV[1])
local count = redis.call("ZCARD", KEYS[1])
if count >= tonumber(ARGV[2]) then
    return 0
end
redis.call("ZADD", KEYS[1], ARGV[3], ARGV[4])
redis.call("EXPIRE", KEYS[1], tonumber(ARGV[5]))
return 1
""".strip()


def _is_production() -> bool:
    return (
        getattr(settings, "ENVIRONMENT", "").lower() == "production"
        or os.getenv("VERCEL_ENV", "").lower() == "production"
    )


def get_client_ip(request: Request) -> str:
    """Extracts real client IP from Vercel proxy metadata (on Vercel) or socket peer."""
    if os.getenv("VERCEL"):
        vercel_ip = request.headers.get("x-vercel-forwarded-for")
        if vercel_ip:
            return vercel_ip.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"


def _build_sliding_window_eval_command(key: str, max_requests: int, window_seconds: int) -> List[Any]:
    now_ts = int(time.time() * 1000)
    window_start = now_ts - (window_seconds * 1000)
    member = f"{now_ts}:{secrets.token_hex(6)}"
    return [
        "EVAL",
        _SLIDING_WINDOW_LUA_SCRIPT,
        1,
        key,
        str(window_start),
        str(max_requests),
        str(now_ts),
        member,
        str(window_seconds + 5),
    ]


async def check_upstash_rate_limit_async(key: str, max_requests: int, window_seconds: int) -> bool:
    command = _build_sliding_window_eval_command(key, max_requests, window_seconds)
    result = await post_upstash_command_async(command)
    return int(result) == 1 if result is not None else False


def check_upstash_rate_limit(key: str, max_requests: int, window_seconds: int) -> bool:
    command = _build_sliding_window_eval_command(key, max_requests, window_seconds)
    result = post_upstash_command_sync(command)
    return int(result) == 1 if result is not None else False


def check_in_memory_rate_limit(key: str, max_requests: int, window_seconds: int) -> bool:
    """Thread-safe sliding window limiter in memory for local development."""
    now = time.time()
    cutoff = now - window_seconds

    with _local_rate_limit_lock:
        if len(_local_rate_limit_store) > 2000:
            stale_keys = [
                k for k, v in _local_rate_limit_store.items() if not v or max(v) <= cutoff
            ]
            for stale_key in stale_keys:
                _local_rate_limit_store.pop(stale_key, None)

        timestamps = [ts for ts in _local_rate_limit_store.get(key, []) if ts > cutoff]
        if len(timestamps) >= max_requests:
            if timestamps:
                _local_rate_limit_store[key] = timestamps
            else:
                _local_rate_limit_store.pop(key, None)
            return False

        timestamps.append(now)
        _local_rate_limit_store[key] = timestamps
        return True


async def enforce_rate_limit(
    limiter_key: str,
    max_requests: int,
    window_seconds: int,
    detail: str,
) -> None:
    """
    Shared async rate-limit enforcement across all routes.
    Uses Upstash Redis when configured (fail-closed 503 in production),
    and falls back to in-memory sliding window in local development.
    """
    is_prod = _is_production()

    if is_upstash_configured():
        try:
            allowed = await check_upstash_rate_limit_async(limiter_key, max_requests, window_seconds)
        except HTTPException:
            if not is_prod:
                logger.warning("Upstash unavailable in local dev; falling back to in-memory rate limiter.")
                allowed = check_in_memory_rate_limit(limiter_key, max_requests, window_seconds)
            else:
                raise
    else:
        if is_prod:
            logger.critical("Production requires UPSTASH_REDIS configuration for distributed rate limiting. Enforcing fail-closed 503.")
            raise HTTPException(
                status_code=503,
                detail="Rate limit service temporarily unavailable. Please try again shortly.",
            )
        allowed = check_in_memory_rate_limit(limiter_key, max_requests, window_seconds)

    if not allowed:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=detail)


async def check_rate_limit_async(
    request: Request,
    action: str,
    identifier: str,
    max_requests: int = 15,
    window_seconds: int = 60,
) -> None:
    """IP + identifier keyed async sliding-window rate check."""
    client_ip = get_client_ip(request)
    hashed_id = hashlib.sha256(f"{client_ip}:{identifier}".encode("utf-8")).hexdigest()[:16]
    await enforce_rate_limit(
        limiter_key=f"rate_limit:{action}:{hashed_id}",
        max_requests=max_requests,
        window_seconds=window_seconds,
        detail=f"Too many requests for {action}. Please wait a moment before trying again.",
    )


def check_rate_limit(
    request: Request,
    action: str,
    identifier: str,
    max_requests: int = 15,
    window_seconds: int = 60,
) -> None:
    """Synchronous IP + identifier keyed sliding-window rate check."""
    client_ip = get_client_ip(request)
    hashed_id = hashlib.sha256(f"{client_ip}:{identifier}".encode("utf-8")).hexdigest()[:16]
    limiter_key = f"rate_limit:{action}:{hashed_id}"
    is_prod = _is_production()

    if is_upstash_configured():
        try:
            allowed = check_upstash_rate_limit(limiter_key, max_requests, window_seconds)
        except HTTPException:
            if not is_prod:
                logger.warning("Upstash unavailable in local dev; falling back to in-memory rate limiter.")
                allowed = check_in_memory_rate_limit(limiter_key, max_requests, window_seconds)
            else:
                raise
    else:
        if is_prod:
            logger.critical("Production requires UPSTASH_REDIS configuration for distributed rate limiting. Enforcing fail-closed 503.")
            raise HTTPException(
                status_code=503,
                detail="Rate limit service temporarily unavailable. Please try again shortly.",
            )
        allowed = check_in_memory_rate_limit(limiter_key, max_requests, window_seconds)

    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many requests for {action}. Please wait a moment before trying again.",
        )
