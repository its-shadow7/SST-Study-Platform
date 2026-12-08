# Backup & Disaster Recovery Runbook

## 1. Recovery Objectives
- **RPO (Recovery Point Objective):** <= 24 hours with daily scheduled exports (or <= 1 hour when MongoDB Atlas Continuous Cloud Backups are enabled).
- **RTO (Recovery Time Objective):** <= 30 minutes for logical collection restore; <= 15 minutes for Cloudflare Worker asset rollback or Vercel deployment rollback.

## 2. Logical Database Backup & Restore CLI (`scripts/backup_restore.py`)

Because `mongodump`/`mongorestore` may not be installed in minimal environments, `scripts/backup_restore.py` exports every MongoDB collection in `bson.json_util` Extended JSON format (preserving `ObjectId`, `datetime`, and nested documents) alongside a SHA-256 `manifest.json` and recorded index names.

### Create a Backup
```bash
python scripts/backup_restore.py backup --out backups/2026-05-01
```
Backed-up collections: `users`, `sessions`, `bookmarks`, `notes`, `comments`, `notifications`, `quiz_attempts`, `annotations`, `annotation_collections`, `annotation_quotas`, `moderation_logs`.

### Verify Backup Integrity
```bash
python scripts/backup_restore.py verify --dir backups/2026-05-01
```
Validates `manifest.json`, rejects symlinks/path traversal, verifies exact document counts, and checks SHA-256 checksums for every collection JSON file.

### Restore a Backup (Disposable / Matching Target Database)
```bash
python scripts/backup_restore.py restore --dir backups/2026-05-01 --target-db sst_study_restore_test --confirm
```
Safety checks enforced by `restore`:
- Refuses unless `--confirm` and `--target-db <db_name>` (matching the active MongoDB database name) are both passed.
- Refuses to overwrite non-empty collections unless `--allow-non-empty` is explicitly provided.
- Verifies all SHA-256 checksums and parses all collection payloads before touching the target database.
- Automatically runs `ensure_mongo_indexes(db)` after restoring documents so all unique, TTL, and compound indexes are rebuilt.
- Use `--no-drop` (`--allow-non-empty` required if collections contain rows) to upsert by `_id` rather than dropping collections first.

## 3. Incident Recovery Scenarios
1. **Bad HTML Lecture Release:** Use the Note Studio version rollback UI or `POST /api/notes/{note_id}/versions/{version}/rollback` (atomic CAS rollback). Live smoke failures during GitHub Actions `lecture-release.yml` automatically roll back or compensate first-time activations.
2. **Accidental Data Deletion / Corruption:** Verify the latest backup with `scripts/backup_restore.py verify`, restore into a disposable staging database (`MONGODB_DB_NAME=sst_study_restore_test`) to verify counts/indexes/records, then schedule production maintenance before restoring and checking `/api/health/ready`.
3. **Compromised JWT or Capability Secrets:** Rotate `JWT_PRIVATE_KEY_B64` / `JWT_PUBLIC_KEY_B64` (via `python scripts/generate_keys.py`) and `CONTENT_CAPABILITY_SECRET` across Vercel + Cloudflare Worker immediately. Users will transparently re-authenticate or rotate via `/api/auth/refresh`.
