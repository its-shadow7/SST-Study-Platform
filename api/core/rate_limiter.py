"""Unified sliding-window rate limiter supporting Upstash Redis (async/sync) and in-memory fallback."""
import hashlib
import logging
import os
import time
from collections import defaultdict
from typing import Optional
from fastapi import HTTPException, Request, status

from api.core.config import settings
from api.core.upstash import (
    is_upstash_configured,
    post_upstash_pipeline_async,
    post_upstash_pipeline_sync,
)

logger = logging.getLogger("api.core.rate_limiter")

_local_rate_limit_store = defaultdict(list)


def _is_production() -> bool:
    return (
        getattr(settings, "ENVIRONMENT", "").lower() == "production"
        or os.getenv("VERCEL_ENV", "").lower() == "production"
    )


def get_client_ip(request: Request) -> str:
    """Extracts real client IP from Vercel proxy metadata or socket peer."""
    vercel_ip = request.headers.get("x-vercel-forwarded-for")
    if vercel_ip:
        return vercel_ip.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"


def _build_sliding_window_commands(key: str, max_requests: int, window_seconds: int) -> list[list[str]]:
    now_ts = int(time.time() * 1000)
    window_start = now_ts - (window_seconds * 1000)
    return [
        ["ZREMRANGEBYSCORE", key, "0", str(window_start)],
        ["ZCARD", key],
        ["ZADD", key, str(now_ts), f"{now_ts}:{time.time_ns()}"],
        ["EXPIRE", key, str(window_seconds + 5)],
    ]


def _evaluate_pipeline_count(data: list, max_requests: int) -> bool:
    if not data:
        return True
    current_count = data[1].get("result", 0) if len(data) > 1 and isinstance(data[1], dict) else 0
    return current_count < max_requests


async def check_upstash_rate_limit_async(key: str, max_requests: int, window_seconds: int) -> bool:
    commands = _build_sliding_window_commands(key, max_requests, window_seconds)
    data = await post_upstash_pipeline_async(commands)
    return _evaluate_pipeline_count(data, max_requests)


def check_upstash_rate_limit(key: str, max_requests: int, window_seconds: int) -> bool:
    commands = _build_sliding_window_commands(key, max_requests, window_seconds)
    data = post_upstash_pipeline_sync(commands)
    return _evaluate_pipeline_count(data, max_requests)


def check_in_memory_rate_limit(key: str, max_requests: int, window_seconds: int) -> bool:
    """Sliding window limiter in memory for local development."""
    now = time.time()
    cutoff = now - window_seconds

    timestamps = [ts for ts in _local_rate_limit_store[key] if ts > cutoff]
    if len(timestamps) >= max_requests:
        _local_rate_limit_store[key] = timestamps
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
