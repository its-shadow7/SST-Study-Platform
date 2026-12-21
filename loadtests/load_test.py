"""Async HTTP load test runner for SST Study Platform.

Fixes earlier single-client creation bottleneck (per-VU `httpx.AsyncClient` SSL
context loading blocked the event loop ~500 ms per VU), adds warm-up vs
measured windows, tests isolated read vs write workflows, prevents shared
refresh-cookie collisions, and refuses to target live production storage unless
explicitly overridden.
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
import json
import statistics
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx


@dataclass
class EndpointStats:
    latencies_ms: List[float] = field(default_factory=list)
    status_counts: Dict[int, int] = field(default_factory=dict)
    success_2xx: int = 0
    errors_4xx: int = 0
    errors_5xx_or_net: int = 0

    def record(self, latency_ms: float, status_code: Optional[int], net_error: bool) -> None:
        self.latencies_ms.append(latency_ms)
        if status_code is not None:
            self.status_counts[status_code] = self.status_counts.get(status_code, 0) + 1
        if net_error or status_code is None or status_code >= 500:
            self.errors_5xx_or_net += 1
        elif 200 <= status_code < 300:
            self.success_2xx += 1
        else:
            self.errors_4xx += 1


@dataclass
class SeedSession:
    cookie_header: str = ""
    csrf_token: str = ""
    bearer_token: str = ""


def _auth_headers(session: SeedSession, method: str, origin: str) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    if session.bearer_token:
        headers["Authorization"] = f"Bearer {session.bearer_token}"
    if session.cookie_header:
        headers["Cookie"] = session.cookie_header
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        headers["Origin"] = origin
        if session.csrf_token:
            headers["x-csrf-token"] = session.csrf_token
    return headers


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


async def _verify_isolated_target(
    client: httpx.AsyncClient,
    base_url: str,
    allow_non_local: bool,
) -> dict:
    resp = await client.get(f"{base_url}/api/health/ready")
    payload = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    if resp.status_code != 200:
        raise RuntimeError(f"Target readiness check failed ({resp.status_code}): {payload}")

    checks = payload.get("checks", {})
    mongo_status = str(checks.get("mongodb", ""))
    redis_status = str(checks.get("redis", ""))
    if not allow_non_local:
        if mongo_status != "in_memory" or redis_status != "in_memory":
            raise RuntimeError(
                f"Refusing to run load test against non-isolated dependencies ({checks}); "
                "ensure mongodb=='in_memory' and redis=='in_memory', or pass --allow-non-local for staging."
            )
    return payload


async def _mint_seed_sessions(
    client: httpx.AsyncClient,
    base_url: str,
    origin: str,
    count: int = 8,
    *,
    smoke_secret: str = "",
    bearer_token: str = "",
) -> Tuple[List[SeedSession], bool]:
    """
    Authenticate a pool of student sessions.
    - When `smoke_secret` or `bearer_token` is supplied (e.g. staging targets),
      uses read-only bearer auth and disables write stages.
    - Otherwise uses dev `mock:` logins against isolated local servers.
    """
    if smoke_secret:
        resp = await client.post(
            f"{base_url}/api/auth/smoke-token",
            headers={"X-Smoke-Secret": smoke_secret},
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Smoke token exchange failed ({resp.status_code})")
        tok = str(resp.json().get("access_token") or "")
        if not tok:
            raise RuntimeError("Smoke token exchange returned empty access_token")
        return [SeedSession(bearer_token=tok)], True

    if bearer_token:
        return [SeedSession(bearer_token=bearer_token)], True

    sessions: List[SeedSession] = []
    for idx in range(count):
        email = f"loadtest.24bcs{10000 + idx}@sst.scaler.com"
        login_resp = await client.post(
            f"{base_url}/api/auth/google",
            json={"id_token": f"mock:{email}"},
            headers={"Origin": origin},
        )
        if login_resp.status_code != 200:
            raise RuntimeError(f"Mock login failed ({login_resp.status_code}): {login_resp.text}")
        data = login_resp.json()
        cookie_pairs = [f"{k}={v}" for k, v in login_resp.cookies.items()]
        sessions.append(
            SeedSession(
                cookie_header="; ".join(cookie_pairs),
                csrf_token=str(data.get("csrf_token") or ""),
            )
        )
    return sessions, False


def _select_operation(
    workflow: str,
    step: int,
    note_id: str,
    quiz_payload: dict,
    *,
    read_only_principal: bool = False,
) -> Tuple[str, str, str, Optional[dict]]:
    if workflow == "read":
        if read_only_principal:
            ops = (
                ("notes_list", "GET", "/api/notes", None),
                ("note_detail", "GET", f"/api/notes/{note_id}", None),
                ("note_comments", "GET", f"/api/notes/{note_id}/comments", None),
            )
        else:
            ops = (
                ("notes_list", "GET", "/api/notes", None),
                ("note_detail", "GET", f"/api/notes/{note_id}", None),
                ("note_comments", "GET", f"/api/notes/{note_id}/comments", None),
                ("notifications", "GET", "/api/notifications", None),
                ("lecture_annotations", "GET", f"/api/notes/{note_id}/annotations", None),
                ("quiz_attempt", "GET", f"/api/notes/{note_id}/quiz/attempt", None),
            )
        return ops[step % len(ops)]

    # Isolated write workflow: idempotent bookmark toggles + valid quiz progress save
    op = step % 3
    if op == 0:
        return ("bookmark_put", "PUT", f"/api/bookmarks/{note_id}", None)
    if op == 1:
        return ("bookmark_delete", "DELETE", f"/api/bookmarks/{note_id}", None)
    return (
        "quiz_save",
        "PUT",
        f"/api/notes/{note_id}/quiz/attempt",
        quiz_payload,
    )


async def _run_virtual_user(
    vu_id: int,
    client: httpx.AsyncClient,
    base_url: str,
    origin: str,
    note_id: str,
    quiz_payload: dict,
    workflow: str,
    session: SeedSession,
    measure_start: float,
    measure_end: float,
    stats: Dict[str, EndpointStats],
    stop_event: asyncio.Event,
    *,
    read_only_principal: bool = False,
    write_pacing_ms: float = 0.0,
) -> None:
    step = vu_id
    while not stop_event.is_set():
        now = time.perf_counter()
        if now >= measure_end:
            break
        is_warmup = now < measure_start
        if workflow == "write" and is_warmup:
            name, method, path, json_body = ("note_detail", "GET", f"/api/notes/{note_id}", None)
        else:
            name, method, path, json_body = _select_operation(
                workflow,
                step,
                note_id,
                quiz_payload,
                read_only_principal=read_only_principal,
            )
        step += 1

        headers = _auth_headers(session, method, origin)

        t0 = time.perf_counter()
        status_code: Optional[int] = None
        net_error = False
        try:
            resp = await client.request(
                method,
                f"{base_url}{path}",
                headers=headers,
                json=json_body,
            )
            status_code = resp.status_code
        except Exception:
            net_error = True
        t1 = time.perf_counter()

        # Discard requests started during warm-up or after measurement window
        if not is_warmup and t0 < measure_end:
            stats.setdefault(name, EndpointStats()).record((t1 - t0) * 1000.0, status_code, net_error)
        if workflow == "write" and write_pacing_ms > 0:
            await asyncio.sleep(write_pacing_ms / 1000.0)


def _summarize_stage(
    concurrency: int,
    workflow: str,
    measured_seconds: float,
    stats: Dict[str, EndpointStats],
) -> dict:
    all_latencies: List[float] = []
    total_requests = 0
    total_2xx = 0
    total_4xx = 0
    total_5xx_or_net = 0
    per_endpoint: Dict[str, dict] = {}

    for name, ep in stats.items():
        if not ep.latencies_ms and not ep.status_counts:
            continue
        sorted_lat = sorted(ep.latencies_ms)
        all_latencies.extend(sorted_lat)
        count = len(sorted_lat)
        total_requests += count
        total_2xx += ep.success_2xx
        total_4xx += ep.errors_4xx
        total_5xx_or_net += ep.errors_5xx_or_net
        per_endpoint[name] = {
            "count": count,
            "success_2xx": ep.success_2xx,
            "errors_4xx": ep.errors_4xx,
            "errors_5xx_or_net": ep.errors_5xx_or_net,
            "status_counts": ep.status_counts,
            "p50_ms": round(_percentile(sorted_lat, 50), 2),
            "p95_ms": round(_percentile(sorted_lat, 95), 2),
            "p99_ms": round(_percentile(sorted_lat, 99), 2),
        }

    all_latencies.sort()
    return {
        "workflow": workflow,
        "concurrency": concurrency,
        "measured_s": round(measured_seconds, 2),
        "total_requests": total_requests,
        "successful_2xx": total_2xx,
        "errors_4xx": total_4xx,
        "errors_5xx_or_net": total_5xx_or_net,
        "rps": round(total_requests / max(measured_seconds, 0.001), 2),
        "mean_ms": round(statistics.mean(all_latencies), 2) if all_latencies else 0.0,
        "p50_ms": round(_percentile(all_latencies, 50), 2),
        "p95_ms": round(_percentile(all_latencies, 95), 2),
        "p99_ms": round(_percentile(all_latencies, 99), 2),
        "endpoints": per_endpoint,
    }


async def run_stage(
    client: httpx.AsyncClient,
    base_url: str,
    origin: str,
    concurrency: int,
    warmup_seconds: float,
    duration_seconds: float,
    note_id: str,
    quiz_payload: dict,
    workflow: str,
    sessions: List[SeedSession],
    *,
    read_only_principal: bool = False,
    write_pacing_ms: float = 0.0,
) -> dict:
    names = (
        ("notes_list", "note_detail", "note_comments")
        if (workflow == "read" and read_only_principal)
        else (
            ("notes_list", "note_detail", "note_comments", "notifications", "lecture_annotations", "quiz_attempt")
            if workflow == "read"
            else ("bookmark_put", "bookmark_delete", "quiz_save")
        )
    )
    stats: Dict[str, EndpointStats] = {n: EndpointStats() for n in names}

    now = time.perf_counter()
    measure_start = now + warmup_seconds
    measure_end = measure_start + duration_seconds
    stop_event = asyncio.Event()

    tasks = [
        asyncio.create_task(
            _run_virtual_user(
                i,
                client,
                base_url,
                origin,
                note_id,
                quiz_payload,
                workflow,
                sessions[i % len(sessions)],
                measure_start,
                measure_end,
                stats,
                stop_event,
                read_only_principal=read_only_principal,
                write_pacing_ms=write_pacing_ms,
            )
        )
        for i in range(concurrency)
    ]
    await asyncio.gather(*tasks)
    return _summarize_stage(concurrency, workflow, duration_seconds, stats)


async def main_async(args: argparse.Namespace) -> int:
    base_url = args.base_url.rstrip("/")
    origin = (args.origin or _default_origin(base_url)).rstrip("/")
    max_users = max(args.users) if args.users else 50
    limits = httpx.Limits(
        max_connections=max(max_users + 50, 300),
        max_keepalive_connections=max(max_users + 20, 150),
    )

    # Single shared AsyncClient initialized BEFORE timers prevents per-VU SSL setup stalling
    async with httpx.AsyncClient(timeout=args.timeout, limits=limits) as client:
        readiness = await _verify_isolated_target(client, base_url, args.allow_non_local)
        sessions, is_readonly = await _mint_seed_sessions(
            client,
            base_url,
            origin,
            count=12,
            smoke_secret=args.smoke_secret,
            bearer_token=args.bearer_token,
        )

        note_id = args.note_id
        quiz_payload: dict = {"selected_answers": {}, "checked_questions": {}, "is_completed": False}
        candidates: List[str] = [note_id] if note_id else []
        if not candidates:
            notes_resp = await client.get(
                f"{base_url}/api/notes",
                headers=_auth_headers(sessions[0], "GET", origin),
            )
            if notes_resp.status_code == 200:
                payload = notes_resp.json()
                items = (
                    payload
                    if isinstance(payload, list)
                    else (payload.get("items") or payload.get("notes") or [])
                )
                candidates = [
                    str(it.get("note_id"))
                    for it in items
                    if isinstance(it, dict) and it.get("note_id")
                ][:10]
        if not candidates:
            candidates = ["cn-lecture-01-introduction"]

        note_id = candidates[0]
        for cand_id in candidates:
            detail_resp = await client.get(
                f"{base_url}/api/notes/{cand_id}",
                headers=_auth_headers(sessions[0], "GET", origin),
            )
            if detail_resp.status_code == 200:
                detail = detail_resp.json()
                questions = ((detail.get("quiz") or {}).get("questions") or [])
                if questions and isinstance(questions[0], dict):
                    q_id = questions[0].get("id")
                    options = questions[0].get("options") or []
                    if q_id and options and isinstance(options[0], dict) and options[0].get("id"):
                        note_id = cand_id
                        quiz_payload = {
                            "selected_answers": {str(q_id): [str(options[0]["id"])]},
                            "checked_questions": {},
                            "is_completed": False,
                        }
                        break

        read_stages = []
        for users in args.users:
            read_stages.append(
                await run_stage(
                    client=client,
                    base_url=base_url,
                    origin=origin,
                    concurrency=users,
                    warmup_seconds=args.warmup,
                    duration_seconds=args.duration,
                    note_id=note_id,
                    quiz_payload=quiz_payload,
                    workflow="read",
                    sessions=sessions,
                    read_only_principal=is_readonly,
                )
            )

        write_stage = None
        if not is_readonly and args.write_users > 0:
            write_stage = await run_stage(
                client=client,
                base_url=base_url,
                origin=origin,
                concurrency=args.write_users,
                warmup_seconds=args.warmup,
                duration_seconds=args.duration,
                note_id=note_id,
                quiz_payload=quiz_payload,
                workflow="write",
                sessions=sessions,
                write_pacing_ms=args.write_pacing_ms,
            )

    print(
        json.dumps(
            {
                "base_url": base_url,
                "origin": origin,
                "target_checks": readiness.get("checks", {}),
                "note_id": note_id,
                "read_only_principal": is_readonly,
                "warmup_s": args.warmup,
                "duration_s": args.duration,
                "read_stages": read_stages,
                "write_stage": write_stage,
            },
            indent=2,
        )
    )
    total_5xx = sum(int(s.get("errors_5xx_or_net", 0)) for s in read_stages)
    if write_stage:
        total_5xx += int(write_stage.get("errors_5xx_or_net", 0))
    return 1 if total_5xx > args.max_5xx else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="SST Study Platform async HTTP load test")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Target API base URL")
    parser.add_argument("--origin", default="http://localhost:5173", help="Allowed Origin header")
    parser.add_argument(
        "--users",
        type=int,
        nargs="+",
        default=[10, 50, 100, 250],
        help="Read workflow concurrency levels to test",
    )
    parser.add_argument(
        "--write-users",
        type=int,
        default=10,
        help="Concurrency level for isolated write workflow stage (0 to skip)",
    )
    parser.add_argument(
        "--write-pacing-ms",
        type=float,
        default=0.0,
        help="Optional per-VU sleep (ms) between write requests to avoid artificial 429 saturation",
    )
    parser.add_argument("--smoke-secret", default="", help="SMOKE_CLIENT_SECRET for read-only staging benchmarks")
    parser.add_argument("--bearer-token", default="", help="Static bearer token for read-only staging benchmarks")
    parser.add_argument("--max-5xx", type=int, default=0, help="Maximum allowed 5xx/network errors before exiting 1")
    parser.add_argument("--warmup", type=float, default=2.0, help="Warm-up seconds per stage (excluded from metrics)")
    parser.add_argument("--duration", type=float, default=6.0, help="Measured seconds per stage")
    parser.add_argument("--note-id", default="", help="Note ID to query/mutate")
    parser.add_argument("--timeout", type=float, default=10.0, help="HTTP request timeout (s)")
    parser.add_argument(
        "--allow-non-local",
        action="store_true",
        help="Allow targeting isolated staging MongoDB/Upstash (never use against production)",
    )
    args = parser.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
