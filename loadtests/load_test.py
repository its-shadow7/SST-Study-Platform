"""Async HTTP load test runner for the SST Study Platform API.

Uses Python asyncio + httpx (already in project dependencies) to benchmark
latency (P50/P95/P99), throughput (RPS), and error rates across concurrency
levels (default: 10, 50, 100, 250 virtual users).
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
import json
import statistics
import time
from typing import Dict, List, Optional
from urllib.parse import urlparse

import httpx


@dataclass
class EndpointStats:
    latencies_ms: List[float] = field(default_factory=list)
    status_counts: Dict[int, int] = field(default_factory=dict)
    errors: int = 0

    def record(self, latency_ms: float, status_code: Optional[int], is_error: bool) -> None:
        self.latencies_ms.append(latency_ms)
        if status_code is not None:
            self.status_counts[status_code] = self.status_counts.get(status_code, 0) + 1
        if is_error:
            self.errors += 1


def _percentile(sorted_values: List[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    lower = int(rank)
    upper = min(lower + 1, len(sorted_values) - 1)
    frac = rank - lower
    return sorted_values[lower] * (1.0 - frac) + sorted_values[upper] * frac


def _default_origin(base_url: str) -> str:
    parsed = urlparse(base_url)
    return f"{parsed.scheme}://{parsed.netloc}"


async def _authenticate_session(
    base_url: str,
    origin: str,
    email: str,
    timeout_s: float,
) -> Dict[str, str]:
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        nonce_resp = await client.get(f"{base_url}/api/auth/nonce")
        if nonce_resp.status_code != 200:
            raise RuntimeError(f"Nonce fetch failed: {nonce_resp.status_code} {nonce_resp.text}")
        nonce = nonce_resp.json().get("nonce", "")
        login_resp = await client.post(
            f"{base_url}/api/auth/google",
            json={"id_token": f"mock:{email}", "nonce": nonce},
            headers={"Origin": origin},
        )
        if login_resp.status_code != 200:
            raise RuntimeError(f"Mock login failed: {login_resp.status_code} {login_resp.text}")
        return dict(client.cookies)


async def _run_virtual_user(
    vu_id: int,
    base_url: str,
    origin: str,
    note_id: str,
    deadline: float,
    stats: Dict[str, EndpointStats],
    timeout_s: float,
    seed_cookies: Dict[str, str],
) -> None:
    async with httpx.AsyncClient(timeout=timeout_s, cookies=dict(seed_cookies)) as client:
        step = vu_id
        while time.perf_counter() < deadline:
            op = step % 6
            step += 1
            if op == 0:
                name, method, path = "health", "GET", "/api/health"
            elif op == 1:
                name, method, path = "notes_list", "GET", "/api/notes"
            elif op == 2:
                name, method, path = "note_detail", "GET", f"/api/notes/{note_id}"
            elif op == 3:
                name, method, path = "note_comments", "GET", f"/api/notes/{note_id}/comments"
            elif op == 4:
                name, method, path = "notifications", "GET", "/api/notifications"
            else:
                name, method, path = "auth_refresh", "POST", "/api/auth/refresh"

            t0 = time.perf_counter()
            status_code: Optional[int] = None
            is_error = False
            try:
                headers = {"Origin": origin} if method == "POST" else {}
                resp = await client.request(method, f"{base_url}{path}", headers=headers)
                status_code = resp.status_code
                is_error = resp.status_code >= 500
            except Exception:
                is_error = True
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            stats[name].record(elapsed_ms, status_code, is_error)


async def run_stage(
    base_url: str,
    origin: str,
    concurrency: int,
    duration_seconds: float,
    note_id: str,
    timeout_s: float,
    session_pool: List[Dict[str, str]],
) -> dict:
    stats: Dict[str, EndpointStats] = {
        "health": EndpointStats(),
        "notes_list": EndpointStats(),
        "note_detail": EndpointStats(),
        "note_comments": EndpointStats(),
        "notifications": EndpointStats(),
        "auth_refresh": EndpointStats(),
    }
    start = time.perf_counter()
    deadline = start + duration_seconds
    tasks = [
        asyncio.create_task(
            _run_virtual_user(
                i,
                base_url,
                origin,
                note_id,
                deadline,
                stats,
                timeout_s,
                session_pool[i % len(session_pool)],
            )
        )
        for i in range(concurrency)
    ]
    await asyncio.gather(*tasks)
    elapsed = max(time.perf_counter() - start, 0.001)

    all_latencies: List[float] = []
    total_requests = 0
    total_errors = 0
    per_endpoint: Dict[str, dict] = {}
    for name, ep in stats.items():
        sorted_lat = sorted(ep.latencies_ms)
        all_latencies.extend(sorted_lat)
        count = len(sorted_lat)
        total_requests += count
        total_errors += ep.errors
        per_endpoint[name] = {
            "count": count,
            "errors_5xx_or_net": ep.errors,
            "status_counts": ep.status_counts,
            "p50_ms": round(_percentile(sorted_lat, 50), 2),
            "p95_ms": round(_percentile(sorted_lat, 95), 2),
            "p99_ms": round(_percentile(sorted_lat, 99), 2),
        }

    all_latencies.sort()
    return {
        "concurrency": concurrency,
        "duration_s": round(elapsed, 2),
        "total_requests": total_requests,
        "rps": round(total_requests / elapsed, 2),
        "error_count_5xx_or_net": total_errors,
        "error_rate_pct": round((total_errors / total_requests) * 100.0, 3)
        if total_requests
        else 0.0,
        "mean_ms": round(statistics.mean(all_latencies), 2) if all_latencies else 0.0,
        "p50_ms": round(_percentile(all_latencies, 50), 2),
        "p95_ms": round(_percentile(all_latencies, 95), 2),
        "p99_ms": round(_percentile(all_latencies, 99), 2),
        "endpoints": per_endpoint,
    }


async def main_async(args: argparse.Namespace) -> int:
    base_url = args.base_url.rstrip("/")
    origin = (args.origin or _default_origin(base_url)).rstrip("/")

    # Authenticate up to 3 seed student sessions cleanly without hitting login rate limits
    session_pool: List[Dict[str, str]] = []
    for idx in range(3):
        cookies = await _authenticate_session(
            base_url,
            origin,
            f"loadtest.24bcs1000{idx}@sst.scaler.com",
            args.timeout,
        )
        session_pool.append(cookies)

    note_id = args.note_id
    if not note_id:
        async with httpx.AsyncClient(timeout=args.timeout, cookies=dict(session_pool[0])) as client:
            notes_resp = await client.get(f"{base_url}/api/notes")
            if notes_resp.status_code == 200:
                payload = notes_resp.json()
                items = (
                    payload
                    if isinstance(payload, list)
                    else (payload.get("items") or payload.get("notes") or [])
                )
                if items and isinstance(items, list):
                    note_id = items[0].get("note_id") or "dsa-1-foundations"
    if not note_id:
        note_id = "dsa-1-foundations"

    results = []
    for users in args.users:
        stage_res = await run_stage(
            base_url=base_url,
            origin=origin,
            concurrency=users,
            duration_seconds=args.duration,
            note_id=note_id,
            timeout_s=args.timeout,
            session_pool=session_pool,
        )
        results.append(stage_res)

    print(json.dumps({"base_url": base_url, "origin": origin, "note_id": note_id, "stages": results}, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="SST Study Platform async HTTP load test")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Target API base URL")
    parser.add_argument("--origin", default="", help="Origin header for auth requests")
    parser.add_argument(
        "--users",
        type=int,
        nargs="+",
        default=[10, 50, 100, 250],
        help="Concurrency levels to test",
    )
    parser.add_argument("--duration", type=float, default=3.0, help="Seconds per stage")
    parser.add_argument("--note-id", default="", help="Note ID to query")
    parser.add_argument("--timeout", type=float, default=10.0, help="HTTP request timeout (s)")
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
