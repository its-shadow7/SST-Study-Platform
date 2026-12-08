# Backup & Disaster Recovery Runbook

## 1. Recovery Objectives
- **RPO (Recovery Point Objective):** <= 24 hours with daily scheduled exports (or <= 1 hour when MongoDB Atlas Continuous Cloud Backups are enabled).
- **RTO (Recovery Time Objective):** <= 30 minutes for logical collection restore; <= 15 minutes for Cloudflare Worker asset rollback or Vercel deployment rollback.

## 2. Logical Database Backup & Restore CLI (`scripts/backup_restore.py`)

Because `mongodump`/`mongorestore` may not be installed in minimal environments, `scripts/backup_restore.py` exports every MongoDB collection in `bson.json_util` Extended JSON format (preserving `ObjectId`, `datetime`, and nested documents) alongside a SHA-256 `manifest.json`.

### Create a Backup
```bash
python scripts/backup_restore.py backup --out backups/2026-05-01
```
Backed-up collections: `users`, `sessions`, `bookmarks`, `notes`, `comments`, `notifications`, `quiz_attempts`, `annotations`, `annotation_collections`, `annotation_quotas`, `moderation_logs`.

### Verify Backup Integrity
```bash
python scripts/backup_restore.py verify --dir backups/2026-05-01
```
Validates `manifest.json`, path containment, exact document counts, and SHA-256 checksums for every collection JSON file.

### Restore a Backup
```bash
python scripts/backup_restore.py restore --dir backups/2026-05-01 --confirm
```
- Refuses to modify the target database unless `--confirm` is passed.
- Runs `verify_backup` automatically before touching any collection.
- Use `--no-drop` if merging rather than replacing existing documents.
- After restoring into a fresh cluster, run `python scripts/seed_db.py --indexes-only` (or `npm run bootstrap`) to ensure all MongoDB indexes exist.

## 3. Incident Recovery Scenarios
1. **Bad HTML Lecture Release:** Use the Note Studio version rollback UI or `POST /api/notes/{note_id}/versions/{version}/rollback` (atomic CAS rollback). Live smoke failures during GitHub Actions `lecture-release.yml` automatically roll back or compensate first-time activations.
2. **Accidental Data Deletion / Corruption:** Verify the latest backup with `scripts/backup_restore.py verify`, restore to a staging database first to inspect, then restore to production with `--confirm` and verify `/api/health/ready`.
3. **Compromised JWT or Capability Secrets:** Rotate `JWT_PRIVATE_KEY_B64` / `JWT_PUBLIC_KEY_B64` (via `python scripts/generate_keys.py`) and `CONTENT_CAPABILITY_SECRET` across Vercel + Cloudflare Worker immediately. Users will transparently re-authenticate or rotate via `/api/auth/refresh`.
