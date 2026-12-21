# Production Deployment Guide — Cloudflare Workers Static Assets (No R2 Required)

> **Status:** SST Study Platform uses **Cloudflare Workers Static Assets** (`env.ASSETS`) with `run_worker_first = true` as the initial production lecture delivery provider. **No Cloudflare R2 subscription, R2 credentials, or credit/debit card is required.**

---

## 1. Architecture

```mermaid
flowchart LR
  Git["Private Content Store: content/lectures/<id>/"] -->|"lecture:build"| Dist["dist/ (gitignored)"]
  Dist -->|"lecture:release"| Pub["Private Content Store: content/published/<id>/v<N>/ + index.json"]
  Pub -->|"npm run content:assets"| PubDir["infra/cloudflare-worker/public/ (gitignored)"]
  PubDir -->|"wrangler deploy"| Worker["Cloudflare Worker (run_worker_first=true)"]
  Worker -->|"1. Verify HMAC capability"| Auth{"Valid token?"}
  Auth -->|"No"| Deny["403 / 404 (ASSETS never called)"]
  Auth -->|"Yes"| Assets["env.ASSETS.fetch() -> Private headers + CSP"]
  Vercel["Vercel FastAPI (APP_ORIGIN)"] -->|"POST /api/notes/{id}/content-session"| Cap["Mint scoped HMAC URL"]
  Cap -->|"Separate origin iframe sandbox"| Worker
```

- **Private content storage is the canonical source of truth:** Lecture source projects (`content/lectures/<id>/`) and released immutable builds (`content/published/<id>/v<N>/` + `index.json`) are intentionally excluded from the public Git repository via `.gitignore` and stored in private content storage (private archive / encrypted backup / private content repo). The public Git repository stores the lecture templates, build/release CLI, Worker gateway, and platform application code.
- **Separate content origin:** Lectures are served from `https://sst-lecture-content.<subdomain>.workers.dev` (or a custom subdomain), completely isolated from `APP_ORIGIN` (`https://sst-study-platform.vercel.app`).

---

## 2. Cloudflare Workers Free-Plan Limits

| Resource | Free Plan Limit | How SST Uses It |
| --- | --- | --- |
| **Worker requests / day** | **100,000 / day** (resets 00:00 UTC) | **Every lecture asset request counts** because `run_worker_first = true` enforces HMAC verification before `env.ASSETS.fetch()`. Once exhausted, requests fail until the daily reset. |
| **Worker CPU time** | **10 ms** per request | HMAC-SHA256 verification + `env.ASSETS.fetch()` takes < 1 ms. |
| **Static assets per Worker version** | **20,000 files** | All published versions (`v1..vN`) are deployed together. Each lecture version uses ~4 files (0.02% of limit). |
| **Individual asset file size** | **25 MiB** (`26,214,400` bytes) | Enforced locally and in CI by `lecture:verify-published` and `content:assets`. |
| **Worker script size** | **3 MiB** | `content-gateway.js` is ~5 KiB with zero npm runtime dependencies. |

### Capacity Estimate & Mitigations
- A typical lecture open triggers **3–4 Worker requests** (`index.html`, JS bundle, CSS bundle, optional diagram/font) → **~25,000–33,000 lecture opens/day** on the Free plan.
- **Mitigations as traffic grows:** keep lecture bundles compact (few bundled files, inline small SVGs where appropriate), or upgrade to **Workers Paid** ($5/month) when daily opens approach 25k/day.

---

## 3. One-Time Setup Without R2 (No Card Required)

1. **Create a free Cloudflare account** (no credit/debit card needed for Workers + Static Assets).
2. **Install Wrangler locally** and authenticate:
   ```bash
   npm run worker:install
   npx --prefix infra/cloudflare-worker wrangler login
   ```
3. **Verify `APP_ORIGIN` in [`infra/cloudflare-worker/wrangler.toml`](../../infra/cloudflare-worker/wrangler.toml):**
   ```toml
   [vars]
   APP_ORIGIN = "https://sst-study-platform.vercel.app"
   ```
4. **Generate and set the shared HMAC secret** (minimum 32 chars; recommended 64-hex):
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   npx --prefix infra/cloudflare-worker wrangler secret put CONTENT_CAPABILITY_SECRET
   ```
5. **Assemble assets and deploy the Worker:**
   ```bash
   npm run worker:deploy
   ```
   Note the deployed `workers.dev` URL (e.g. `https://sst-lecture-content.<subdomain>.workers.dev`).
6. **Configure Vercel production environment variables:**
   - `ENVIRONMENT=production`
   - `APP_ORIGIN=https://sst-study-platform.vercel.app`
   - `COOKIE_SECURE=true`
   - `MONGODB_URI`, `MONGODB_DB_NAME`
   - `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`
   - `JWT_PRIVATE_KEY_B64`, `JWT_PUBLIC_KEY_B64`
   - `GOOGLE_CLIENT_ID`, `GOOGLE_ALLOWED_HD=sst.scaler.com`
   - `LECTURE_STORAGE_BACKEND=worker_assets`
   - `CONTENT_ORIGIN=https://sst-lecture-content.<subdomain>.workers.dev`
   - `CONTENT_CAPABILITY_SECRET=<exact same 64-hex secret>`
   - `CONTENT_CAPABILITY_TTL_SECONDS=900`

   > **No `LECTURE_S3_*` variables are required.** Production startup (`validate_production_invariants()`) fails closed if `LECTURE_STORAGE_BACKEND=local`, if `CONTENT_CAPABILITY_SECRET` is under 32 characters, or if `CONTENT_ORIGIN` is not a separate `https://` origin from `APP_ORIGIN`.
   >
   > **Custom Worker Domain CSP Reminder:** `vercel.json` allows `https://*.workers.dev` in `Content-Security-Policy` `frame-src`. If `CONTENT_ORIGIN` uses a custom domain/subdomain, pin that exact `https://` origin in `frame-src` in `vercel.json` (replacing or scoping the wildcard) before deploying.

---

## 4. Publishing Workflow (Reproducible Private Release)

1. **Build and release the lecture into `content/published/`:**
   ```bash
   npm run lecture:build -- --id cn-t5-l06
   npm run lecture:release -- --id cn-t5-l06
   ```
   This copies the verified bundle byte-for-byte to `content/published/cn-t5-l06/v<N>/`, computes `source_sha256` and `bundle_checksum`, and appends an immutable entry to `content/published/index.json`.
2. **Back up `content/lectures/` and `content/published/`** to your private content store (never commit them to the public Git repository).
3. **Deploy the Worker with all released versions:**
   ```bash
   npm run worker:deploy
   ```
   (`worker:deploy` runs `npm run content:assets` to verify all checksums, enforce `--min-lectures` safety, write `release-provenance.json`, and rebuild `infra/cloudflare-worker/public/`, then runs `wrangler deploy`.)
4. **Register and activate the version in production MongoDB:**
   With production `MONGODB_URI` and `LECTURE_STORAGE_BACKEND=worker_assets` in your environment:
   ```bash
   npm run lecture:publish -- --id cn-t5-l06
   ```
   In `worker_assets` mode, `scripts/publish_lecture.py` performs **zero storage uploads** — it verifies `content/published/<id>/v<N>/` against `index.json`, probes `{CONTENT_ORIGIN}/c/{token}/lectures/{id}/versions/{v}/manifest.json` (when `CONTENT_ORIGIN` + `CONTENT_CAPABILITY_SECRET` are set, unless `--skip-live-check` is passed) to confirm the Worker serves the exact checksum, atomically updates the `notes` document in MongoDB, and records a `lecture_version_publish` audit log entry.

---

## 5. Rollback (Content & Gateway)

- **Lecture content rollback (instant, zero redeploy):**
  Because `npm run content:assets` deploys **every** released version (`v1..vN`) into Workers Static Assets, rolling back is an instant metadata pointer switch:
  - **UI / API:** Use **Note Studio → Version Manager** or `POST /api/notes/{note_id}/versions/{version}/rollback`.
  - **CLI:** Run `npm run lecture:publish -- --id <note_id> --version <N>` with production env vars.
- **Worker gateway code rollback:**
  ```bash
  npx --prefix infra/cloudflare-worker wrangler rollback
  ```

---

## 6. Immutability Guarantees

- `content/published/index.json` is an **append-only** lock recording contiguous versions `1..N`, `source_sha256`, `tool_commit`, and each version's `bundle_checksum`.
- `.gitattributes` sets `content/published/** -text` so line endings never alter SHA-256 digests between Windows and Linux if synced via a private Git content repo.
- `npm run lecture:release` refuses to overwrite an existing `v<N>` directory and is a no-op if the built checksum matches the latest released version.
- Public CI runs a deterministic synthetic lecture roundtrip (`lecture:new` → `validate` → `build` → `release` → `verify-published` → `worker-assets`) plus Worker contract tests (`tests/test_worker_static_assets_gateway.py`), while private production bundles are verified locally/in protected release environments prior to `worker:deploy`.

---

## 7. Security Model

1. **Authorization on every request (`run_worker_first = true`):**
   `wrangler.toml` sets `run_worker_first = true`, `html_handling = "none"`, and `not_found_handling = "none"`. Every request — including direct `/lectures/...` asset URLs — executes [`content-gateway.js`](../../infra/cloudflare-worker/content-gateway.js) first.
2. **Strict validation before `env.ASSETS.fetch`:**
   The Worker parses `/c/{token}/lectures/{note_id}/versions/{version}/{asset_path}`, rejects unsafe/traversal segments (`%`, `\`, `..`, `_headers`, `_redirects`, `_worker.js`, `.assetsignore`), validates `APP_ORIGIN` with `new URL(...)`, fails closed (`500`) if `CONTENT_CAPABILITY_SECRET` is `< 32` chars or `APP_ORIGIN` is invalid, and enforces strict payload types in `verifyCapabilityWithDetails` (`typeof payload.n === 'string'`, `Number.isInteger(payload.v)`, `Number.isInteger(payload.exp)`, `exp >= nowSec`) before calling `env.ASSETS.fetch`. On `HEAD` requests, `assetResponse.body?.cancel()` is called cleanly.
3. **No asset-cache bypass & error hardening:**
   The Worker never uses the Cloudflare Cache API and caps `Cache-Control` on `200` responses to `private, max-age=${Math.max(0, Math.min(300, exp - nowSec))}`. All error responses (`403`, `404`, `405`, `500`) emit `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy: no-referrer` (plus `Allow: GET, HEAD, OPTIONS` on `405`).
4. **Browser isolation & Lecture Bridge:**
   - Responses include `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: cross-origin`, `Access-Control-Allow-Origin: *` (required for `<iframe sandbox="allow-scripts">` opaque `null` origin without cookies/credentials), and prefix-scoped `Content-Security-Policy` with `connect-src 'none'` and `frame-ancestors {APP_ORIGIN}`.
   - The Reader's `<iframe sandbox="allow-scripts" referrerpolicy="no-referrer">` (`IsolatedLectureFrame`) chunks highlight restores into `<= 24 KB` batches, surfaces a 15-second ready-timeout / expired-session recovery banner (**Reload Session**), and uses the validated `@sst/lecture-bridge` `MessageChannel` protocol.
5. **Verification:**
   - Contract suite: `tests/test_worker_static_assets_gateway.py` (HTML, JS, CSS, SVG, PNG, WOFF2, JSON, `manifest.json`; direct URLs, tampered, expired, wrong-note, wrong-version, wrong-secret, traversal).
   - Live `workerd` probe: `infra/cloudflare-worker/test/live_probe.py` against `wrangler dev`.

---

## 8. Local Development

- **Default (`local` backend):** `npm run dev` starts FastAPI (`:8000`), the local FastAPI content gateway mirror (`:8001` via `api/content_gateway.py`), and Vite (`:5173`).
- **Testing the real Worker locally:**
  1. Create `infra/cloudflare-worker/.dev.vars` (gitignored) with `CONTENT_CAPABILITY_SECRET` and `APP_ORIGIN=http://localhost:5173`.
  2. Run `npm run content:assets` and `npm run worker:dev` (`http://127.0.0.1:8787`).
  3. Set `CONTENT_ORIGIN=http://127.0.0.1:8787` and matching `CONTENT_CAPABILITY_SECRET` in your FastAPI dev environment.

---

## 9. Optional Future Provider: S3 / R2

The hardened S3-compatible adapter (`api/storage/s3.py`) remains available if you ever outgrow Workers Static Assets limits. `S3CompatibleStorage` signs path-style AWS SigV4 requests via a pooled `requests.Session` (`pool_connections=10`, `pool_maxsize=20`) with explicit per-attempt re-signed retries on `GET`/`HEAD` (for transient `429`/`5xx` and connection errors), split connect/read timeouts, `allow_redirects=False`, and `ListObjectsV2` continuation-token cycle protection. To switch later, set `LECTURE_STORAGE_BACKEND=s3` along with `LECTURE_S3_ENDPOINT`, `LECTURE_S3_BUCKET`, `LECTURE_S3_ACCESS_KEY_ID`, and `LECTURE_S3_SECRET_ACCESS_KEY`.

---

## 10. Database Indexes & Optional Scratchpad Cleanup

1. **Database indexes:** Run `python scripts/seed_db.py --indexes-only` against production MongoDB so `annotations`, `annotation_collections`, and `notes` indexes exist before traffic arrives.
2. **Optional one-time Scratchpad cleanup:** Back up with `mongodump --uri="$MONGODB_URI" --collection=scratchpads --out=./backup-scratchpads`, run `python scripts/cleanup_scratchpads.py --dry-run`, then `python scripts/cleanup_scratchpads.py --confirm-drop`.

---

## 11. Protected Automated Release Workflow (GitHub Actions)

For automated, auditable production releases from a private lecture content repository without ever committing private lecture sources to the public repo, use [`.github/workflows/lecture-release.yml`](../../.github/workflows/lecture-release.yml) (`workflow_dispatch`, currently `environment: production`, `concurrency: lecture-release-production`). *(Recommended: move `lecture-release.yml` to a dedicated `production-release` environment with Required Reviewers enabled so unattended `production-smoke.yml` and `recover-pending-deletions.yml` runs on `production` are never paused awaiting manual approval.)*

### Required `production` Environment Secrets
- `PRIVATE_LECTURES_REPO` (`owner/repo` holding `lectures/` and `published/`)
- `PRIVATE_LECTURES_WRITE_TOKEN` (preferred fine-grained read/write token scoped to `PRIVATE_LECTURES_REPO`; falls back to `PRIVATE_LECTURES_TOKEN`)
- `CLOUDFLARE_API_TOKEN` & `CLOUDFLARE_ACCOUNT_ID`
- `MONGODB_URI` (and optional `MONGODB_DB_NAME`, default `sst_study`)
- `CONTENT_ORIGIN` & `CONTENT_CAPABILITY_SECRET`
- `SMOKE_BASE_URL` & `SMOKE_CLIENT_SECRET` (preferred short-lived token exchange, or `SMOKE_BEARER_TOKEN` for post-release `--require-auth` smoke check)

### Pipeline & Rollback
1. Fails closed if `lecture_id` is malformed or any required secret is missing.
2. Checks out the private content repo into `.private-content` (symlinked into gitignored `content/lectures` and `content/published`, with credentials purged from git config).
3. Runs `validate` → `build` → `release` → `verify-published` → `worker-assets --min-lectures 1` and writes release provenance (`release-record.json`, including dry-run index fallback via `$RUNNER_TEMP/dry-run-published-index.json` when `dry_run=true`).
4. Deploys the Cloudflare Worker (`wrangler deploy`), activates the version in MongoDB via `scripts/publish_lecture.py` (with live Worker manifest checksum verification), and runs `python scripts/smoke_prod.py --require-auth` (with automatic CAS compensating rollback on failure).
5. To roll back a release without redeploying, use **Note Studio → Version Manager**, `POST /api/notes/{note_id}/versions/{version}/rollback`, or re-run `lecture-release.yml` with the desired `version` input.
