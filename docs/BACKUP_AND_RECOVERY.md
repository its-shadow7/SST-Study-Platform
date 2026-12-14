# Backup & Disaster Recovery Runbook

## 1. Recovery Objectives
- **RPO (Recovery Point Objective):** <= 24 hours with daily scheduled exports (or <= 1 hour when MongoDB Atlas Continuous Cloud Backups are enabled).
- **RTO (Recovery Time Objective):** <= 30 minutes for logical collection restore; <= 15 minutes for Cloudflare Worker asset rollback or Vercel deployment rollback.

## 2. Encrypted Logical Database Backup & Restore CLI (`scripts/backup_restore.py`)

Because `mongodump`/`mongorestore` may not be installed in minimal environments, `scripts/backup_restore.py` exports every MongoDB collection in `bson.json_util` Extended JSON encrypted as **Format v2 (`bson_extended_json_enc_v2`)**:
- Each collection is written atomically (`0o700` dir / `0o600` files on POSIX) to `<collection>.json.enc` with magic header `SSTBKP02`, random 12-byte nonce, and **AES-256-GCM** ciphertext whose AAD binds `format`, `backup_id`, `collection`, `count`, and `plaintext_sha256`.
- Per-collection keys and the manifest HMAC key are derived via **HKDF-SHA256** from a 32-byte key (`BACKUP_ENCRYPTION_KEY` or `0o600` `--key-file`) or **Scrypt** (`N=32768, r=8, p=1`) from `BACKUP_ENCRYPTION_PASSPHRASE`.
- `manifest.json` includes `manifest_hmac` (HMAC-SHA256 over canonical manifest metadata) to detect tampering or key mismatches before touching any database.
- Plaintext backups (`bson_extended_json_v1`) are **refused in production** (`ENVIRONMENT=production` / `VERCEL_ENV=production`) and require `--allow-plaintext` explicitly in non-production environments.

### Create an Encrypted Backup
```bash
# Using a 32-byte base64url key (BACKUP_ENCRYPTION_KEY) or 0o600 --key-file
BACKUP_ENCRYPTION_KEY="<base64url-32-bytes>" python scripts/backup_restore.py backup --out backups/2026-05-01
# Optional: exclude transient refresh session collections
BACKUP_ENCRYPTION_KEY="<base64url-32-bytes>" python scripts/backup_restore.py backup --out backups/2026-05-01 --exclude-sessions
```
Backed-up collections (`12`): `users`, `sessions`, `refresh_token_history`, `bookmarks`, `notes`, `comments`, `notifications`, `quiz_attempts`, `annotations`, `annotation_collections`, `annotation_quotas`, `moderation_logs`.

### Verify Backup Integrity & Decryptability
```bash
BACKUP_ENCRYPTION_KEY="<base64url-32-bytes>" python scripts/backup_restore.py verify --dir backups/2026-05-01
```
Rejects symlinks and path traversal, verifies `manifest_hmac`, validates ciphertext SHA-256 and nonce matching, decrypts every AES-256-GCM envelope, and verifies plaintext SHA-256 and exact document counts.

### Restore a Backup (Disposable / Matching Target Database)
```bash
# Dry-run verification without database writes:
BACKUP_ENCRYPTION_KEY="<base64url-32-bytes>" python scripts/backup_restore.py restore --dir backups/2026-05-01 --target-db sst_study_restore_test --dry-run

# Confirmed staged restore:
BACKUP_ENCRYPTION_KEY="<base64url-32-bytes>" python scripts/backup_restore.py restore --dir backups/2026-05-01 --target-db sst_study_restore_test --confirm
```
Safety checks enforced by `restore`:
- Refuses unless `--target-db <db_name>` matches the active MongoDB database name and `--confirm` (or `--dry-run`) is passed.
- Refuses production restores unless `--allow-production` is explicitly specified.
- Refuses to overwrite non-empty collections unless `--allow-non-empty` is explicitly provided.
- Decrypts and verifies all HMACs/checksums/BSON payloads before mutating the target database.
- Uses staged atomic collection swap (`__restore_staging_*` + `rename` with safe fallback), automatically calls `ensure_mongo_indexes(db)`, and runs `reconcile_restored_database` to align quota counters.
- Supports `--no-drop` (upsert by `_id`), `--exclude-sessions`, and `--key-file <path>`.

## 3. Incident Recovery Scenarios
1. **Bad HTML Lecture Release:** Use the Note Studio version rollback UI or `POST /api/notes/{note_id}/versions/{version}/rollback` (atomic CAS rollback). Live smoke failures during GitHub Actions `lecture-release.yml` automatically roll back or compensate first-time activations.
2. **Accidental Data Deletion / Corruption:** Verify the latest backup with `scripts/backup_restore.py verify`, restore into a disposable staging database (`MONGODB_DB_NAME=sst_study_restore_test`) to verify counts/indexes/records, then schedule production maintenance before restoring and checking `/api/health/ready`.
3. **Compromised JWT or Capability Secrets:** Rotate `JWT_PRIVATE_KEY_B64` / `JWT_PUBLIC_KEY_B64` (via `python scripts/generate_keys.py`) and `CONTENT_CAPABILITY_SECRET` across Vercel + Cloudflare Worker immediately. Users will transparently re-authenticate or rotate via `/api/auth/refresh`.
