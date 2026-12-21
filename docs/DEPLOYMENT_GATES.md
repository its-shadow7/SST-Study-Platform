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

## 2. Protect GitHub Environments (`Settings -> Environments`)
1. **Three separated environments (configured in workflows):**
   - **`production-release`** (`.github/workflows/lecture-release.yml`): Enable **Required reviewers** so publishing a private lecture requires explicit maintainer sign-off.
   - **`production`** (`.github/workflows/production-smoke.yml`, `.github/workflows/recover-pending-deletions.yml`, `.github/workflows/scheduled-backup.yml`): Keep scoped strictly to `main` **without** blocking Required Reviewers so unattended cron backups (`02:30 UTC`), deletion recovery (`03:00 UTC`), and automatic deployment smoke checks run without stalling.
   - **`staging`** (`.github/workflows/staging-smoke.yml`): Manual `workflow_dispatch`-only read-only smoke checks using dedicated staging secrets (`SMOKE_BASE_URL` restricted to HTTPS and rejecting the production origin, plus `SMOKE_CLIENT_SECRET` or `SMOKE_BEARER_TOKEN`). Never reuse production credentials in `staging`.
2. **Authenticated Read-Only Smoke Secret (Required):**
   - Generate a random secret (`>= 32` chars, e.g. `python -c "import secrets; print(secrets.token_hex(32))"`).
   - Set **`SMOKE_CLIENT_SECRET`** in **Vercel Production Environment Variables** AND in **GitHub `production` Environment Secrets** (and replicate in **`production-release`** for post-activation lecture-release smoke verification). Use a separate secret in **Vercel Staging** and GitHub **`staging`**.
   - Set **`SMOKE_BASE_URL`** in GitHub `production` (and `production-release`) Environment Secrets (e.g. `https://sst-study-platform.vercel.app`), and set a separate staging URL in GitHub `staging`.
   - Do **not** rely on a personal long-lived `SMOKE_BEARER_TOKEN`; `scripts/smoke_prod.py` exchanges `SMOKE_CLIENT_SECRET` at `POST /api/auth/smoke-token` for a 120-second `read_only_smoke` JWT. `.github/workflows/production-smoke.yml` and `.github/workflows/staging-smoke.yml` fail closed if authentication is missing.
3. **Protected Private Lecture Release Secrets (`production-release` — `.github/workflows/lecture-release.yml`):**
   - `PRIVATE_LECTURES_REPO`: `owner/private-repo` holding `lectures/` and `published/`.
   - `PRIVATE_LECTURES_WRITE_TOKEN` (preferred, or `PRIVATE_LECTURES_TOKEN`): Fine-grained PAT or GitHub App installation token scoped **only** to `PRIVATE_LECTURES_REPO` with `Contents: Read and Write` (never grant write scope to the public app repo).
   - `CLOUDFLARE_API_TOKEN` & `CLOUDFLARE_ACCOUNT_ID`
   - `MONGODB_URI` & `MONGODB_DB_NAME` (default: `sst_study`)
   - `CONTENT_ORIGIN` & `CONTENT_CAPABILITY_SECRET`
4. **Operational CLI Scripts, Scheduled Recovery & Encrypted Backups:**
   - Pending deletion recovery (`.github/workflows/recover-pending-deletions.yml`): runs on a daily cron (`0 3 * * *`) with `--confirm` and supports manual `workflow_dispatch` defaulting to dry-run (`confirm: false`); destructive manual runs require `confirm_phrase: "RECOVER"`. Requires `MONGODB_URI` (and strongly recommended `UPSTASH_REDIS_REST_URL` + `UPSTASH_REDIS_REST_TOKEN` for Redis CSRF epoch revocation). CLI: `python scripts/recover_pending_deletions.py --limit 50 [--confirm]`.
   - Scheduled encrypted backups (`.github/workflows/scheduled-backup.yml`): runs daily at `02:30 UTC` (and `workflow_dispatch` with `dry_run: true` default). The workflow requires `MONGODB_URI`, `BACKUP_ENCRYPTION_KEY` (CLI also supports `BACKUP_ENCRYPTION_PASSPHRASE` / `--key-file`), and `BACKUP_S3_ENDPOINT`, `BACKUP_S3_BUCKET`, `BACKUP_S3_ACCESS_KEY_ID`, `BACKUP_S3_SECRET_ACCESS_KEY` (plus optional `BACKUP_S3_REGION`, `BACKUP_S3_PREFIX`).
   - Annotation quota reconciliation: `python scripts/sync_annotation_quotas.py [--confirm]` (reconciles both active records and stale/orphan quota documents per user).
   - GitHub Actions supply-chain pinning: all actions across `.github/workflows/*.yml` are pinned to full 40-hex commit SHAs (`checkout`, `setup-python`, `setup-node`, `upload-artifact`) with Dependabot monitoring `/`, `/api`, `/web`, `/infra/cloudflare-worker`, and `github-actions`.
