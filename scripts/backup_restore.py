"""MongoDB encrypted backup, verification, staged restore, and reconciliation CLI."""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import errno
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import uuid

from bson import json_util
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

# Ensure project root is importable when invoked directly (`python scripts/backup_restore.py ...`)
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from api.core.collections import Collections
from api.core.config import settings
from api.core.database import ensure_mongo_indexes

DEFAULT_COLLECTIONS: List[str] = [
    Collections.USERS,
    Collections.SESSIONS,
    Collections.REFRESH_TOKEN_HISTORY,
    Collections.BOOKMARKS,
    Collections.NOTES,
    Collections.COMMENTS,
    Collections.NOTIFICATIONS,
    Collections.QUIZ_ATTEMPTS,
    Collections.ANNOTATIONS,
    Collections.ANNOTATION_COLLECTIONS,
    Collections.ANNOTATION_QUOTAS,
    Collections.MODERATION_LOGS,
]
_SESSION_COLLECTIONS = frozenset({Collections.SESSIONS, Collections.REFRESH_TOKEN_HISTORY})
_ALLOWED_COLLECTIONS = frozenset(DEFAULT_COLLECTIONS)

FORMAT_PLAINTEXT_V1 = "bson_extended_json_v1"
FORMAT_ENCRYPTED_V2 = "bson_extended_json_enc_v2"
_ENC_FILE_MAGIC = b"SSTBKP02"
_SCRYPT_N = 2**15
_SCRYPT_R = 8
_SCRYPT_P = 1


def _is_production_runtime() -> bool:
    return bool(
        getattr(settings, "is_production", False)
        or os.getenv("ENVIRONMENT", "").strip().lower() == "production"
        or os.getenv("VERCEL_ENV", "").strip().lower() == "production"
    )


def _as_utc(dt: Any) -> Optional[datetime]:
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except ValueError:
            return None
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(val: str) -> bytes:
    clean = val.strip()
    padding = "=" * (-len(clean) % 4)
    return base64.urlsafe_b64decode((clean + padding).encode("ascii"))


def _decode_32b_key(raw_key: str | bytes) -> bytes:
    if isinstance(raw_key, bytes):
        if len(raw_key) == 32:
            return raw_key
        raw_str = raw_key.decode("utf-8").strip()
    else:
        raw_str = raw_key.strip()
    try:
        decoded = _b64url_decode(raw_str)
    except Exception as exc:
        raise ValueError("Invalid base64url backup encryption key.") from exc
    if len(decoded) != 32:
        raise ValueError("Backup encryption key must decode to exactly 32 bytes (256 bits).")
    return decoded


def _read_key_file(key_file: Path) -> bytes:
    if key_file.is_symlink():
        raise ValueError(f"Symlink rejected for backup key file: {key_file}")
    if not key_file.is_file():
        raise FileNotFoundError(f"Backup key file not found: {key_file}")
    st = os.stat(key_file)
    if os.name != "nt" and (stat.S_IMODE(st.st_mode) & 0o077) != 0:
        raise ValueError(
            f"Backup key file '{key_file}' permissions are too permissive; require 0o600."
        )
    raw = key_file.read_bytes()
    stripped = raw.strip()
    if len(raw) == 32 and not stripped.isascii():
        return raw
    try:
        return _decode_32b_key(stripped.decode("utf-8"))
    except ValueError:
        if len(raw) == 32:
            return raw
        raise


def _resolve_encryption_material(
    encryption_key: Optional[str | bytes] = None,
    passphrase: Optional[str] = None,
    key_file: Optional[Path] = None,
) -> Optional[Tuple[str, Any]]:
    """
    Resolves backup encryption material from explicit arguments, `--key-file`,
    or `BACKUP_ENCRYPTION_KEY` / `BACKUP_ENCRYPTION_PASSPHRASE` env vars.
    Returns `("key", 32B_key)` or `("passphrase", str_passphrase)` or `None`.
    """
    if encryption_key is not None and (
        (isinstance(encryption_key, bytes) and len(encryption_key) > 0)
        or (isinstance(encryption_key, str) and encryption_key.strip())
    ):
        return "key", _decode_32b_key(encryption_key)
    if key_file is not None:
        return "key", _read_key_file(Path(key_file))
    if passphrase is not None and passphrase.strip():
        return "passphrase", passphrase

    env_key = os.getenv("BACKUP_ENCRYPTION_KEY", "").strip()
    if env_key:
        return "key", _decode_32b_key(env_key)
    env_pass = os.getenv("BACKUP_ENCRYPTION_PASSPHRASE", "").strip()
    if env_pass:
        return "passphrase", env_pass
    return None


def _validate_scrypt_params(n: Any, r: Any, p: Any) -> Tuple[int, int, int]:
    if isinstance(n, bool) or not isinstance(n, int):
        raise ValueError("Invalid Scrypt parameter 'n' in backup manifest.")
    if isinstance(r, bool) or not isinstance(r, int):
        raise ValueError("Invalid Scrypt parameter 'r' in backup manifest.")
    if isinstance(p, bool) or not isinstance(p, int):
        raise ValueError("Invalid Scrypt parameter 'p' in backup manifest.")
    if n < (2**12) or n > (2**17) or (n & (n - 1)) != 0:
        raise ValueError(f"Unsafe Scrypt parameter n={n} in backup manifest.")
    if r < 1 or r > 16:
        raise ValueError(f"Unsafe Scrypt parameter r={r} in backup manifest.")
    if p < 1 or p > 4:
        raise ValueError(f"Unsafe Scrypt parameter p={p} in backup manifest.")
    return n, r, p


def _derive_master_key(mode: str, secret: Any, kdf_meta: dict) -> bytes:
    if mode == "key":
        return bytes(secret)
    if mode == "passphrase":
        salt = _b64url_decode(str(kdf_meta["salt_b64"]))
        raw_n = kdf_meta.get("n", _SCRYPT_N)
        raw_r = kdf_meta.get("r", _SCRYPT_R)
        raw_p = kdf_meta.get("p", _SCRYPT_P)
        n, r, p = _validate_scrypt_params(raw_n, raw_r, raw_p)
        kdf = Scrypt(salt=salt, length=32, n=n, r=r, p=p)
        return kdf.derive(str(secret).encode("utf-8"))
    raise ValueError(f"Unsupported key mode: {mode}")


def _hkdf_subkey(master_key: bytes, salt: bytes, info: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        info=info,
    ).derive(master_key)


def _collection_aad(
    *,
    backup_id: str,
    col_name: str,
    count: int,
    plaintext_sha256: str,
) -> bytes:
    payload = {
        "format": FORMAT_ENCRYPTED_V2,
        "backup_id": backup_id,
        "collection": col_name,
        "count": count,
        "plaintext_sha256": plaintext_sha256,
    }
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _compute_manifest_hmac(manifest_without_hmac: dict, hmac_key: bytes) -> str:
    canonical = json.dumps(
        manifest_without_hmac, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return hmac.new(hmac_key, canonical, hashlib.sha256).hexdigest()


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    if target.is_symlink():
        raise ValueError(f"Symlink rejected for backup output file: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(target.parent, 0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if os.name != "nt":
            os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _resolve_contained_backup_file(backup_dir: Path, filename: str) -> Path:
    if not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
        raise ValueError(f"Invalid backup filename: {filename!r}")
    root_real = backup_dir.resolve()
    candidate = backup_dir / filename
    if candidate.is_symlink():
        raise ValueError(f"Symlink rejected in backup directory: {filename}")
    target = candidate.resolve()
    if not target.is_relative_to(root_real) or not target.is_file():
        raise FileNotFoundError(f"Missing collection backup file: {filename}")
    return target


def backup_database(
    db,
    output_dir: Path,
    collections: Optional[Iterable[str]] = None,
    *,
    encryption_key: Optional[str | bytes] = None,
    passphrase: Optional[str] = None,
    key_file: Optional[Path] = None,
    allow_plaintext: bool = False,
    exclude_sessions: bool = False,
) -> dict:
    """
    Export collections to `output_dir` as AES-256-GCM encrypted (`bson_extended_json_enc_v2`)
    or (only outside production with `allow_plaintext=True`) Extended JSON (`bson_extended_json_v1`).
    """
    material = _resolve_encryption_material(encryption_key, passphrase, key_file)
    if material is None:
        if _is_production_runtime():
            raise ValueError(
                "Plaintext backups are strictly refused in production; configure encryption key or passphrase."
            )
        if not allow_plaintext:
            raise ValueError(
                "Encryption key or passphrase is required; pass allow_plaintext=True / --allow-plaintext outside production."
            )

    if output_dir.is_symlink():
        raise ValueError(f"Symlink rejected for backup output directory: {output_dir}")

    target_dir = (
        output_dir
        if (output_dir.name and output_dir.name not in (".", ".."))
        else output_dir.resolve()
    )
    if target_dir.exists() or target_dir.is_symlink():
        raise FileExistsError(
            f"Refusing to overwrite existing backup destination: {target_dir}. "
            "Published backup directories are immutable; specify a new destination path."
        )
    parent_dir = target_dir.parent
    parent_dir.mkdir(parents=True, exist_ok=True)
    staging_dir = parent_dir / f".{target_dir.name}.tmp-{uuid.uuid4().hex}"
    staging_dir.mkdir(mode=0o700)
    if os.name != "nt":
        os.chmod(staging_dir, 0o700)

    target_collections = list(DEFAULT_COLLECTIONS if collections is None else collections)
    if exclude_sessions:
        target_collections = [c for c in target_collections if c not in _SESSION_COLLECTIONS]
    allow_unlisted = any(c not in _ALLOWED_COLLECTIONS for c in target_collections)

    files_manifest: Dict[str, dict] = {}
    manifest: Dict[str, Any] = {}

    try:
        if material is None:
            for col_name in target_collections:
                col = db[col_name]
                docs = list(col.find({}))
                out_file = staging_dir / f"{col_name}.json"
                raw_bytes = json_util.dumps(docs, indent=2).encode("utf-8")
                _atomic_write_bytes(out_file, raw_bytes)
                index_meta: List[str] = []
                if hasattr(col, "index_information"):
                    try:
                        index_meta = sorted(col.index_information().keys())
                    except Exception:
                        index_meta = []
                files_manifest[col_name] = {
                    "filename": out_file.name,
                    "count": len(docs),
                    "sha256": _sha256_bytes(raw_bytes),
                    "indexes": index_meta,
                }

            manifest = {
                "created_at": datetime.now(timezone.utc).isoformat(),
                "format": FORMAT_PLAINTEXT_V1,
                "source_db": getattr(db, "name", None),
                "collections": files_manifest,
            }
            _atomic_write_bytes(
                staging_dir / "manifest.json",
                json.dumps(manifest, indent=2).encode("utf-8"),
            )
        else:
            mode, secret = material
            backup_id = uuid.uuid4().hex
            backup_salt = os.urandom(16)
            kdf_meta: Dict[str, Any] = {"salt_b64": _b64url_encode(backup_salt)}
            if mode == "passphrase":
                kdf_salt = os.urandom(16)
                kdf_meta = {
                    "algorithm": "scrypt",
                    "salt_b64": _b64url_encode(kdf_salt),
                    "n": _SCRYPT_N,
                    "r": _SCRYPT_R,
                    "p": _SCRYPT_P,
                    "hkdf_salt_b64": _b64url_encode(backup_salt),
                }
            else:
                kdf_meta["algorithm"] = "raw_key_32b"

            master_key = _derive_master_key(mode, secret, kdf_meta)
            hmac_key = _hkdf_subkey(master_key, backup_salt, b"sst-backup-v2-manifest-hmac")

            for col_name in target_collections:
                col = db[col_name]
                docs = list(col.find({}))
                plaintext_bytes = json_util.dumps(docs, indent=2).encode("utf-8")
                plaintext_sha = _sha256_bytes(plaintext_bytes)
                nonce = os.urandom(12)
                aad = _collection_aad(
                    backup_id=backup_id,
                    col_name=col_name,
                    count=len(docs),
                    plaintext_sha256=plaintext_sha,
                )
                col_key = _hkdf_subkey(
                    master_key,
                    backup_salt,
                    f"sst-backup-v2-col:{col_name}".encode("utf-8"),
                )
                ciphertext = AESGCM(col_key).encrypt(nonce, plaintext_bytes, aad)
                envelope = _ENC_FILE_MAGIC + nonce + ciphertext
                out_file = staging_dir / f"{col_name}.json.enc"
                _atomic_write_bytes(out_file, envelope)

                index_meta = []
                if hasattr(col, "index_information"):
                    try:
                        index_meta = sorted(col.index_information().keys())
                    except Exception:
                        index_meta = []
                files_manifest[col_name] = {
                    "filename": out_file.name,
                    "count": len(docs),
                    "nonce_b64": _b64url_encode(nonce),
                    "plaintext_sha256": plaintext_sha,
                    "ciphertext_sha256": _sha256_bytes(envelope),
                    "indexes": index_meta,
                }

            manifest_body: Dict[str, Any] = {
                "backup_id": backup_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "format": FORMAT_ENCRYPTED_V2,
                "source_db": getattr(db, "name", None),
                "kdf": kdf_meta,
                "collections": files_manifest,
            }
            manifest_hmac = _compute_manifest_hmac(manifest_body, hmac_key)
            manifest = {**manifest_body, "manifest_hmac": manifest_hmac}
            _atomic_write_bytes(
                staging_dir / "manifest.json",
                json.dumps(manifest, indent=2).encode("utf-8"),
            )

        # Cryptographically verify every exported collection and manifest before publishing.
        _, verified_payloads = _verify_and_load_backup(
            staging_dir,
            encryption_key=encryption_key,
            passphrase=passphrase,
            key_file=key_file,
            allow_unlisted_collections=allow_unlisted,
        )
        del verified_payloads

        # Publish completed backup via a single same-filesystem rename into a non-existent path.
        if target_dir.exists() or target_dir.is_symlink():
            raise FileExistsError(
                f"Refusing to overwrite existing backup destination: {target_dir}. "
                "Published backup directories are immutable; specify a new destination path."
            )
        try:
            os.rename(staging_dir, target_dir)
        except OSError as exc:
            if isinstance(exc, FileExistsError) or exc.errno in (errno.EEXIST, errno.ENOTEMPTY):
                raise FileExistsError(
                    f"Refusing to overwrite existing backup destination: {target_dir}. "
                    "Published backup directories are immutable; specify a new destination path."
                ) from exc
            raise
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    return manifest


def _verify_and_load_backup(
    backup_dir: Path,
    *,
    encryption_key: Optional[str | bytes] = None,
    passphrase: Optional[str] = None,
    key_file: Optional[Path] = None,
    allow_unlisted_collections: bool = False,
) -> Tuple[dict, Dict[str, List[dict]]]:
    """Single-pass integrity verification, decryption (for v2), and BSON payload parsing."""
    manifest_path = backup_dir / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Symlink rejected for manifest.json")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing manifest.json in {backup_dir}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    fmt = manifest.get("format", FORMAT_PLAINTEXT_V1)
    collections = manifest.get("collections")
    if not isinstance(collections, dict) or not collections:
        raise ValueError("Invalid manifest: missing collections map")

    parsed_collections: Dict[str, List[dict]] = {}

    if fmt == FORMAT_PLAINTEXT_V1:
        for col_name, entry in collections.items():
            if not allow_unlisted_collections and col_name not in _ALLOWED_COLLECTIONS:
                raise ValueError(f"Collection not permitted in backup manifest: {col_name}")
            if not isinstance(entry, dict):
                raise ValueError(f"Invalid manifest entry for {col_name}")
            filename = entry.get("filename")
            expected_sha = entry.get("sha256")
            expected_count = entry.get("count")
            if not filename or not expected_sha:
                raise ValueError(f"Invalid manifest entry for {col_name}")
            target = _resolve_contained_backup_file(backup_dir, str(filename))
            raw_bytes = target.read_bytes()
            actual_sha = _sha256_bytes(raw_bytes)
            if actual_sha != expected_sha:
                raise ValueError(
                    f"Checksum mismatch for {col_name}: expected {expected_sha}, got {actual_sha}"
                )
            docs = json_util.loads(raw_bytes.decode("utf-8"))
            if not isinstance(docs, list) or len(docs) != expected_count:
                raise ValueError(f"Document count mismatch for {col_name}")
            parsed_collections[col_name] = docs
        return manifest, parsed_collections

    if fmt != FORMAT_ENCRYPTED_V2:
        raise ValueError(f"Unsupported backup format: {fmt!r}")

    material = _resolve_encryption_material(encryption_key, passphrase, key_file)
    if material is None:
        raise ValueError("Encrypted backup requires an encryption key or passphrase.")
    mode, secret = material
    kdf_meta = manifest.get("kdf")
    if not isinstance(kdf_meta, dict):
        raise ValueError("Invalid encrypted manifest: missing kdf metadata.")

    expected_algo = "scrypt" if mode == "passphrase" else "raw_key_32b"
    if kdf_meta.get("algorithm") != expected_algo:
        raise ValueError(
            f"Backup encryption mode mismatch: manifest uses '{kdf_meta.get('algorithm')}', "
            f"provided '{expected_algo}'."
        )

    backup_id = str(manifest.get("backup_id") or "")
    if not backup_id:
        raise ValueError("Invalid encrypted manifest: missing backup_id.")

    hkdf_salt_b64 = kdf_meta.get("hkdf_salt_b64") or kdf_meta.get("salt_b64")
    if not hkdf_salt_b64:
        raise ValueError("Invalid encrypted manifest: missing salt.")
    backup_salt = _b64url_decode(str(hkdf_salt_b64))
    master_key = _derive_master_key(mode, secret, kdf_meta)
    hmac_key = _hkdf_subkey(master_key, backup_salt, b"sst-backup-v2-manifest-hmac")

    provided_hmac = str(manifest.get("manifest_hmac") or "")
    if not provided_hmac:
        raise ValueError("Invalid encrypted manifest: missing manifest_hmac.")
    manifest_without_hmac = {k: v for k, v in manifest.items() if k != "manifest_hmac"}
    expected_hmac = _compute_manifest_hmac(manifest_without_hmac, hmac_key)
    if not hmac.compare_digest(expected_hmac, provided_hmac):
        raise ValueError("Manifest HMAC verification failed (wrong key or tampered manifest).")

    for col_name, entry in collections.items():
        if not allow_unlisted_collections and col_name not in _ALLOWED_COLLECTIONS:
            raise ValueError(f"Collection not permitted in backup manifest: {col_name}")
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid manifest entry for {col_name}")
        filename = entry.get("filename")
        expected_ct_sha = entry.get("ciphertext_sha256")
        expected_pt_sha = entry.get("plaintext_sha256")
        nonce_b64 = entry.get("nonce_b64")
        expected_count = entry.get("count")
        if not filename or not expected_ct_sha or not expected_pt_sha or not nonce_b64:
            raise ValueError(f"Invalid encrypted manifest entry for {col_name}")

        target = _resolve_contained_backup_file(backup_dir, str(filename))
        raw_envelope = target.read_bytes()
        actual_ct_sha = _sha256_bytes(raw_envelope)
        if actual_ct_sha != expected_ct_sha:
            raise ValueError(
                f"Checksum mismatch for {col_name}: expected {expected_ct_sha}, got {actual_ct_sha}"
            )
        if not raw_envelope.startswith(_ENC_FILE_MAGIC) or len(raw_envelope) < len(_ENC_FILE_MAGIC) + 12 + 16:
            raise ValueError(f"Corrupt encrypted backup envelope for {col_name}")

        file_nonce = raw_envelope[len(_ENC_FILE_MAGIC) : len(_ENC_FILE_MAGIC) + 12]
        manifest_nonce = _b64url_decode(str(nonce_b64))
        if not hmac.compare_digest(file_nonce, manifest_nonce):
            raise ValueError(f"Nonce mismatch for {col_name}")

        ciphertext = raw_envelope[len(_ENC_FILE_MAGIC) + 12 :]
        aad = _collection_aad(
            backup_id=backup_id,
            col_name=col_name,
            count=int(expected_count),
            plaintext_sha256=str(expected_pt_sha),
        )
        col_key = _hkdf_subkey(
            master_key,
            backup_salt,
            f"sst-backup-v2-col:{col_name}".encode("utf-8"),
        )
        try:
            plaintext_bytes = AESGCM(col_key).decrypt(file_nonce, ciphertext, aad)
        except Exception as exc:
            raise ValueError(
                f"AES-GCM decryption/authentication failed for {col_name} (tampered ciphertext or AAD mismatch)."
            ) from exc

        actual_pt_sha = _sha256_bytes(plaintext_bytes)
        if actual_pt_sha != expected_pt_sha:
            raise ValueError(f"Plaintext checksum mismatch for {col_name}")

        docs = json_util.loads(plaintext_bytes.decode("utf-8"))
        if not isinstance(docs, list) or len(docs) != expected_count:
            raise ValueError(f"Document count mismatch for {col_name}")
        parsed_collections[col_name] = docs

    return manifest, parsed_collections


def verify_backup(
    backup_dir: Path,
    *,
    allow_unlisted_collections: bool = False,
    encryption_key: Optional[str | bytes] = None,
    passphrase: Optional[str] = None,
    key_file: Optional[Path] = None,
) -> dict:
    """Verify backup manifest, HMAC/AES-GCM integrity, symlink containment, and counts."""
    manifest, parsed_collections = _verify_and_load_backup(
        backup_dir,
        encryption_key=encryption_key,
        passphrase=passphrase,
        key_file=key_file,
        allow_unlisted_collections=allow_unlisted_collections,
    )
    return {
        "verified": True,
        "format": manifest.get("format", FORMAT_PLAINTEXT_V1),
        "collections": {k: len(v) for k, v in parsed_collections.items()},
    }


def _delete_doc_by_id(col, doc_id: Any) -> None:
    if hasattr(col, "delete_one"):
        col.delete_one({"_id": doc_id})
        return
    surviving = [d for d in col.find({}) if d.get("_id") != doc_id]
    col.delete_many({})
    if surviving:
        col.insert_many(surviving)


def reconcile_restored_database(
    db,
    restored_collections: Optional[Iterable[str]] = None,
) -> dict:
    """
    Reconciles post-restore cross-collection invariants after logical restore:
    1. Clears dangling annotation collection references and syncs `annotation_quotas`.
    2. Recomputes comment `score = len(upvoted_by) - len(downvoted_by)` if drifted.
    3. Removes expired/orphaned `sessions` and `refresh_token_history`.
    """
    restored_set: Optional[Set[str]] = (
        set(restored_collections) if restored_collections is not None else None
    )
    now_utc = datetime.now(timezone.utc)
    now_iso = now_utc.isoformat()

    quotas_reconciled = 0
    orphan_cols_cleared = 0
    comment_scores_reconciled = 0
    orphan_sessions_removed = 0
    orphan_history_removed = 0

    # 1. Annotation collection references & annotation_quotas
    if restored_set is None or (
        restored_set
        & {
            Collections.ANNOTATIONS,
            Collections.ANNOTATION_COLLECTIONS,
            Collections.ANNOTATION_QUOTAS,
        }
    ):
        ann_col = db[Collections.ANNOTATIONS]
        col_col = db[Collections.ANNOTATION_COLLECTIONS]
        quota_col = db[Collections.ANNOTATION_QUOTAS]

        all_cols = list(col_col.find({}))
        valid_col_ids = {str(c.get("_id") or c.get("id")) for c in all_cols if c.get("_id") or c.get("id")}
        has_collections_scope = (restored_set is None) or (Collections.ANNOTATION_COLLECTIONS in restored_set)

        all_anns = list(ann_col.find({}))
        user_ann_counts: Dict[str, int] = {}
        lecture_ann_counts: Dict[Tuple[str, str], int] = {}
        user_col_counts: Dict[str, int] = {}

        for c in all_cols:
            uid = c.get("user_id")
            if uid:
                user_col_counts[str(uid)] = user_col_counts.get(str(uid), 0) + 1

        for ann in all_anns:
            if has_collections_scope and ann.get("collection_id") is not None:
                if str(ann["collection_id"]) not in valid_col_ids:
                    updated_ann = dict(ann)
                    updated_ann["collection_id"] = None
                    if "_id" in updated_ann:
                        ann_col.replace_one({"_id": updated_ann["_id"]}, updated_ann, upsert=True)
                    orphan_cols_cleared += 1
            uid = ann.get("user_id")
            lid = ann.get("lecture_id")
            if uid:
                s_uid = str(uid)
                user_ann_counts[s_uid] = user_ann_counts.get(s_uid, 0) + 1
                if lid:
                    key = (s_uid, str(lid))
                    lecture_ann_counts[key] = lecture_ann_counts.get(key, 0) + 1

        existing_quotas = {str(q["_id"]): q for q in quota_col.find({}) if "_id" in q}
        quota_users = {str(q["user_id"]) for q in existing_quotas.values() if q.get("user_id")}
        quota_lectures = {
            (str(q["user_id"]), str(q["lecture_id"]))
            for q in existing_quotas.values()
            if q.get("kind") == "lecture" and q.get("user_id") and q.get("lecture_id")
        }

        for uid in sorted(set(user_ann_counts) | set(user_col_counts) | quota_users):
            qid = f"user:{uid}"
            exp_ann = user_ann_counts.get(uid, 0)
            exp_col = user_col_counts.get(uid, 0)
            cur = existing_quotas.get(qid)
            if (
                cur is None
                or int(cur.get("annotations_count", -1)) != exp_ann
                or int(cur.get("collections_count", -1)) != exp_col
            ):
                quota_col.replace_one(
                    {"_id": qid},
                    {
                        "_id": qid,
                        "kind": "user",
                        "user_id": uid,
                        "annotations_count": exp_ann,
                        "collections_count": exp_col,
                        "updated_at": now_iso,
                    },
                    upsert=True,
                )
                quotas_reconciled += 1

        for uid, lid in sorted(set(lecture_ann_counts) | quota_lectures):
            qid = f"lec:{uid}:{lid}"
            exp_cnt = lecture_ann_counts.get((uid, lid), 0)
            cur = existing_quotas.get(qid)
            if cur is None or int(cur.get("annotations_count", -1)) != exp_cnt:
                quota_col.replace_one(
                    {"_id": qid},
                    {
                        "_id": qid,
                        "kind": "lecture",
                        "user_id": uid,
                        "lecture_id": lid,
                        "annotations_count": exp_cnt,
                        "updated_at": now_iso,
                    },
                    upsert=True,
                )
                quotas_reconciled += 1

    # 2. Comment score consistency
    if restored_set is None or Collections.COMMENTS in restored_set:
        comments_col = db[Collections.COMMENTS]
        for comment in list(comments_col.find({})):
            expected_score = len(comment.get("upvoted_by") or []) - len(comment.get("downvoted_by") or [])
            if comment.get("score") != expected_score and "_id" in comment:
                updated_c = dict(comment)
                updated_c["score"] = expected_score
                comments_col.replace_one({"_id": updated_c["_id"]}, updated_c, upsert=True)
                comment_scores_reconciled += 1

    # 3. Orphaned/expired sessions & refresh_token_history cleanup
    users_col = db[Collections.USERS]
    sessions_col = db[Collections.SESSIONS]
    history_col = db[Collections.REFRESH_TOKEN_HISTORY]

    all_users = list(users_col.find({}))
    users_authoritative = (restored_set is not None and Collections.USERS in restored_set) or bool(all_users)
    active_user_ids = {
        str(u["_id"])
        for u in all_users
        if "_id" in u and u.get("status", "active") == "active"
    }

    if restored_set is None or Collections.SESSIONS in restored_set:
        for sess in list(sessions_col.find({})):
            exp = _as_utc(sess.get("expires_at"))
            abs_exp = _as_utc(sess.get("absolute_expires_at"))
            is_expired = (exp is not None and exp <= now_utc) or (abs_exp is not None and abs_exp <= now_utc)
            is_orphan = users_authoritative and str(sess.get("user_id") or "") not in active_user_ids
            if (is_expired or is_orphan) and "_id" in sess:
                _delete_doc_by_id(sessions_col, sess["_id"])
                orphan_sessions_removed += 1

    if restored_set is None or Collections.REFRESH_TOKEN_HISTORY in restored_set:
        all_sessions = list(sessions_col.find({}))
        sessions_authoritative = (restored_set is not None and Collections.SESSIONS in restored_set) or bool(all_sessions)
        valid_session_ids = {s["_id"] for s in all_sessions if "_id" in s}

        for hist in list(history_col.find({})):
            exp = _as_utc(hist.get("expires_at"))
            is_expired = exp is not None and exp <= now_utc
            is_user_orphan = users_authoritative and str(hist.get("user_id") or "") not in active_user_ids
            is_sess_orphan = sessions_authoritative and hist.get("session_id") not in valid_session_ids
            if (is_expired or is_user_orphan or is_sess_orphan) and "_id" in hist:
                _delete_doc_by_id(history_col, hist["_id"])
                orphan_history_removed += 1

    return {
        "annotation_quotas_reconciled": quotas_reconciled,
        "orphan_annotation_collections_cleared": orphan_cols_cleared,
        "comment_scores_reconciled": comment_scores_reconciled,
        "orphan_sessions_removed": orphan_sessions_removed,
        "orphan_history_removed": orphan_history_removed,
    }


class _NoopCollection:
    def create_index(self, *args, **kwargs):
        return None

    def drop_index(self, *args, **kwargs):
        return None


class _StagingDbProxy:
    def __init__(self, real_db, staged_names: Dict[str, str]):
        self._real_db = real_db
        self._staged_names = staged_names

    def __getitem__(self, col_name: str):
        if col_name in self._staged_names:
            return self._real_db[self._staged_names[col_name]]
        return _NoopCollection()


def _supports_staged_rename(db) -> bool:
    client = getattr(db, "client", None)
    return bool(
        client is not None
        and hasattr(client, "admin")
        and hasattr(db, "create_collection")
        and hasattr(db, "drop_collection")
    )


def restore_database(
    db,
    backup_dir: Path,
    *,
    drop_existing: bool = True,
    confirm: bool = False,
    expected_db_name: Optional[str] = None,
    allow_non_empty: bool = False,
    ensure_indexes: bool = True,
    allow_unlisted_collections: bool = False,
    encryption_key: Optional[str | bytes] = None,
    passphrase: Optional[str] = None,
    key_file: Optional[Path] = None,
    dry_run: bool = False,
    exclude_sessions: bool = False,
    allow_production: bool = False,
    reconcile: bool = True,
) -> dict:
    """Verify/decrypt backup in a single pass, stage/restore collections, rebuild indexes, and reconcile."""
    if not dry_run and _is_production_runtime() and not allow_production:
        raise ValueError(
            "Restore refused in production environment without allow_production=True / --allow-production."
        )
    if not dry_run and not confirm:
        raise ValueError("Restore refused: pass confirm=True / --confirm to modify target database")

    actual_db_name = getattr(db, "name", None)
    if expected_db_name is not None and actual_db_name != expected_db_name:
        raise ValueError(
            f"Target database mismatch: expected '{expected_db_name}', got '{actual_db_name}'."
        )

    manifest, parsed_collections = _verify_and_load_backup(
        backup_dir,
        encryption_key=encryption_key,
        passphrase=passphrase,
        key_file=key_file,
        allow_unlisted_collections=allow_unlisted_collections,
    )
    if exclude_sessions:
        parsed_collections = {
            k: v for k, v in parsed_collections.items() if k not in _SESSION_COLLECTIONS
        }

    non_empty: List[str] = []
    for col_name in parsed_collections:
        col = db[col_name]
        has_doc = (
            col.find_one({}, {"_id": 1}) is not None
            if hasattr(col, "find_one")
            else any(True for _ in col.find({}))
        )
        if has_doc:
            non_empty.append(col_name)

    if dry_run:
        return {
            "verified": True,
            "dry_run": True,
            "format": manifest.get("format", FORMAT_PLAINTEXT_V1),
            "target_db": actual_db_name,
            "non_empty_collections": non_empty,
            "would_restore": {k: len(v) for k, v in parsed_collections.items()},
        }

    if not allow_non_empty and non_empty:
        raise ValueError(
            "Target database is not empty ("
            + ", ".join(non_empty)
            + "); pass allow_non_empty=True / --allow-non-empty to overwrite or merge."
        )

    restored: Dict[str, int] = {}
    used_staged_atomic = False

    if drop_existing and _supports_staged_rename(db) and actual_db_name:
        run_tag = uuid.uuid4().hex[:8]
        staged_names: Dict[str, str] = {}
        try:
            for col_name, docs in parsed_collections.items():
                stage_name = f"__restore_stage_{run_tag}_{col_name}"
                staged_names[col_name] = stage_name
                if docs:
                    db[stage_name].insert_many(docs)
                else:
                    db.create_collection(stage_name)

            if ensure_indexes:
                ensure_mongo_indexes(_StagingDbProxy(db, staged_names))
        except Exception:
            for stage_name in staged_names.values():
                try:
                    db.drop_collection(stage_name)
                except Exception:
                    pass
            raise

        try:
            for col_name, stage_name in staged_names.items():
                db.client.admin.command(
                    "renameCollection",
                    f"{actual_db_name}.{stage_name}",
                    to=f"{actual_db_name}.{col_name}",
                    dropTarget=True,
                )
                restored[col_name] = len(parsed_collections[col_name])
            used_staged_atomic = True
        except Exception as exc:
            err_msg = str(exc).lower()
            err_code = getattr(exc, "code", None)
            is_rename_unsupported = (
                err_code in (13, 59)
                or (
                    err_code == 8000
                    and any(
                        phrase in err_msg
                        for phrase in (
                            "renamecollection",
                            "not allowed",
                            "not authorized",
                            "unauthorized",
                            "not supported",
                        )
                    )
                )
                or any(
                    phrase in err_msg
                    for phrase in ("not authorized", "command not found", "renamecollection")
                )
            )
            if restored or non_empty or not is_rename_unsupported:
                raise RuntimeError(
                    f"Staged restore failed (refusing unsafe fallback on live data; "
                    f"swapped={list(restored.keys())}): {exc}"
                ) from exc
            used_staged_atomic = False
        finally:
            for stage_name in staged_names.values():
                try:
                    db.drop_collection(stage_name)
                except Exception:
                    pass

    if not used_staged_atomic:
        for col_name, docs in parsed_collections.items():
            col = db[col_name]
            if drop_existing:
                col.delete_many({})
                if docs:
                    col.insert_many(docs)
            else:
                for doc in docs:
                    if isinstance(doc, dict) and "_id" in doc:
                        col.replace_one({"_id": doc["_id"]}, doc, upsert=True)
                    else:
                        col.insert_one(doc)
            restored[col_name] = len(docs)

    indexes_applied = False
    if ensure_indexes:
        ensure_mongo_indexes(db)
        indexes_applied = True

    reconciliation = (
        reconcile_restored_database(db, restored_collections=parsed_collections.keys())
        if reconcile
        else None
    )

    return {
        "verified": True,
        "format": manifest.get("format", FORMAT_PLAINTEXT_V1),
        "target_db": actual_db_name,
        "indexes_applied": indexes_applied,
        "staged_atomic": used_staged_atomic,
        "restored": restored,
        "reconciliation": reconciliation,
    }


def prune_backups(
    backups_root: Path,
    *,
    keep_days: int = 30,
    min_keep: int = 7,
    confirm: bool = False,
    now_utc: Optional[datetime] = None,
    encryption_key: Optional[str | bytes] = None,
    passphrase: Optional[str] = None,
    key_file: Optional[Path] = None,
) -> dict:
    """
    Prunes cryptographically verified backup subdirectories older than `keep_days`,
    while always retaining at least `min_keep` newest verified backups.
    Performs full HMAC/AES-GCM/checksum verification in memory (no temp plaintext files).
    Fails closed without deleting anything if encrypted backups exist and no key is available.
    Corrupt, truncated, tampered, or interrupted directories are skipped and never counted
    toward `min_keep` or deleted.
    """
    from datetime import timedelta

    if keep_days < 1 or min_keep < 1:
        raise ValueError("keep_days and min_keep must both be >= 1.")
    if not backups_root.exists():
        return {"dry_run": not confirm, "found": 0, "kept": [], "pruned": [], "skipped_invalid": []}

    cutoff = (_as_utc(now_utc) or datetime.now(timezone.utc)) - timedelta(days=keep_days)
    candidates: List[Tuple[Path, Path, dict]] = []
    skipped_invalid: List[str] = []
    has_encrypted_candidate = False

    for child in backups_root.iterdir():
        if child.is_symlink() or not child.is_dir() or child.name.startswith("."):
            continue
        manifest_path = child / "manifest.json"
        if manifest_path.is_symlink():
            skipped_invalid.append(child.name)
            continue
        if not manifest_path.is_file():
            has_artifacts = any(
                p.is_file() and (p.name.endswith(".json.enc") or p.name.endswith(".json"))
                for p in child.iterdir()
            )
            if has_artifacts:
                skipped_invalid.append(child.name)
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            skipped_invalid.append(child.name)
            continue
        if not isinstance(manifest, dict):
            skipped_invalid.append(child.name)
            continue
        if manifest.get("format") == FORMAT_ENCRYPTED_V2:
            has_encrypted_candidate = True
        candidates.append((child, manifest_path, manifest))

    if has_encrypted_candidate:
        material = _resolve_encryption_material(encryption_key, passphrase, key_file)
        if material is None:
            raise ValueError(
                "Encryption key or passphrase is required to verify encrypted backups "
                "before pruning; refusing to prune."
            )

    entries: List[Tuple[datetime, Path]] = []
    is_prod = _is_production_runtime()
    for child, manifest_path, manifest in candidates:
        if is_prod and manifest.get("format") != FORMAT_ENCRYPTED_V2:
            skipped_invalid.append(child.name)
            continue
        try:
            verified_manifest, parsed_collections = _verify_and_load_backup(
                child,
                encryption_key=encryption_key,
                passphrase=passphrase,
                key_file=key_file,
            )
            del parsed_collections
        except (ValueError, FileNotFoundError, json.JSONDecodeError, OSError):
            skipped_invalid.append(child.name)
            continue
        created = _as_utc(verified_manifest.get("created_at"))
        if created is None:
            created = datetime.fromtimestamp(manifest_path.stat().st_mtime, tz=timezone.utc)
        entries.append((created, child))

    entries.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    kept: List[str] = []
    pruned: List[str] = []
    for idx, (created, path) in enumerate(entries):
        if idx < min_keep or created >= cutoff:
            kept.append(path.name)
            continue
        pruned.append(path.name)
        if confirm:
            shutil.rmtree(path)

    return {
        "dry_run": not confirm,
        "found": len(entries),
        "kept": kept,
        "pruned": pruned,
        "skipped_invalid": sorted(skipped_invalid),
    }


def upload_backup_to_s3(
    backup_dir: Path,
    *,
    prefix: Optional[str] = None,
    storage=None,
) -> dict:
    """
    Uploads an encrypted Format v2 backup bundle (`manifest.json` + `.json.enc` files)
    to private S3/R2-compatible object storage using `S3CompatibleStorage`.
    Strictly refuses plaintext (`bson_extended_json_v1`) backups.
    """
    manifest_path = backup_dir / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise FileNotFoundError(f"Missing manifest.json in {backup_dir}")
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    if manifest.get("format") != FORMAT_ENCRYPTED_V2:
        raise ValueError("Refusing to upload unencrypted backup: only bson_extended_json_enc_v2 is allowed off-site.")

    if storage is None:
        from urllib.parse import urlparse
        from api.storage.s3 import S3CompatibleStorage

        endpoint = os.getenv("BACKUP_S3_ENDPOINT", "").strip()
        bucket = os.getenv("BACKUP_S3_BUCKET", "").strip()
        access_key = os.getenv("BACKUP_S3_ACCESS_KEY_ID", "").strip()
        secret_key = os.getenv("BACKUP_S3_SECRET_ACCESS_KEY", "").strip()
        region = os.getenv("BACKUP_S3_REGION", "auto").strip() or "auto"
        if not endpoint or not bucket or not access_key or not secret_key:
            raise ValueError(
                "BACKUP_S3_ENDPOINT, BACKUP_S3_BUCKET, BACKUP_S3_ACCESS_KEY_ID, and "
                "BACKUP_S3_SECRET_ACCESS_KEY are required for off-site backup upload."
            )
        parsed_ep = urlparse(endpoint)
        if _is_production_runtime() and (parsed_ep.scheme != "https" or not parsed_ep.hostname):
            raise ValueError("BACKUP_S3_ENDPOINT must be a valid https:// URL in production.")
        storage = S3CompatibleStorage(
            endpoint_url=endpoint,
            bucket=bucket,
            access_key_id=access_key,
            secret_access_key=secret_key,
            region=region,
        )

    backup_id = str(manifest.get("backup_id") or uuid.uuid4().hex)
    created_tag = (
        str(manifest.get("created_at") or datetime.now(timezone.utc).isoformat())
        .replace(":", "-")
        .replace("+", "_")
    )
    env_prefix = os.getenv("BACKUP_S3_PREFIX", "").strip().strip("/")
    base_prefix = env_prefix or "db-backups"
    target_prefix = (prefix or f"{base_prefix}/{created_tag}-{backup_id[:8]}").strip("/")
    uploaded_keys: List[str] = []

    try:
        for col_name, entry in (manifest.get("collections") or {}).items():
            filename = str(entry.get("filename") or "")
            if not filename.endswith(".enc"):
                raise ValueError(f"Refusing to upload non-encrypted collection file for {col_name}: {filename}")
            target = _resolve_contained_backup_file(backup_dir, filename)
            key = f"{target_prefix}/{filename}"
            storage.put_object(key, target.read_bytes(), content_type="application/octet-stream")
            uploaded_keys.append(key)

        manifest_key = f"{target_prefix}/manifest.json"
        storage.put_object(manifest_key, manifest_bytes, content_type="application/json")
        uploaded_keys.append(manifest_key)
    except Exception:
        if hasattr(storage, "delete_object"):
            for uploaded_key in reversed(uploaded_keys):
                try:
                    storage.delete_object(uploaded_key)
                except Exception:
                    pass
        raise
    return {
        "prefix": target_prefix,
        "uploaded_count": len(uploaded_keys),
        "keys": uploaded_keys,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="SST Study Platform Encrypted MongoDB Backup & Restore CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="Export encrypted collections to backup directory")
    p_backup.add_argument("--out", required=True, help="Output directory")
    p_backup.add_argument("--key-file", type=Path, default=None, help="Path to 0o600 32-byte key file")
    p_backup.add_argument(
        "--allow-plaintext",
        action="store_true",
        help="Allow unencrypted Extended JSON backup outside production",
    )
    p_backup.add_argument(
        "--exclude-sessions",
        action="store_true",
        help="Exclude sessions and refresh_token_history collections",
    )
    p_backup.add_argument(
        "--upload-s3",
        action="store_true",
        help="Upload encrypted v2 backup bundle to private BACKUP_S3_* storage after verification",
    )

    p_verify = sub.add_parser("verify", help="Verify backup manifest, encryption, and counts")
    p_verify.add_argument("--dir", required=True, help="Backup directory")
    p_verify.add_argument("--key-file", type=Path, default=None, help="Path to 0o600 32-byte key file")

    p_prune = sub.add_parser("prune", help="Prune old local backup directories while keeping minimum retention")
    p_prune.add_argument("--dir", required=True, help="Parent directory containing timestamped backup dirs")
    p_prune.add_argument("--keep-days", type=int, default=30, help="Delete backups older than N days (default: 30)")
    p_prune.add_argument("--min-keep", type=int, default=7, help="Always retain at least N newest verified backups (default: 7)")
    p_prune.add_argument("--key-file", type=Path, default=None, help="Path to 0o600 32-byte key file for verifying encrypted backups")
    p_prune.add_argument("--confirm", action="store_true", help="Actually delete pruned directories (omit for dry-run)")

    p_restore = sub.add_parser("restore", help="Verify, decrypt, and restore collections")
    p_restore.add_argument("--dir", required=True, help="Backup directory")
    p_restore.add_argument(
        "--target-db",
        required=True,
        help="Expected target MongoDB database name (safety check against accidental writes)",
    )
    p_restore.add_argument("--key-file", type=Path, default=None, help="Path to 0o600 32-byte key file")
    p_restore.add_argument("--confirm", action="store_true", help="Confirm destructive restore")
    p_restore.add_argument("--dry-run", action="store_true", help="Verify and preview restore without DB writes")
    p_restore.add_argument(
        "--allow-non-empty",
        action="store_true",
        help="Allow restoring into a target database that already contains documents",
    )
    p_restore.add_argument(
        "--allow-production",
        action="store_true",
        help="Explicitly allow restore when running in production environment",
    )
    p_restore.add_argument(
        "--exclude-sessions",
        action="store_true",
        help="Skip restoring sessions and refresh_token_history collections",
    )
    p_restore.add_argument("--no-drop", action="store_true", help="Upsert documents instead of dropping first")

    args = parser.parse_args()
    if args.command == "verify":
        result = verify_backup(Path(args.dir), key_file=args.key_file)
        print(json.dumps(result, indent=2))
        return 0

    if args.command == "prune":
        result = prune_backups(
            Path(args.dir),
            keep_days=args.keep_days,
            min_keep=args.min_keep,
            confirm=args.confirm,
            key_file=args.key_file,
        )
        print(json.dumps(result, indent=2))
        return 0

    from api.core.database import get_mongo_db

    db = get_mongo_db()
    if db is None:
        raise RuntimeError("MONGODB_URI is not configured; cannot access MongoDB.")

    if args.command == "backup":
        out_dir = Path(args.out)
        manifest = backup_database(
            db,
            out_dir,
            key_file=args.key_file,
            allow_plaintext=args.allow_plaintext,
            exclude_sessions=args.exclude_sessions,
        )
        upload_summary = None
        if args.upload_s3:
            verify_backup(out_dir, key_file=args.key_file)
            upload_summary = upload_backup_to_s3(out_dir)
        output_payload: Dict[str, Any] = {
            "status": "ok",
            "format": manifest["format"],
            "collections": manifest["collections"],
        }
        if upload_summary is not None:
            output_payload["upload"] = upload_summary
        print(json.dumps(output_payload, indent=2))
        return 0

    if args.command == "restore":
        result = restore_database(
            db,
            Path(args.dir),
            drop_existing=not args.no_drop,
            confirm=args.confirm,
            expected_db_name=args.target_db,
            allow_non_empty=args.allow_non_empty,
            ensure_indexes=True,
            key_file=args.key_file,
            dry_run=args.dry_run,
            exclude_sessions=args.exclude_sessions,
            allow_production=args.allow_production,
        )
        print(json.dumps(result, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
