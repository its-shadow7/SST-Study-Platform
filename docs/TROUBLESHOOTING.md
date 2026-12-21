# Troubleshooting Guide

## 1. Local Development

### FastAPI / `TestClient` hangs on Windows Sandbox
- Restricted Windows sandboxes block loopback socketpair creation needed by AnyIO's blocking portal (`TestClient`). Run pytest outside the restricted network sandbox or use native WSL2/Linux.

### Mock Login Returns `401` or `403`
- Confirm `ENVIRONMENT=development` and `ALLOW_DEV_MOCK_LOGIN=true` in `.env`.
- Mock student emails must match the SST roll-number format (e.g., `name.24bcs10000@sst.scaler.com`) unless listed in `SPECIAL_EMAILS`.
- `POST /api/auth/google` checks the `Origin` header against `APP_ORIGIN` (default `http://localhost:5173`). Pass matching `Origin` or update `APP_ORIGIN`.

### Auth Refresh Logs User Out Unexpectedly
- Concurrent tabs share a single refresh-token rotation lock (`navigator.locks` + `BroadcastChannel('sst-auth-sync')`).
- Server-side `REFRESH_ROTATION_GRACE_SECONDS` (default `10`) allows brief overlap for genuine concurrent requests without weakening post-grace replay revocation.
- Check `/api/health/ready` if MongoDB or Upstash Redis is unreachable.

## 2. Production & Content Delivery

### `/api/health/ready` Returns `503`
- `ENVIRONMENT=production` fails closed if MongoDB `ping` fails at startup or during readiness checks.
- Check the JSON response keys `mongodb`, `redis`, and `catalogue`: `catalogue` returns degraded if zero approved lectures exist in the database (run `python scripts/seed_db.py`).
- Verify `MONGODB_URI`, IP allowlisting on MongoDB Atlas, `UPSTASH_REDIS_REST_URL` (`https://`), `UPSTASH_REDIS_REST_TOKEN`, and RS256 keypair env vars.

### HTML Lecture Iframe Fails to Load or Times Out
- Verify `CONTENT_ORIGIN` matches the deployed Cloudflare Worker URL (no trailing slash) and `APP_ORIGIN` in `wrangler.toml` is a valid `http://` or `https://` URL (the Worker validates `APP_ORIGIN` via `new URL(...)` and fails closed with `500` if malformed).
- Confirm `CONTENT_CAPABILITY_SECRET` matches between Vercel (`api`) and Cloudflare Worker secrets.
- Verify `vercel.json` `Content-Security-Policy` `frame-src` permits your `CONTENT_ORIGIN` (`https://*.workers.dev` or your custom domain).
- If the iframe displays **"Lecture session timed out or expired"**, the 15-second `sst:bridge:ready` handshake timed out or the capability token expired while backgrounded — click **Reload Session** to mint a fresh session.
- Check Cloudflare Worker `bundle_checksum` verification in `.github/workflows/lecture-release.yml`.

### Backup / Restore CLI Refuses Plaintext or Mismatched Database
- In production, `scripts/backup_restore.py backup` requires `BACKUP_ENCRYPTION_KEY` (32-byte base64url), `BACKUP_ENCRYPTION_PASSPHRASE`, or a `0o600` `--key-file`; plaintext exports are only permitted outside production with `--allow-plaintext`.
- Restores require `--target-db` matching the active MongoDB database name, `--confirm` (or `--dry-run`), and `--allow-production` when targeting production.

## 3. CI & Tooling
- **Linting:** `ruff check api/ scripts/ tests/`
- **Backend Unit/API Tests:** `pytest tests/ --ignore=tests/integration -v`
- **Frontend Unit Tests & Build:** `npm --prefix web test` and `npm --prefix web run build`
- **E2E Tests:** `npm --prefix web run test:e2e`
