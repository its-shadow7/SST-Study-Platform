# SST Study Platform — Production Readiness Report

**Repository:** `https://github.com/its-shadow7/SST-Study-Platform`
**Evaluation Date:** 2026-12-13
**Working Tree Basis:** Local working copy on `main` including production-readiness changes and post-adversarial-review remediations (`110` modified files plus new test/hook/asset files; uncommitted at time of report).

---

## 1. Executive Summary

All repository-level engineering, security, reliability, isolated HTML lecture delivery, frontend accessibility/UX, CI workflow, and documentation remediation objectives from the Production Readiness Mandate and both independent adversarial reviews (**11** backend/security findings from **Neon** and **13** frontend/bridge/Worker/CI/documentation findings from **Hydrogen**, with `0` Critical findings) have been implemented and verified locally.

After the final code and test edits, the repository passes static linting (`ruff check api tests scripts`), fixture validation (`scripts/seed_db.py` across `31` lecture fixtures), the full unit/API/security/backup/Worker test suite (`174 passed, 0 failed`), TypeScript type-checking (`npx tsc --noEmit`), Vitest (`15 files / 82 passed`), production Vite build (`tsc -b && vite build`, `3,460` modules transformed), Playwright Chromium E2E tests (`8 passed`), and the synthetic `--strict-quality` HTML lecture toolchain roundtrip.

Because live MongoDB 7 (`18` tests), live Redis 7 (`4` tests), live Atlas backup/restore execution, staging/production Atlas + Upstash load testing, and manual GitHub UI configuration (activating `rule1` with `CI Required Gate` and separating `production` vs `production-release` environments) require external infrastructure/admin credentials outside this local Windows workstation, the overall verdict is **`CONDITIONAL GREEN — Code release candidate`**.

---

## 2. Architecture

SST Study Platform maintains its existing, intentionally compact monolithic web + serverless API architecture with isolated lecture delivery:

1. **Frontend (`web/`):** React 19 + TypeScript + Vite + Tailwind CSS + TanStack Query, protected by an edge SPA `Content-Security-Policy` in [`vercel.json`](../vercel.json), self-hosted KaTeX fonts/styles ([`web/src/main.tsx`](../web/src/main.tsx)), route-level lazy chunking, and cross-tab coordinated authentication ([`web/src/services/apiClient.ts`](../web/src/services/apiClient.ts), [`web/src/context/AuthContext.tsx`](../web/src/context/AuthContext.tsx)).
2. **Backend (`api/`):** FastAPI (`Python 3.12+`) on Vercel serverless functions with pure ASGI middleware (`EnvironmentAwareCORSMiddleware`, `RequestContextLoggingMiddleware`, and streaming `ApiBodyLimitMiddleware`), single-authority note/role access gating ([`api/core/dependencies.py`](../api/core/dependencies.py)), and clean `RepositoryBundle` Protocol abstraction across [`api/repositories/mongo/`](../api/repositories/mongo/) (`14` MongoDB Atlas collections in [`api/core/collections.py`](../api/core/collections.py)) and [`api/repositories/memory.py`](../api/repositories/memory.py) for zero-dependency offline development and tests.
3. **Auth & Sessions:** RS256 asymmetric JWTs (`kid` header, explicit `iss`/`aud`/`jti`/`exp` checks), Google Identity Services OAuth with single-use `24`-byte login nonces, synchronizer `x-csrf-token` + `Origin`/`Referer`/`Sec-Fetch-Site` validation, and durable SHA-256 refresh-token rotation + replay detection (`sessions` + `refresh_token_history`).
4. **Isolated Lecture Delivery (`infra/cloudflare-worker/`, `packages/lecture-bridge/`):** HTML lecture packages are built into immutable versioned bundles (`v1`, `v2`, ...) via [`scripts/lectures/cli.mjs`](../scripts/lectures/cli.mjs), served from a separate origin via Cloudflare Workers Static Assets ([`infra/cloudflare-worker/content-gateway.js`](../infra/cloudflare-worker/content-gateway.js)) or local gateway ([`api/content_gateway.py`](../api/content_gateway.py)), authorized by short-lived HMAC-SHA256 capabilities, embedded in `<iframe sandbox="allow-scripts">` (no `allow-same-origin`), and bridged via runtime-validated `MessageChannel` messages ([`packages/lecture-bridge/protocol.ts`](../packages/lecture-bridge/protocol.ts), [`packages/lecture-bridge/client.ts`](../packages/lecture-bridge/client.ts)).

---

## 3. Security Remediation

| Domain | Verified Issue & Control | Key Files |
| :--- | :--- | :--- |
| **P1.1 Durable Refresh Replay Detection** | Replaced the bounded 20-hash `rotated_token_hashes` array with an unbounded consumed-token ledger (`refresh_token_history`) backed by MongoDB multi-document transactions, `ABSOLUTE_SESSION_EXPIRE_DAYS` (30d) clamping, 1-hop concurrent-refresh grace, and `get_session_by_any_token_hash` logout revocation; restored `sessions.rotated_token_hashes` sparse index and split legacy `$or` queries to eliminate `COLLSCAN`. | [`api/core/collections.py`](../api/core/collections.py), [`api/core/database.py`](../api/core/database.py), [`api/repositories/mongo/users.py`](../api/repositories/mongo/users.py), [`api/core/in_memory_store.py`](../api/core/in_memory_store.py), [`api/routes/auth.py`](../api/routes/auth.py) |
| **Origin / CSRF / Headers / Body Limits** | Enforced strict production CORS allowlist, `Sec-Fetch-Site` / `Referer` / production `Origin` validation, `Cache-Control: no-store` on auth/session responses, streaming 2 MiB body cap rejecting malformed/conflicting `Content-Length`, pure ASGI logging middleware (`499` on mid-body `http.disconnect` without `BaseHTTPMiddleware` crashes), consistent `X-Request-ID` on 400/413 errors, and scrubbed Sentry/log output (SigV4, Basic/Bearer, Redis, `sk-` secrets). | [`api/index.py`](../api/index.py), [`api/core/security.py`](../api/core/security.py), [`api/core/logging_config.py`](../api/core/logging_config.py) |
| **Rate Limiting** | Gated `x-vercel-forwarded-for` trust on `VERCEL`, used cryptographic random ZSET members in Lua sliding windows, added Redis rate limiting on `logout`, `delete_me`, `get_public_user_profile`, and `GET /api/annotations`, and enforced bounded key eviction in memory. | [`api/core/rate_limiter.py`](../api/core/rate_limiter.py), [`api/routes/auth.py`](../api/routes/auth.py), [`api/routes/annotations.py`](../api/routes/annotations.py) |
| **Input Validation & Role Parity** | Rejected explicit `null` on non-nullable fields (`color`, `note`, `tags`, `status`) in `PATCH /api/annotations/{id}`, blocked `smoke_readonly` tokens on `GET /api/users/{username}/profile`, aligned `/api/users/me` dev-mock term computation and localhost origin checks (`not settings.is_production`), and escaped URL validation in [`scripts/lectures/validator.mjs`](../scripts/lectures/validator.mjs). | [`api/schemas/annotation.py`](../api/schemas/annotation.py), [`api/routes/auth.py`](../api/routes/auth.py), [`scripts/lectures/validator.mjs`](../scripts/lectures/validator.mjs) |
| **Worker & Content Isolation** | Worker now enforces integer `payload.exp`, fails closed (`500`) if `APP_ORIGIN` is explicitly set to blank/whitespace, caps `Cache-Control` `max-age` to remaining token TTL, cancels unused `HEAD` streams while forwarding `Content-Length`, and pairs with `vercel.json` SPA `Content-Security-Policy`. | [`infra/cloudflare-worker/content-gateway.js`](../infra/cloudflare-worker/content-gateway.js), [`vercel.json`](../vercel.json) |
| **Encrypted Backups & Storage** | Upgraded [`scripts/backup_restore.py`](../scripts/backup_restore.py) to `bson_extended_json_enc_v2` (AES-256-GCM + HKDF subkeys + Scrypt passphrase KDF with strict parameter bounds `[2^12..2^17]`, AAD binding, and canonical `manifest_hmac`), atomic symlink-checked local writes, and SigV4 canonical `Host` normalization + thread-local `requests.Session` + fresh-signed idempotent retries in [`api/storage/s3.py`](../api/storage/s3.py). | [`scripts/backup_restore.py`](../scripts/backup_restore.py), [`api/storage/s3.py`](../api/storage/s3.py), [`api/storage/local.py`](../api/storage/local.py) |
| **Dependency Vulnerability Remediation** | Upgraded `pymongo==4.18.2` -> `pymongo==4.18.3` in [`api/requirements.txt`](../api/requirements.txt) (`0` known OSV advisories across 30 prod + 8 dev Python deps; Worker `0` advisories). Ran `npm --prefix web audit fix` (no `--force`); cleared High/Moderate advisories in `react-router-dom`, `undici`, `postcss-selector-parser`, and `vite`. Remaining: 4 LOW advisories in `katex` (`GHSA-238p-pmpm-9mq7`, requires breaking semver bump; mitigated with `trust: false`). | [`api/requirements.txt`](../api/requirements.txt), [`web/package-lock.json`](../web/package-lock.json) |

### Adversarial Review Disposition Table (Section 18)

| Source & ID | Finding Summary | Disposition | Concrete Evidence / Action |
| :--- | :--- | :--- | :--- |
| **Neon High #1** | `PATCH /api/annotations/{id}` persisted `null` for non-nullable fields, breaking `GET` (500). | **Confirmed & Fixed** | Added `validate_non_nullable_updates` in [`api/schemas/annotation.py`](../api/schemas/annotation.py); verified by `test_patch_annotation_rejects_null_for_non_nullable_fields`. |
| **Neon High #2** | Dropping `rotated_token_hashes` index caused `COLLSCAN` on `$or` session queries. | **Confirmed & Fixed** | Restored sparse index in [`api/core/database.py`](../api/core/database.py) and split legacy lookups out of `$or` in [`api/repositories/mongo/users.py`](../api/repositories/mongo/users.py). |
| **Neon Medium #3** | `ApiBodyLimitMiddleware` disconnect crashed `BaseHTTPMiddleware` and split `request_id` on 413. | **Confirmed & Fixed** | Replaced with pure ASGI `RequestContextLoggingMiddleware` and shared `scope["state"]["request_id"]` in [`api/index.py`](../api/index.py); tested via `test_full_app_asgi_disconnect_request_id_and_smoke_profile_parity`. |
| **Neon Medium #4** | Non-atomic `resolve_moderation` allowed duplicate resolves/notifs and orphaned child replies. | **Confirmed & Fixed** | Added CAS status filters (`409` on repeat), `_comment_lock`, `[deleted]` skip, and redacted `published` parent for active replies across [`api/repositories/mongo/community.py`](../api/repositories/mongo/community.py), [`api/core/in_memory_store.py`](../api/core/in_memory_store.py), [`api/routes/moderation.py`](../api/routes/moderation.py); tested in `test_comments.py`. |
| **Neon Medium #5** | `S3CompatibleStorage` SigV4 `Host` mismatch on `:443`/uppercase, shared `Session`, stale retry signing. | **Confirmed & Fixed** | Normalized canonical host, added `threading.local()` worker sessions (keeping init-thread `_session`), removed `PUT` auto-retries, re-signed `GET`/`HEAD` per attempt in [`api/storage/s3.py`](../api/storage/s3.py); tested in `test_s3_canonical_host_sigv4_and_idempotent_retry`. |
| **Neon Medium #6** | Staged `renameCollection` dropped indexes until post-loop rebuild; unvalidated Scrypt params before HMAC. | **Confirmed & Fixed** | Added `_validate_scrypt_params` and `_StagingDbProxy` pre-swap index creation in [`scripts/backup_restore.py`](../scripts/backup_restore.py); tested in `test_backup_rejects_unsafe_scrypt_params_staged_pre_swap_indexes_and_disabled_user`. |
| **Neon Low #7** | Comment delete vs reply TOCTOU window in `_MongoCommentsRepo.delete`. | **Confirmed & Fixed** | Wrapped `delete()` check + mutation in replica-set transaction with standalone fallback re-check in [`api/repositories/mongo/community.py`](../api/repositories/mongo/community.py). |
| **Neon Low #8** | Annotation collection name case-sensitivity & update-collection race. | **Confirmed & Fixed** | Added case-insensitive collision check on `create_collection` and transactional ownership guard on `update` in [`api/repositories/mongo/annotations.py`](../api/repositories/mongo/annotations.py). (MongoDB index collation left unchanged for Atlas index compatibility — accepted trade-off documented.) |
| **Neon Low #9** | Refresh-session & backup reconciliation parity edges (`get_active_session`, `expires_at`, `ConfigurationError`, `upsert_on_login`, `status == "active"`). | **Confirmed & Fixed** | Fixed all five across [`api/repositories/mongo/users.py`](../api/repositories/mongo/users.py), [`api/core/in_memory_store.py`](../api/core/in_memory_store.py), [`api/repositories/memory.py`](../api/repositories/memory.py), and [`scripts/backup_restore.py`](../scripts/backup_restore.py). |
| **Neon Low #10** | Dev nonce/CSRF fallback mismatch, origin localhost gating, `smoke_readonly` on public profile. | **Confirmed & Fixed** | Aligned [`api/core/security.py`](../api/core/security.py) and [`api/routes/auth.py`](../api/routes/auth.py); verified `403` for `smoke_readonly` on both endpoints. |
| **Neon Low #11** | Untracked `debug.log` in repo root; `clean_db.py` omitted newer collections. | **Confirmed & Fixed** | Ignored `debug.log` in [`.gitignore`](../.gitignore) (without deleting user file) and updated [`scripts/clean_db.py`](../scripts/clean_db.py) for all user-data/token collections. |
| **Hydrogen High #1** | Cross-origin full-height iframe broke section jump, highlight jump, and TOC scrollspy. | **Confirmed & Fixed** | Added `sst:bridge:scroll_request` + `offsetTop` in [`packages/lecture-bridge/protocol.ts`](../packages/lecture-bridge/protocol.ts) and [`packages/lecture-bridge/client.ts`](../packages/lecture-bridge/client.ts), parent scrollspy in [`IsolatedLectureFrame.tsx`](../web/src/features/lecture-bridge/IsolatedLectureFrame.tsx), and `externalActiveSectionId` in [`RightSidebar.tsx`](../web/src/components/RightSidebar.tsx) / [`ReaderPage.tsx`](../web/src/pages/ReaderPage.tsx). |
| **Hydrogen High #2** | Multi-batch/overlapping highlights created nested `<mark>` elements masking outer annotations. | **Confirmed & Fixed** | Split overlapping `<mark>` spans into flat sibling elements with `data-sst-overlapping-ids` in [`packages/lecture-bridge/client.ts`](../packages/lecture-bridge/client.ts); verified zero nested `<mark>` elements in `lectureBridge.test.ts`. |
| **Hydrogen High #3** | `write_release_record.py` crashed or misattributed `v(N-1)` when pre-registration/build failed. | **Confirmed & Fixed** | Added `--candidate-version` and failure-safe index handling in [`scripts/lectures/write_release_record.py`](../scripts/lectures/write_release_record.py) and [`.github/workflows/lecture-release.yml`](../.github/workflows/lecture-release.yml); tested in `test_release_failure_safety.py`. |
| **Hydrogen High #4** | `IsolatedLectureFrame` dropped early `?annotation=` jump, sent duplicate initial outline, and could wedge batch queue. | **Confirmed & Fixed** | Queued `pendingJumpAnnotationIdRef`, deduplicated consecutive identical `sendOutline` messages, and added 5s ACK timeout on `pendingRestoreBatchesRef`; verified in `isolatedLectureFrame.test.tsx`. |
| **Hydrogen High #5** | `DEPLOYMENT_GATES.md` Required Reviewers conflicted with unattended cron/push `production` workflows. | **Confirmed & Fixed** | Updated [`docs/DEPLOYMENT_GATES.md`](../docs/DEPLOYMENT_GATES.md) to separate manual `production-release` approvals from unattended `production` smoke/recovery workflows. (Actual GitHub environment separation remains a manual owner task.) |
| **Hydrogen Medium #6** | `ModerationPage` wiped loaded rows on "Load More" error and hid "Load More" behind local empty state. | **Confirmed & Fixed** | Added `queueAppendError`/`auditAppendError` inline retries and moved "Load More" outside empty branch in [`ModerationPage.tsx`](../web/src/pages/ModerationPage.tsx); tested in `productionReadinessFixes.test.tsx`. |
| **Hydrogen Medium #7** | `LibraryPage` ran unconditional 250ms debounce timers resetting pagination on initial mount. | **Confirmed & Fixed** | Guarded effects in [`LibraryPage.tsx`](../web/src/features/library/LibraryPage.tsx) when input matches debounced state. |
| **Hydrogen Medium #8** | `IsolatedLectureFrame` only checked capability expiry on `visibilitychange`, not continuous foreground reading. | **Confirmed & Fixed** | Added clamped `MAX_TIMEOUT_DELAY_MS` foreground expiration timer alongside `visibilitychange` in [`IsolatedLectureFrame.tsx`](../web/src/features/lecture-bridge/IsolatedLectureFrame.tsx). |
| **Hydrogen Medium #9** | `vercel.json` CSP `frame-src` only allowed `*.workers.dev`, risking blocks on custom Worker domains. | **Confirmed & Fixed** | Added explicit custom-origin `vercel.json` `frame-src` instruction to Step 6 of [`docs/lectures/DEPLOYMENT.md`](../docs/lectures/DEPLOYMENT.md). |
| **Hydrogen Medium #10** | `README.md` / `.gitignore` had dead doc links, inaccurate `rehype-sanitize` claim on `MarkdownViewer`, stale test count (`16` vs `18`), and `12` vs `14` collections. | **Confirmed & Fixed** | Updated [`README.md`](../README.md) (`14` collections including `refresh_token_history`/`nonces`/`csrf_tokens`, `18` Mongo integration tests, accurate Markdown/sanitize summary, valid links to `PRODUCTION_READINESS_REPORT.md` while keeping `!docs/PRODUCTION_READINESS_REPORT.md` in [`.gitignore`](../.gitignore)). |
| **Hydrogen Medium #11** | Worker allowed float `exp`, silent fallback on whitespace `APP_ORIGIN`, and omitted `HEAD` `Content-Length`. | **Confirmed & Fixed** | Enforced `Number.isInteger(payload.exp)`, fail-closed `500` on explicit blank `APP_ORIGIN`, and `HEAD` `Content-Length` forwarding in [`infra/cloudflare-worker/content-gateway.js`](../infra/cloudflare-worker/content-gateway.js); verified in `test_worker_static_assets_gateway.py`. |
| **Hydrogen Low #12** | `useDialogFocusTrap` allowed `Tab` escape when all buttons were disabled; stray `debug.log`. | **Confirmed & Fixed** | Prevented `Tab` default and focused container (`tabIndex=-1`) when `focusable.length === 0` in [`useDialogFocusTrap.ts`](../web/src/shared/hooks/useDialogFocusTrap.ts); tested in `productionReadinessFixes.test.tsx`. |
| **Hydrogen Low #13** | `SettingsPage` fell back to `|| 16` instead of `totalTerms`; `GET /api/users/me` omitted dev-keyword term parity. | **Confirmed & Fixed** | Updated [`SettingsPage.tsx`](../web/src/pages/SettingsPage.tsx) to use `totalTerms` and aligned [`api/routes/auth.py`](../api/routes/auth.py) `/api/users/me`; verified in `test_security_hardening.py`. |

---

## 4. Reliability Improvements

- **Startup & Shutdown Lifecycle:** Production lifespan runs real `ping` checks via `verify_mongo_connection()`, closes the lazy `ThreadPoolExecutor(max_workers=16)` and HTTPX connection pools (`upstash.py`, `moderation_providers.py`) on shutdown, and avoids runtime fixture seeding/index DDL unless explicitly invoked via CLI bootstrap ([`scripts/seed_db.py`](../scripts/seed_db.py)).
- **Concurrency & Atomicity:** Added optimistic concurrency (`revision` + `expected_revision` -> `409 Conflict`) to quiz saves ([`api/routes/quizzes.py`](../api/routes/quizzes.py)), atomic CAS resolution to moderation queue items, full transaction wrapping + cursor pagination parity across MongoDB and `InMemoryStore` (>100 annotation cursor truncation fixed via `_filter_user_annotations`), and strict comment/reply soft-redaction preserving child reply visibility.
- **Release & Recovery Provenance:** Fixed `localeCompare` vs Python sorting mismatch between [`scripts/publish_lecture.py`](../scripts/publish_lecture.py) and [`scripts/lectures/cli.mjs`](../scripts/lectures/cli.mjs), ensured failure provenance never crashes on unindexed lectures or misattributes failures to prior versions, and added pre-swap index application during staged `renameCollection` backup restores plus `status == "active"` session reconciliation.

---

## 5. Frontend Improvements

- **Cross-Tab Auth & Cache Isolation:** Coordinated auth refresh locking + auth epoch guards (`getAuthEpoch()`) prevent stale refresh or `updateProfile` responses from corrupting newer user state, clear/re-key caches across user switches (`user?.user_id`), and propagate errors safely in account deletion ([`SettingsPage.tsx`](../web/src/pages/SettingsPage.tsx)).
- **Reader, Interactive Lectures & Navigation:** Mounted `RightSidebar` cleanly with interactive HTML lecture outlines + cross-origin viewport scroll tracking, flat multi-batch highlights, queued deep-link `?annotationId=` jumps, foreground token-expiry warnings, `prerequisites`/`learning_objectives` cards, mapped `TERM_LOCKED`/`NOTE_NOT_FOUND` recovery actions, and mobile Reader navigation + `aria-current="page"` in `Navbar`.
- **Accessibility & Performance:** Unified focus trapping + `Escape`/backdrop handling via `useDialogFocusTrap` across modals (including disabled-control states), semantic `<button type="button">` cards on `TermsPage`, contrast fixes (`tokens.css`, `QuizMarkdown.tsx`), self-hosted KaTeX assets eliminating external CDN styles, and split vendor chunks (`index`: `152.71 kB` / `43.18 kB` gzip; `ReaderPage`: `98.98 kB` / `23.47 kB` gzip; `vendor-katex`: `261.07 kB`; `vendor-react`: `262.99 kB`; `vendor-markdown`: `157.60 kB`; `vendor-syntax`: `95.64 kB`).

---

## 6. Testing Evidence

### A. Fully Executed & Passed (Post-Final-Edit, Zero Skipped/Relaxed Assertions)

| Check | Exact Command | Result |
| :--- | :--- | :--- |
| **Python Lint** | `python -m ruff check api tests scripts` | **Passed** (`All checks passed!`, exit `0`) |
| **Fixture & Schema Bootstrap** | `$env:MONGODB_URI=' '; python scripts/seed_db.py` | **Passed** (`31` fixture files validated/loaded, exit `0`) |
| **Backend Unit, API, Security, Backup & Worker Suite** | `$env:MONGODB_URI=' '; $env:UPSTASH_REDIS_REST_URL=' '; $env:UPSTASH_REDIS_REST_TOKEN=' '; $env:GOOGLE_CLIENT_ID=' '; python -m pytest tests/ --ignore=tests/integration -v` | **Passed** (`174 passed, 0 failed, 0 skipped, 1 warning in 82.11s`) |
| **TypeScript Type-Check** | `cd web; npx tsc --noEmit` | **Passed** (exit `0`, `0` errors) |
| **Frontend Vitest Suite** | `npm --prefix web test` | **Passed** (`15` test files, `82 passed, 0 failed in 34.49s`) |
| **Frontend Production Build** | `npm --prefix web run build` | **Passed** (`3,460` modules transformed, built in `23.15s`, exit `0`) |
| **Browser E2E Suite** | `npm --prefix web run test:e2e` | **Passed** (`8 passed (1.4m)` in Chromium against isolated Uvicorn `:8100` + Vite preview, exit `0`) |
| **Synthetic Lecture CLI (`--strict-quality`)** | `node scripts/lectures/cli.mjs` (`new` -> `validate --strict-quality` -> `build` -> `release` -> `verify-published` -> `worker-assets` in `%TEMP%`) | **Passed** (`PROVENANCE_EXISTS=True`, `bundle_checksum=ca27b613...`, exit `0`) |

### B. Executed with Controlled Test Infrastructure (Local Baseline Limitations)

- **Simulated MongoDB Transactions & Staged Backup Tests (included in `174` Pytest above):** [`tests/test_refresh_token_lifecycle.py`](../tests/test_refresh_token_lifecycle.py) (`[mongo]` parametrized cases) and [`tests/test_backup_restore.py`](../tests/test_backup_restore.py) exercised `_MongoUsersRepo` transaction retries/fallback and `_TrackedStagedDB` pre-swap index ordering using in-process fake MongoDB drivers, rather than a live WiredTiger replica set.
- **Load Benchmark (Pre-Final-Adversarial-Fix Local Run on `127.0.0.1:8109` against `InMemoryStore`):**
  - `10` VUs: `897` reqs, `179.4 RPS`, P50 `50.73ms`, `0` 5xx/net errors
  - `50` VUs: `457` reqs, `91.4 RPS`, P50 `353.46ms`, `0` 5xx/net errors
  - `100` VUs: `388` reqs, `77.6 RPS`, P50 `985.02ms`, `0` 5xx/net errors
  - `250` VUs: `372` reqs, `74.4 RPS`, P50 `2702.27ms`, `0` 5xx/net errors
  - `10`-VU write stage: `1,056` reqs, `211.2 RPS`, P50 `31.6ms` (`119` expected `429` responses on bookmarks), `0` 5xx/net errors
  - *Limitation:* Single local Uvicorn process with `InMemoryStore`; does **not** establish production Atlas M0/dedicated tier, Upstash Redis, or Vercel serverless concurrency capacity.

### C. Not Executable Locally Due to Missing External Services / Credentials

- [`tests/integration/test_mongo_integration.py`](../tests/integration/test_mongo_integration.py) (**18** test cases) — requires live MongoDB 7 daemon/service (`docker=False`, `mongod=False`, `mongosh=False` locally; runs in `.github/workflows/ci.yml` `mongodb-integration` job).
- [`tests/integration/test_redis_integration.py`](../tests/integration/test_redis_integration.py) (**4** test cases) — requires live Redis 7 instance (`redis-server=False` locally; runs in `.github/workflows/ci.yml` `redis-integration` job).
- Live disposable MongoDB backup/restore CLI verification & Staging Atlas/Upstash load test — requires non-production cloud/container MongoDB 7 + Redis 7 targets.

### D. Failed Tests

- **None (`0`)** after final edits.

---

## 7. CI/CD and Repository Configuration

- **CI Pipeline ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)):** All 3rd-party GitHub Actions across `.github/workflows/*.yml` are pinned to full 40-character commit SHAs (`actions/checkout`, `actions/setup-python`, `actions/setup-node`, `actions/upload-artifact`) with explicit `permissions: contents: read` and aggregate `ci-gate` (`CI Required Gate`) requiring `backend-test`, `mongodb-integration`, `redis-integration`, `playwright-e2e`, and `frontend-test-and-build` (plus Dependabot configured in [`.github/dependabot.yml`](../.github/dependabot.yml)).
- **Actual Verified GitHub Repository Baseline ([`docs/DEPLOYMENT_GATES.md`](../docs/DEPLOYMENT_GATES.md)):** Previously verified via GitHub API on `main`: `protected: false`, `required_status_checks.enforcement_level: off` (`rule1` has enforcement disabled and no required `CI Required Gate` check). Locally `gh=False` with no admin token, so ruleset/environment activation cannot be performed from this workspace and remains a mandatory manual owner action (see Section 9).

---

## 8. Production Configuration

Complete required/optional variable checklist matching [`.env.example`](../.env.example) (all secret values omitted):

- **Core Runtime & Origins (Required):** `ENVIRONMENT=production`, `APP_ORIGIN` (`https://...`), `COOKIE_SECURE=true`, `ALLOW_DEV_MOCK_LOGIN=false`, `SPECIAL_EMAILS`
- **Authentication & Sessions (Required):** `GOOGLE_CLIENT_ID`, `GOOGLE_ALLOWED_HD=sst.scaler.com`, `JWT_PRIVATE_KEY_B64`, `JWT_PUBLIC_KEY_B64`, `JWT_ISSUER=sst-study-platform`, `JWT_AUDIENCE=sst-students`, `ACCESS_TOKEN_EXPIRE_MINUTES=15`, `REFRESH_TOKEN_EXPIRE_DAYS=7`, `REFRESH_ROTATION_GRACE_SECONDS=10`, `ABSOLUTE_SESSION_EXPIRE_DAYS=30`
- **Database & Redis (Required):** `MONGODB_URI`, `MONGODB_DB_NAME=sst_study`, `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`
- **Curriculum & Quotas (Defaults Supported):** `CURRICULUM_TOTAL_TERMS=16`, `CURRICULUM_TERMS_PER_YEAR=4`, `CURRICULUM_START_MONTH=7`, `AUTO_QUARANTINE_REPORT_THRESHOLD=5`, `AUTO_QUARANTINE_WINDOW_HOURS=2`, `MAX_ANNOTATIONS_PER_USER=5000`, `MAX_ANNOTATIONS_PER_LECTURE=500`, `MAX_ANNOTATION_COLLECTIONS_PER_USER=50`, `RATE_LIMIT_*`
- **Moderation & Telemetry (Explicit Policy):** `OPENAI_API_KEY`, `OPENAI_MODERATION_ENABLED`, `MODERATION_UNAVAILABLE_POLICY=quarantine`, `ENABLE_SERVER_TIMING` (unset/false in prod), `SERVER_TIMING_DEBUG_TOKEN`, `SMOKE_CLIENT_SECRET` (`>= 32` chars), `SENTRY_DSN`, `SENTRY_TRACES_SAMPLE_RATE=0.0`
- **Protected Lecture Delivery (Required for HTML Packages):** `LECTURE_STORAGE_BACKEND=worker_assets` (or `s3` with `LECTURE_S3_ENDPOINT`, `LECTURE_S3_BUCKET`, `LECTURE_S3_ACCESS_KEY_ID`, `LECTURE_S3_SECRET_ACCESS_KEY`, `LECTURE_S3_REGION`), `LECTURE_WORKER_ASSETS_DIR=infra/cloudflare-worker/public`, `CONTENT_ORIGIN` (separate `https://` origin), `CONTENT_CAPABILITY_SECRET` (`>= 32` chars; shared with Worker), `CONTENT_CAPABILITY_TTL_SECONDS=900`
- **Frontend Vite Public Vars:** `VITE_GOOGLE_CLIENT_ID`, `VITE_API_BASE_URL`
- **GitHub Actions Release / Smoke Secrets:** `PRIVATE_LECTURES_REPO`, `PRIVATE_LECTURES_WRITE_TOKEN`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `SMOKE_BASE_URL`, `SMOKE_CLIENT_SECRET`, plus `BACKUP_ENCRYPTION_KEY` / `BACKUP_ENCRYPTION_PASSPHRASE` for encrypted backup operations.

---

## 9. Outstanding Blockers

Before promoting this code release candidate into live student production:

1. **Execute Real MongoDB 7 & Redis 7 Integration Tests in GitHub CI:** Trigger `.github/workflows/ci.yml` on a branch/PR/push to verify all `18` MongoDB 7 integration tests (including the new durable `refresh_token_history` transaction tests) and all `4` Redis 7 Lua tests pass against real containerized services.
2. **Enable GitHub Branch Protection Ruleset (`rule1`) in GitHub UI:** Follow [`docs/DEPLOYMENT_GATES.md`](../docs/DEPLOYMENT_GATES.md) to set `rule1` enforcement to **Active**, block force pushes/deletions, require PR + up-to-date branch checks, require **`CI Required Gate`**, and remove unrestricted bypasses.
3. **Configure GitHub Deployment Environments (`production` vs `production-release`):** Separate manual `lecture-release.yml` Required Reviewers onto `production-release` (and update its `environment:` key or keep `production` free of blocking manual approval if unattended `production-smoke.yml` / daily `recover-pending-deletions.yml` crons stay on `production`), verifying `SMOKE_BASE_URL` and `SMOKE_CLIENT_SECRET` in both Vercel and GitHub.
4. **Staging Infrastructure Verification:** Run an encrypted backup/restore drill (`backup_restore.py --dry-run` and staged restore + reconciliation) against a disposable MongoDB 7 / Atlas staging database, execute a staging load test against real Atlas + Upstash to measure tail DB/Redis latencies under concurrent traffic, and configure `SENTRY_DSN` / alert routing for production telemetry.
5. **Version Control Hygiene:** Review and commit the clean working tree (leaving untracked local `debug.log`, `.env*`, and private `content/lectures/` & `content/published/` untracked/excluded).

---

## 10. Final Release Recommendation

### **CONDITIONAL GREEN — Code release candidate**

The codebase itself meets all repository-level correctness, security, isolated lecture delivery, accessibility, test-suite, build, and documentation gates (`174/174` Pytest, `82/82` Vitest, `8/8` Playwright E2E, Ruff `0`, `tsc` `0`, Vite build `0`, synthetic CLI `--strict-quality` `0`, `0` known High/Critical advisories). Final production sign-off is **conditional** strictly on completing the five external CI, GitHub Ruleset/Environment, and staging Atlas/Upstash/backup drills listed in Section 9.
