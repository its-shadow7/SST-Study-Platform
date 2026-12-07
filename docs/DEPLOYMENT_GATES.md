# GitHub Merge & Deployment Gates

> **Verified Repository Status (2026-12-07 via GitHub API `/repos/its-shadow7/SST-Study-Platform/branches/main`):**
> `protected: false`, `required_status_checks.enforcement_level: off`.
> Because repository branch rulesets cannot be enforced solely from files in Git, the repository owner must enable the following settings in GitHub (`Settings -> Rules -> Rulesets` and `Settings -> Environments -> production`).

## Required `main` Branch Ruleset Checklist
1. **Target branch:** `main` (default branch).
2. **Restrict deletions:** Enabled (prevent branch deletion).
3. **Block force pushes:** Enabled.
4. **Require a pull request before merging:**
   - Required approvals: at least `1` (recommended for team repos).
   - Dismiss stale pull request approvals when new commits are pushed.
   - Require conversation resolution before merging.
5. **Require status checks to pass before merging:**
   - Require branches to be up to date before merging.
   - Required status checks:
     - `CI Required Gate` (`ci-gate` aggregate check)
     - Or individually: `Backend Tests (FastAPI + Pytest)`, `MongoDB 7 Integration Tests`, `Redis 7 Lua & Nonce Integration Tests`, `Browser E2E Tests (Playwright + Chromium)`, `Frontend Tests & Build (React 19 + Vitest + Vite)`.

## Production Environment Checklist (`Settings -> Environments -> production`)
1. **Deployment protection:** Optionally require manual deployment reviewers before `production` workflows run.
2. **Smoke check secrets (`.github/workflows/production-smoke.yml`):**
   - `SMOKE_BASE_URL` (e.g., `https://sst-study-platform.vercel.app`)
   - `SMOKE_BEARER_TOKEN` (valid student/staff bearer token so authenticated `/api/notes`, note detail, and comments checks run instead of warning/skipping)
3. **Protected Private Lecture Release secrets (`.github/workflows/lecture-release.yml`):**
   - `PRIVATE_LECTURES_REPO` (`owner/repo` containing `lectures/` and `published/`)
   - `PRIVATE_LECTURES_TOKEN` (fine-grained read token for `PRIVATE_LECTURES_REPO`)
   - `CLOUDFLARE_API_TOKEN` & `CLOUDFLARE_ACCOUNT_ID`
   - `MONGODB_URI` & `MONGODB_DB_NAME` (default: `sst_study`)
   - `CONTENT_ORIGIN` & `CONTENT_CAPABILITY_SECRET`
4. **Pending Account Deletion Recovery (`.github/workflows/recover-pending-deletions.yml`):**
   - Uses `MONGODB_URI` (and optional `MONGODB_DB_NAME`).
   - Defaults to `confirm: false` (dry-run). Operators inspect the pending `user_id` list first, then dispatch with `confirm: true` to complete interrupted `deletion_pending` cleanups.
   - Equivalent CLI: `python scripts/recover_pending_deletions.py --limit 50` (dry-run) / `--confirm` (execute).
5. **Annotation Quota Reconciliation (`scripts/sync_annotation_quotas.py`):**
   - Run `python scripts/sync_annotation_quotas.py` (dry-run) or `--confirm` against production MongoDB if pre-existing `annotations` / `annotation_collections` records need eager `annotation_quotas` initialization.
