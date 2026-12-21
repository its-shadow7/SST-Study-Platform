# SST Study Platform Load Testing

This directory provides reproducible load tests for isolated **read** (`/api/notes`, `/api/notes/{id}`, `/api/notes/{id}/comments`, `/api/notifications`) and **write** (`/api/bookmarks/{id}` PUT/DELETE, `/api/notes/{id}/quiz/attempt` PUT) workflows.

## Safety Guardrail

By default, `loadtests/load_test.py` calls `GET /api/health/ready` and **refuses to run** unless `checks.mongodb == "in_memory"` and `checks.redis == "in_memory"`. Only pass `--allow-non-local` when targeting an explicitly isolated staging environment (never production).

## Quick Run (No Extra Dependencies)

Uses Python `asyncio` + `httpx` with a single shared pooled `AsyncClient`, separate warm-up (`--warmup`) and measurement (`--duration`) windows, and exits `1` if `errors_5xx_or_net > --max-5xx` (default `0`):

```bash
python loadtests/load_test.py --base-url http://127.0.0.1:8019 --origin http://localhost:5173 --users 10 50 100 --write-users 10 --write-pacing-ms 150 --warmup 2 --duration 6
```

For isolated staging targets (with `--allow-non-local`), pass `--smoke-secret "$SMOKE_CLIENT_SECRET"` or `--bearer-token "$TOKEN"` to run read-only benchmarks without `mock:` logins.

## Optional Locust Run

If `locust` is installed:

```bash
locust -f loadtests/locustfile.py --host http://127.0.0.1:8000
```

## Environment Notes

- Ensure `.env` remote URIs are blanked with a single space in PowerShell (`$env:MONGODB_URI=' '`, `$env:UPSTASH_REDIS_REST_URL=' '`, `$env:UPSTASH_REDIS_REST_TOKEN=' '`) so `load_dotenv()` does not re-inject `.env` cloud URIs.
- Single-worker local Uvicorn benchmarks measure local FastAPI routing, JWT/CSRF logic, and middleware overhead; they do not replicate production Vercel horizontal scaling or MongoDB Atlas / Upstash network RTT.
