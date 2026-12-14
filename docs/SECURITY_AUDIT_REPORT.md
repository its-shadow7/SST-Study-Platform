# Security Audit & Hardening Report

## 1. Scope & Architecture
SST Study Platform consists of a React 19 + Vite SPA (`web/`), a FastAPI backend deployed on Vercel (`api/`), MongoDB Atlas persistence, Upstash Redis distributed rate-limiting/nonces, and an isolated Cloudflare Worker (`infra/cloudflare-worker/`) serving signed HTML lecture bundles over a validated `MessageChannel` bridge (`packages/lecture-bridge/`).

## 2. Key Security Controls Implemented & Verified

| Area | Control Implemented | Verification |
| :--- | :--- | :--- |
| **Authentication & Session Safety** | RS256 asymmetric JWTs (`HttpOnly`, `SameSite=Strict`, `Secure` in prod), single-use login nonces, hashed refresh tokens with atomic CAS rotation, post-grace replay family revocation, cross-tab Web Locks + `BroadcastChannel` sync, and Origin CSRF checks on `/api/auth/refresh` + IP-keyed rate limits | `tests/test_api_auth_bookmarks.py`, `web/src/test/authRefreshRace.test.tsx` |
| **HTTP Security Headers & SPA CSP** | `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `X-Frame-Options: DENY`, `Permissions-Policy`, and HSTS across FastAPI, `vercel.json`, and Cloudflare Worker; `/api/docs` and `/api/openapi.json` disabled in production; KaTeX CSS bundled locally in `web/src/main.tsx` | `tests/test_security_hardening.py`, `tests/test_worker_static_assets_gateway.py` |
| **Capability Gateway & Bridge Isolation** | Worker `verifyCapabilityWithDetails` strict payload type validation (`n`, `v`, `exp`), `Cache-Control: private, max-age=min(300, exp - nowSec)`, `HEAD` body cancellation, `new URL(APP_ORIGIN)` `frame-ancestors` validation, error-response `no-store`/`nosniff`/`no-referrer` headers, and chunked `<= 24 KB` `@sst/lecture-bridge` `MessageChannel` batches | `tests/test_worker_static_assets_gateway.py`, `web/src/test/productionReadinessFixes.test.tsx` |
| **Encrypted Backups & S3 SigV4 Hardening** | Encrypted backup format v2 (`bson_extended_json_enc_v2`, `SSTBKP02`, AES-256-GCM + HKDF-SHA256 + Scrypt + manifest HMAC-SHA256, plaintext refused in production) and `S3CompatibleStorage` bounded `HTTPAdapter` pooling, split timeouts, `allow_redirects=False`, retry policy, and pagination token-cycle guard | `tests/test_backup_restore.py`, `tests/test_content_storage_and_delivery.py` |
| **Request Size & Validation Scrubbing** | 2 MiB `/api/*` request body cap (`413 PAYLOAD_TOO_LARGE`), bounded Pydantic list/dict/string schemas (`NoteUpsertRequest`, `SaveQuizAttemptRequest`), and scrubbing of raw `input` payloads from `422` validation responses | `tests/test_security_hardening.py` |
| **Rate Limiting & Anti-Abuse** | Upstash Lua atomic rate limits applied to auth nonce/login/refresh, comments/votes/reports, quizzes, profile updates, bookmarks, notification writes, content-session/rollback, moderation resolution, and note CRUD | `tests/test_security_hardening.py`, `tests/integration/test_redis_integration.py` |
| **Path & Symlink Containment** | Bundle verification and publication reject symbolic links (`is_symlink()`) and enforce canonical containment (`is_relative_to` / `realpath`) in both Python (`api/storage/bundles.py`), Node CLI (`scripts/lectures/cli.mjs`), and `scripts/lectures/validator.mjs` (rejecting protocol-relative `//` and external media URLs) | `tests/test_content_storage_and_delivery.py` |
| **Workflow Injection & Supply-Chain Hardening** | All GitHub Actions in `.github/workflows/*.yml` pinned to full commit SHAs; strict numeric regex guards (`^[1-9][0-9]*$`) and quoted `"${ARGS[@]}"` arrays in `recover-pending-deletions.yml` and `lecture-release.yml` | Workflow static inspection |
| **Log & Telemetry Redaction** | `SensitiveDataFilter` + `JsonLogFormatter` in `api/core/logging_config.py` scrub bearer tokens, session cookies, passwords, and MongoDB URIs; optional Sentry `before_send` strips cookies and sensitive headers | `tests/test_backup_restore.py` |

## 3. Remaining Operational Recommendations
- Configure `SENTRY_DSN` in production for centralized error alerting and latency tracing.
- Schedule daily automated runs of `scripts/backup_restore.py backup` + `verify` with `BACKUP_ENCRYPTION_KEY` (or `--key-file`) alongside MongoDB Atlas snapshots.
- Keep `ALLOW_DEV_MOCK_LOGIN=false`, `COOKIE_SECURE=true`, and `ENVIRONMENT=production` enforced in Vercel production environment settings (verified fail-closed at startup).
