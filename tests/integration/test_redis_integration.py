"""
Real Redis 7 integration tests for Upstash REST commands, atomic Lua rate limiting,
and single-use login nonces.

Fails loudly if REDIS_URL is unset or unreachable rather than silently skipping.
"""
import asyncio
import json
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import redis

from api.core import security
from api.core.config import settings
from api.core.rate_limiter import check_upstash_rate_limit_async
from api.core.upstash import post_upstash_command_async


@pytest.fixture(scope="module")
def upstash_redis_bridge():
    redis_url = (os.getenv("REDIS_URL") or "").strip()
    if not redis_url:
        pytest.fail("REDIS_URL must be set for Redis integration tests (refusing to skip silently).")

    client = redis.Redis.from_url(redis_url, decode_responses=True)
    client.ping()
    prefix = f"ci_test:{uuid.uuid4().hex[:8]}:"
    token = "ci-redis-bridge-token"

    class _UpstashBridgeHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            if self.headers.get("Authorization") != f"Bearer {token}":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return

            length = int(self.headers.get("Content-Length", "0"))
            cmd = json.loads(self.rfile.read(length).decode("utf-8"))
            op = str(cmd[0]).upper()
            try:
                if op == "PING":
                    res = "PONG" if client.ping() else None
                elif op == "SET":
                    key, val = cmd[1], cmd[2]
                    ex = int(cmd[4]) if len(cmd) >= 5 and str(cmd[3]).upper() == "EX" else None
                    res = "OK" if client.set(key, val, ex=ex) else None
                elif op == "GET":
                    res = client.get(cmd[1])
                elif op == "DEL":
                    res = int(client.delete(cmd[1]))
                elif op == "INCR":
                    res = int(client.incr(cmd[1]))
                elif op == "EXPIRE":
                    res = int(client.expire(cmd[1], int(cmd[2])))
                elif op == "EVAL":
                    script = cmd[1]
                    numkeys = int(cmd[2])
                    keys_and_args = cmd[3:]
                    res = client.eval(script, numkeys, *keys_and_args)
                else:
                    raise ValueError(f"Unsupported command in CI bridge: {op}")

                body = json.dumps({"result": res}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            except Exception as exc:
                body = json.dumps({"error": str(exc)}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), _UpstashBridgeHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    orig_url = settings.UPSTASH_REDIS_REST_URL
    orig_tok = settings.UPSTASH_REDIS_REST_TOKEN
    settings.UPSTASH_REDIS_REST_URL = f"http://127.0.0.1:{port}"
    settings.UPSTASH_REDIS_REST_TOKEN = token

    try:
        yield client, prefix
    finally:
        settings.UPSTASH_REDIS_REST_URL = orig_url
        settings.UPSTASH_REDIS_REST_TOKEN = orig_tok
        for k in client.scan_iter(f"{prefix}*"):
            client.delete(k)
        server.shutdown()
        server.server_close()
        client.close()


def test_redis_readiness_ping(upstash_redis_bridge):
    pong = asyncio.run(post_upstash_command_async(["PING"]))
    assert pong == "PONG"


def test_redis_sliding_window_lua_enforces_exact_limit_under_concurrency(upstash_redis_bridge):
    client, prefix = upstash_redis_bridge
    limiter_key = f"{prefix}rate_limit:burst"

    async def _run_burst():
        tasks = [
            check_upstash_rate_limit_async(limiter_key, max_requests=4, window_seconds=30)
            for _ in range(10)
        ]
        return await asyncio.gather(*tasks)

    results = asyncio.run(_run_burst())
    assert results.count(True) == 4
    assert results.count(False) == 6
    assert client.zcard(limiter_key) == 4
    assert client.ttl(limiter_key) > 0


def test_redis_single_use_nonce_concurrent_consumption(upstash_redis_bridge):
    client, _prefix = upstash_redis_bridge
    nonce = security.generate_login_nonce()
    redis_key = f"nonce:{nonce}"
    try:
        assert client.get(redis_key) == "1"
        assert 0 < client.ttl(redis_key) <= 300

        barrier = threading.Barrier(5)

        def _consume(_):
            barrier.wait()
            return security.consume_login_nonce(nonce)

        with ThreadPoolExecutor(max_workers=5) as pool:
            outcomes = list(pool.map(_consume, range(5)))

        assert outcomes.count(True) == 1
        assert outcomes.count(False) == 4
        assert client.get(redis_key) is None
    finally:
        client.delete(redis_key)


def test_redis_csrf_token_binding_and_invalidation(upstash_redis_bridge):
    from fastapi import HTTPException
    from starlette.requests import Request

    client, _prefix = upstash_redis_bridge
    csrf_tok = security.generate_csrf_token(sub="redis_user_sub")
    redis_key = f"csrf:{csrf_tok}"
    try:
        assert client.get(redis_key) == "redis_user_sub"
        assert client.ttl(redis_key) > 0

        req = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/bookmarks/test",
                "headers": [(b"x-csrf-token", csrf_tok.encode("ascii"))],
            }
        )
        security.validate_csrf(req, expected_sub="redis_user_sub")

        with pytest.raises(HTTPException) as mismatch_exc:
            security.validate_csrf(req, expected_sub="other_user_sub")
        assert mismatch_exc.value.status_code == 403

        security.invalidate_csrf_token(csrf_tok)
        assert client.get(redis_key) is None

        # Bulk epoch revocation invalidates all prior tokens for the same sub
        tok_a = security.generate_csrf_token(sub="redis_epoch_sub")
        tok_b = security.generate_csrf_token(sub="redis_epoch_sub")
        try:
            security.revoke_all_csrf_tokens_for_sub("redis_epoch_sub")
            for old_tok in (tok_a, tok_b):
                old_req = Request(
                    {
                        "type": "http",
                        "method": "POST",
                        "path": "/api/bookmarks/test",
                        "headers": [(b"x-csrf-token", old_tok.encode("ascii"))],
                    }
                )
                with pytest.raises(HTTPException) as rev_exc:
                    security.validate_csrf(old_req, expected_sub="redis_epoch_sub")
                assert rev_exc.value.status_code == 403

            # Newly minted token after epoch bump succeeds
            tok_c = security.generate_csrf_token(sub="redis_epoch_sub")
            try:
                new_req = Request(
                    {
                        "type": "http",
                        "method": "POST",
                        "path": "/api/bookmarks/test",
                        "headers": [(b"x-csrf-token", tok_c.encode("ascii"))],
                    }
                )
                security.validate_csrf(new_req, expected_sub="redis_epoch_sub")
            finally:
                client.delete(f"csrf:{tok_c}")
        finally:
            client.delete(f"csrf:{tok_a}", f"csrf:{tok_b}", "csrf_epoch:redis_epoch_sub")
    finally:
        client.delete(redis_key)

