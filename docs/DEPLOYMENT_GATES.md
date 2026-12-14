# GitHub Merge & Deployment Gates

> **Verified Repository Status (2026-12-07 via GitHub API `/repos/its-shadow7/SST-Study-Platform/branches/main`):**
> `protected: false`, `required_status_checks.enforcement_level: off` (ruleset `rule1` currently has enforcement disabled and no required status-check rule; `/rulesets` and `/environments/production` administration require owner/admin credentials).
> Because repository rulesets and environment approvals cannot be modified from unauthenticated/read-only tooling, the repository owner must complete the steps below in GitHub UI.

## 1. Enable `main` Branch Ruleset (`Settings -> Rules -> Rulesets -> rule1`)
1. **Enforcement status:** Change from **Disabled** to **Active**.
2. **Target branch:** `main` (default branch).
3. **Bypass list:** Do **not** allow bypassing required status checks.
4. **Branch protections:**
   - Enable **Restrict deletions** (block branch deletion).
   - Enable **Block force pushes**.
5. **Require a pull request before merging:**
   - Required approvals: **1** (where the collaboration model permits).
   - Enable **Dismiss stale pull request approvals when new commits are pushed**.
   - Enable **Require review from Code Owners** (uses `.github/CODEOWNERS`).
   - Enable **Require conversation resolution before merging**.
6. **Require status checks to pass before merging:**
   - Enable **Require branches to be up to date before merging**.
   - Add required check: **`CI Required Gate`** (job `ci-gate` in `.github/workflows/ci.yml`, which gates `Backend Tests (FastAPI + Pytest)`, `MongoDB 7 Integration Tests`, `Redis 7 Lua & Nonce Integration Tests`, `Browser E2E Tests (Playwright + Chromium)`, and `Frontend Tests & Build (React 19 + Vitest + Vite)`).

## 2. Protect Production Environments (`Settings -> Environments`)
1. **Separate manual approval from unattended automation (Recommended):**
   - Put `.github/workflows/lecture-release.yml` on a dedicated **`production-release`** (or **`production-publish`**) environment with **Required reviewers** enabled so publishing a private lecture requires explicit maintainer sign-off.
   - Keep `.github/workflows/production-smoke.yml` (runs on `deployment_status` / `workflow_dispatch`) and `.github/workflows/recover-pending-deletions.yml` (runs daily at `0 3 * * *` UTC cron) on the **`production`** environment scoped strictly to `main` (without blocking Required Reviewers, which would otherwise pause unattended cron/smoke runs awaiting manual approval). Replicate only the read/recovery secrets required by those jobs.
   - *(Note: `.github/workflows/lecture-release.yml` currently targets `environment: production`; if Required Reviewers are enabled directly on `production`, scheduled deletion recovery and automatic smoke triggers will queue for manual approval until separated to `production-release`.)*
2. **Authenticated Read-Only Smoke Secret (Required):**
   - Generate a random secret (`>= 32` chars, e.g. `python -c "import secrets; print(secrets.token_hex(32))"`).
   - Set **`SMOKE_CLIENT_SECRET`** in **Vercel Production Environment Variables** AND in **GitHub `production` Environment Secrets**.
   - Set **`SMOKE_BASE_URL`** in GitHub `production` Environment Secrets (e.g. `https://sst-study-platform.vercel.app`).
   - Do **not** rely on a personal long-lived `SMOKE_BEARER_TOKEN`; `scripts/smoke_prod.py` exchanges `SMOKE_CLIENT_SECRET` at `POST /api/auth/smoke-token` for a 120-second `read_only_smoke` JWT. `.github/workflows/production-smoke.yml` fails closed if authentication is missing.
3. **Protected Private Lecture Release Secrets (`.github/workflows/lecture-release.yml`):**
   - `PRIVATE_LECTURES_REPO`: `owner/private-repo` holding `lectures/` and `published/`.
   - `PRIVATE_LECTURES_WRITE_TOKEN` (preferred, or `PRIVATE_LECTURES_TOKEN`): Fine-grained PAT or GitHub App installation token scoped **only** to `PRIVATE_LECTURES_REPO` with `Contents: Read and Write` (never grant write scope to the public app repo).
   - `CLOUDFLARE_API_TOKEN` & `CLOUDFLARE_ACCOUNT_ID`
   - `MONGODB_URI` & `MONGODB_DB_NAME` (default: `sst_study`)
   - `CONTENT_ORIGIN` & `CONTENT_CAPABILITY_SECRET`
4. **Operational CLI Scripts & Scheduled Recovery:**
   - Pending deletion recovery (`.github/workflows/recover-pending-deletions.yml`): runs on a daily cron (`0 3 * * *`) with `--confirm` and supports manual `workflow_dispatch` defaulting to dry-run (`confirm: false`). CLI: `python scripts/recover_pending_deletions.py --limit 50 [--confirm]`.
   - Annotation quota reconciliation: `python scripts/sync_annotation_quotas.py [--confirm]` (reconciles both active records and stale/orphan quota documents per user).
   - GitHub Actions supply-chain pinning: all actions across `.github/workflows/*.yml` are pinned to full 40-hex commit SHAs (`checkout`, `setup-python`, `setup-node`, `upload-artifact`) with Dependabot monitoring `/`, `/api`, `/web`, `/infra/cloudflare-worker`, and `github-actions`.
