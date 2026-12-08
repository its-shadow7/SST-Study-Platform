# SST Study Platform Load Testing

This directory provides reproducible load tests for core API endpoints (`/api/health`, `/api/auth/nonce`, `/api/auth/google`, `/api/auth/refresh`, `/api/notes`, `/api/notes/{id}`, `/api/notes/{id}/comments`, and `/api/notifications`).

## Quick Run (No Extra Dependencies)

Uses Python `asyncio` + `httpx`:

```bash
python loadtests/load_test.py --base-url http://127.0.0.1:8000 --users 10 50 100 250 --duration 5
```

## Optional Locust Run

If `locust` is installed:

```bash
locust -f loadtests/locustfile.py --host http://127.0.0.1:8000
```

## Environment Notes

- Local runs against `ENVIRONMENT=development` with `ALLOW_DEV_MOCK_LOGIN=true` use the in-memory repository and in-memory rate-limit counters.
- Production deployments backed by MongoDB Atlas and Upstash Redis will exhibit different tail latencies due to network RTT to Atlas/Upstash and Vercel serverless cold starts.
