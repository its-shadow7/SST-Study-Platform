# Backup & Disaster Recovery Runbook

## 1. Recovery Objectives
- **RPO (Recovery Point Objective):** <= 24 hours with daily scheduled exports (or <= 1 hour when MongoDB Atlas Continuous Cloud Backups are enabled).
- **RTO (Recovery Time Objective):** <= 30 minutes for logical collection restore; <= 15 minutes for Cloudflare Worker asset rollback or Vercel deployment rollback.

## 2. Encrypted Logical Database Backup & Restore CLI (`scripts/backup_restore.py`)

Because `mongodump`/`mongorestore` may not be installed in minimal environments, `scripts/backup_restore.py` exports every MongoDB collection in `bson.json_util` Extended JSON encrypted as **Format v2 (`bson_extended_json_enc_v2`)**:
- Each collection is written atomically (`0o700` dir / `0o600` files on POSIX) to `<collection>.json.enc` with magic header `SSTBKP02`, random 12-byte nonce, and **AES-256-GCM** ciphertext whose AAD binds `format`, `backup_id`, `collection`, `count`, and `plaintext_sha256`.
- Per-collection keys and the manifest HMAC key are derived via **HKDF-SHA256** from a 32-byte key (`BACKUP_ENCRYPTION_KEY` or `0o600` `--key-file`) or **Scrypt** (`N=32768, r=8, p=1`) from `BACKUP_ENCRYPTION_PASSPHRASE`.
- `manifest.json` includes `manifest_hmac` (HMAC-SHA256 over canonical manifest metadata) to detect tampering or key mismatches before touching any database.
- Published backup directories are **immutable**: `backup` writes to a fresh sibling staging directory (`.<name>.tmp-<hex>`), cryptographically verifies every collection and `manifest.json` before publishing via a single same-filesystem rename into a non-existent destination, and refuses (`FileExistsError`) if `--out` already exists (valid or invalid). Always pass a unique timestamped path (matching `.github/workflows/scheduled-backup.yml`'s `$RUNNER_TEMP/sst-backup-$(date -u +%Y%m%dT%H%M%SZ)`).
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
- Uses staged atomic collection swap (`__restore_stage_*` + `renameCollection`) with fail-closed staging and rename error handling (refuses to fall back to destructive `delete_many({})` when target collections are non-empty, when any collection has already been swapped, or when `renameCollection` fails for non-capability reasons), automatically calls `ensure_mongo_indexes(db)`, and runs `reconcile_restored_database` to align quota counters.
- Supports `--no-drop` (upsert by `_id`), `--exclude-sessions`, and `--key-file <path>`.
- Supports optional encrypted v2 upload to S3-compatible object storage (`--upload-s3`) with best-effort cleanup of partially uploaded objects on mid-upload failure, and local retention pruning (`python scripts/backup_restore.py prune --dir <backups_dir> --keep-days 30 --min-keep 7 [--key-file <path>] [--confirm]`). Pruning performs full in-memory HMAC-SHA256, AES-256-GCM authentication tag, plaintext checksum, and document-count verification before counting any directory toward `min_keep`, and fails closed without deleting anything when encrypted backups are present and no key/passphrase is configured.

## 2.1 S3-Compatible Off-Site Storage Variables (`--upload-s3`)
| Variable | Required for `--upload-s3` | Description |
| :--- | :--- | :--- |
| `BACKUP_S3_ENDPOINT` | Yes | S3/R2-compatible endpoint URL (`https://` enforced in production). |
| `BACKUP_S3_BUCKET` | Yes | Private object storage bucket name. |
| `BACKUP_S3_ACCESS_KEY_ID` | Yes | Scoped write/delete access key ID for the backup bucket. |
| `BACKUP_S3_SECRET_ACCESS_KEY` | Yes | Secret access key matching `BACKUP_S3_ACCESS_KEY_ID`. |
| `BACKUP_S3_REGION` | No (default: `auto`) | SigV4 signing region (e.g. `auto` for Cloudflare R2, `ap-south-1` for AWS S3). |
| `BACKUP_S3_PREFIX` | No (default: `db-backups`) | Base object key prefix (`<prefix>/<timestamp>-<backup_id>/...`). |

## 2.2 Scheduled Automated Backups & Restore Verification
- [`.github/workflows/scheduled-backup.yml`](../.github/workflows/scheduled-backup.yml) runs daily at `02:30 UTC` (and supports `workflow_dispatch` with `dry_run` defaulting to `true`). It requires `BACKUP_ENCRYPTION_KEY` (32-byte base64url key; CLI also supports `BACKUP_ENCRYPTION_PASSPHRASE` and `0o600` `--key-file`) and `BACKUP_S3_*` when uploading, creates and verifies an encrypted v2 backup without storing plaintext or uploading CI artifacts, and cleans `$RUNNER_TEMP` in `if: always()`.
- Real-MongoDB encrypted backup, verification, staged restore, and quota reconciliation are tested in `tests/integration/test_mongo_integration.py::test_mongo_encrypted_backup_verify_staged_restore_and_reconciliation` (executed in CI against MongoDB 7).

## 3. Incident Recovery Scenarios
1. **Bad HTML Lecture Release:** Use the Note Studio version rollback UI or `POST /api/notes/{note_id}/versions/{version}/rollback` (atomic CAS rollback). Live smoke failures during GitHub Actions `lecture-release.yml` automatically roll back or compensate first-time activations.
2. **Accidental Data Deletion / Corruption:** Verify the latest backup with `scripts/backup_restore.py verify`, restore into a disposable staging database (`MONGODB_DB_NAME=sst_study_restore_test`) to verify counts/indexes/records, then schedule production maintenance before restoring and checking `/api/health/ready`.
3. **Compromised JWT or Capability Secrets:** Rotate `JWT_PRIVATE_KEY_B64` / `JWT_PUBLIC_KEY_B64` (via `python scripts/generate_keys.py`) and `CONTENT_CAPABILITY_SECRET` across Vercel + Cloudflare Worker immediately. Users will transparently re-authenticate or rotate via `/api/auth/refresh`.
4. **Existing Backup Destination or Legacy Hidden `.old-*` Directory:** Do **not** overwrite or delete the directory. Verify it in place first (`BACKUP_ENCRYPTION_KEY="<key>" python scripts/backup_restore.py verify --dir <path>` or `--key-file <path>`). If a valid backup from an older version is found under a hidden `.<name>.old-*` directory, rename it to a clean non-hidden timestamped directory (e.g. `mv .backup.old-<hex> backup-recovered-YYYYMMDDTHHMMSSZ`) after verification passes, and always direct new `backup --out` runs to a fresh timestamped path.
