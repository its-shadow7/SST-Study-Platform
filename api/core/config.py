import base64
import importlib.util
import os
from typing import List, Literal, Optional
from urllib.parse import urlparse
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Load .env file from project root when not already present in environment
load_dotenv()


def _env_bool(key: str, default: bool = False) -> bool:
    raw = os.getenv(key)
    if raw is None:
        return default
    return raw.strip().lower() in ("true", "1", "yes")


def _env_opt_bool(key: str) -> Optional[bool]:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return None
    val = raw.strip().lower()
    if val in ("true", "1", "yes"):
        return True
    if val in ("false", "0", "no"):
        return False
    raise ValueError(f"Invalid boolean value for {key}: expected true/false/1/0/yes/no.")


def _env_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _env_str(key: str, default: str = "") -> str:
    raw = os.getenv(key)
    return raw.strip() if raw is not None else default


def _env_nonempty_str(key: str, default: str) -> str:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return default
    return raw.strip()


def _env_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None or not raw.strip():
        return default
    return float(raw.strip())


class Settings(BaseModel):
    """Pydantic-validated runtime settings for SST Study Platform."""

    # Environment
    ENVIRONMENT: str = Field(default="development")

    # Google OAuth & Domain
    GOOGLE_CLIENT_ID: str = Field(default="")
    GOOGLE_ALLOWED_HD: str = Field(default="sst.scaler.com")
    ALLOW_DEV_MOCK_LOGIN: bool = Field(default=False)
    SPECIAL_EMAILS: str = Field(default="")

    # Curriculum Rules
    TOTAL_TERMS: int = Field(default=16, ge=1, le=32)
    TERMS_PER_YEAR: int = Field(default=4, ge=1, le=12)
    ACADEMIC_START_MONTH: int = Field(default=7, ge=1, le=12)

    # JWT Asymmetric Keys (RS256)
    JWT_PRIVATE_KEY_B64: str = Field(default="")
    JWT_PUBLIC_KEY_B64: str = Field(default="")
    JWT_ISSUER: str = Field(default="sst-study-platform")
    JWT_AUDIENCE: str = Field(default="sst-students")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, ge=1)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, ge=1)
    REFRESH_ROTATION_GRACE_SECONDS: int = Field(default=10, ge=0, le=60)
    ABSOLUTE_SESSION_EXPIRE_DAYS: int = Field(default=30, ge=1, le=365)

    # Database
    MONGODB_URI: str = Field(default="")
    MONGODB_DB_NAME: str = Field(default="sst_study")

    # Upstash Redis
    UPSTASH_REDIS_REST_URL: str = Field(default="")
    UPSTASH_REDIS_REST_TOKEN: str = Field(default="")

    # OpenAI Moderation
    OPENAI_API_KEY: str = Field(default="")
    OPENAI_MODERATION_ENABLED: Optional[bool] = Field(default=None)
    MODERATION_UNAVAILABLE_POLICY: Literal["quarantine", "allow_heuristics_only"] = Field(
        default="quarantine"
    )

    # Rate Limiting Thresholds
    RATE_LIMIT_NONCE_MAX: int = Field(default=60, ge=1)
    RATE_LIMIT_NONCE_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_LOGIN_MAX: int = Field(default=15, ge=1)
    RATE_LIMIT_LOGIN_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_REFRESH_MAX: int = Field(default=30, ge=1)
    RATE_LIMIT_REFRESH_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_COMMENT_MAX: int = Field(default=10, ge=1)
    RATE_LIMIT_COMMENT_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_COMMENT_VOTE_MAX: int = Field(default=60, ge=1)
    RATE_LIMIT_COMMENT_VOTE_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_COMMENT_REPORT_MAX: int = Field(default=10, ge=1)
    RATE_LIMIT_COMMENT_REPORT_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_QUIZ_SAVE_MAX: int = Field(default=60, ge=1)
    RATE_LIMIT_QUIZ_SAVE_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_QUIZ_RESET_MAX: int = Field(default=15, ge=1)
    RATE_LIMIT_QUIZ_RESET_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_PROFILE_UPDATE_MAX: int = Field(default=15, ge=1)
    RATE_LIMIT_PROFILE_UPDATE_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_ANNOTATION_WRITE_MAX: int = Field(default=60, ge=1)
    RATE_LIMIT_ANNOTATION_WRITE_WINDOW: int = Field(default=60, ge=1)
    RATE_LIMIT_COLLECTION_WRITE_MAX: int = Field(default=20, ge=1)
    RATE_LIMIT_COLLECTION_WRITE_WINDOW: int = Field(default=60, ge=1)

    # Personal Annotation Quotas
    MAX_ANNOTATIONS_PER_USER: int = Field(default=5000, ge=1)
    MAX_ANNOTATIONS_PER_LECTURE: int = Field(default=500, ge=1)
    MAX_ANNOTATION_COLLECTIONS_PER_USER: int = Field(default=50, ge=1)

    # Auto-quarantine thresholds
    AUTO_QUARANTINE_REPORT_THRESHOLD: int = Field(default=5, ge=1)
    AUTO_QUARANTINE_WINDOW_HOURS: int = Field(default=2, ge=1)

    # Origin & Cookies
    APP_ORIGIN: str = Field(default="http://localhost:5173")
    COOKIE_SECURE: bool = Field(default=False)
    COOKIE_SAMESITE: str = Field(default="strict")

    # Observability / Server-Timing Exposure
    ENABLE_SERVER_TIMING: Optional[bool] = Field(default=None)
    SERVER_TIMING_DEBUG_TOKEN: str = Field(default="")
    SMOKE_CLIENT_SECRET: str = Field(default="")
    SENTRY_DSN: str = Field(default="")
    SENTRY_TRACES_SAMPLE_RATE: float = Field(default=0.0, ge=0.0, le=1.0)

    # HTML Lecture Storage & Protected Content Delivery
    LECTURE_STORAGE_BACKEND: Literal["local", "s3", "worker_assets"] = Field(default="local")
    LECTURE_STORAGE_LOCAL_DIR: str = Field(default=".local_storage/lectures")
    LECTURE_WORKER_ASSETS_DIR: str = Field(default="infra/cloudflare-worker/public")
    LECTURE_S3_ENDPOINT: str = Field(default="")
    LECTURE_S3_BUCKET: str = Field(default="")
    LECTURE_S3_ACCESS_KEY_ID: str = Field(default="")
    LECTURE_S3_SECRET_ACCESS_KEY: str = Field(default="")
    LECTURE_S3_REGION: str = Field(default="auto")
    CONTENT_ORIGIN: str = Field(default="http://127.0.0.1:8001")
    CONTENT_CAPABILITY_SECRET: str = Field(default="")
    CONTENT_CAPABILITY_TTL_SECONDS: int = Field(default=900, ge=30)

    @property
    def max_academic_years(self) -> int:
        return max(1, self.TOTAL_TERMS // self.TERMS_PER_YEAR)

    def get_private_key_pem(self) -> Optional[bytes]:
        if not self.JWT_PRIVATE_KEY_B64:
            return None
        return base64.b64decode(self.JWT_PRIVATE_KEY_B64)

    def get_public_key_pem(self) -> Optional[bytes]:
        if not self.JWT_PUBLIC_KEY_B64:
            return None
        return base64.b64decode(self.JWT_PUBLIC_KEY_B64)

    @property
    def is_production(self) -> bool:
        return (
            self.ENVIRONMENT.lower() == "production"
            or os.getenv("VERCEL_ENV", "").lower() == "production"
        )

    @property
    def is_deployed(self) -> bool:
        return (
            self.is_production
            or bool(os.getenv("VERCEL"))
            or self.ENVIRONMENT.lower() in ("staging", "preview")
        )

    @staticmethod
    def _validate_https_origin(raw_url: str, label: str):
        """Validates a strict https:// origin URL (no path/query/fragment/credentials/localhost)."""
        val = (raw_url or "").strip()
        if not val:
            return None, f"{label} (must be a non-localhost https:// origin in production)"
        try:
            parsed = urlparse(val)
            port = parsed.port
        except ValueError:
            return None, f"{label} (invalid URL or port)"
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme != "https"
            or not host
            or host in ("localhost", "127.0.0.1", "0.0.0.0", "::1")
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or parsed.params
            or parsed.query
            or parsed.fragment
        ):
            return None, f"{label} (must be a non-localhost https:// origin without path/query/credentials)"
        norm_port = 443 if port is None else port
        return (parsed.scheme.lower(), host, norm_port), None

    def _validate_rsa_keypair(self) -> Optional[str]:
        """Verifies base64-encoded PEM strings parse as a matching RSA private/public keypair."""
        try:
            priv_pem = base64.b64decode(self.JWT_PRIVATE_KEY_B64.strip(), validate=True)
            pub_pem = base64.b64decode(self.JWT_PUBLIC_KEY_B64.strip(), validate=True)
        except Exception:
            return "invalid base64 encoding"

        try:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey

            priv_key = serialization.load_pem_private_key(priv_pem, password=None)
            pub_key = serialization.load_pem_public_key(pub_pem)
            if not isinstance(priv_key, RSAPrivateKey) or not isinstance(pub_key, RSAPublicKey):
                return "keys must be RSA"
            if priv_key.key_size < 2048:
                return "RSA key size must be at least 2048 bits"
            if priv_key.public_key().public_numbers() != pub_key.public_numbers():
                return "private/public keys do not match"
        except Exception:
            return "invalid PEM keypair"
        return None

    def validate_production_invariants(self) -> List[str]:
        """Returns list of missing or unsafe settings when running in production."""
        if not self.is_production:
            return []
        missing = []
        if not self.JWT_PRIVATE_KEY_B64.strip() or not self.JWT_PUBLIC_KEY_B64.strip():
            missing.append("JWT_PRIVATE_KEY_B64/JWT_PUBLIC_KEY_B64")
        else:
            key_err = self._validate_rsa_keypair()
            if key_err:
                missing.append(f"JWT_PRIVATE_KEY_B64/JWT_PUBLIC_KEY_B64 ({key_err})")
        if not self.MONGODB_URI.strip():
            missing.append("MONGODB_URI")
        if not self.UPSTASH_REDIS_REST_URL.strip() or not self.UPSTASH_REDIS_REST_TOKEN.strip():
            missing.append("UPSTASH_REDIS_REST_URL/UPSTASH_REDIS_REST_TOKEN")
        else:
            try:
                parsed_redis = urlparse(self.UPSTASH_REDIS_REST_URL.strip())
                _ = parsed_redis.port
                if parsed_redis.scheme != "https" or not parsed_redis.hostname:
                    missing.append("UPSTASH_REDIS_REST_URL (must be a valid https:// URL in production)")
            except ValueError:
                missing.append("UPSTASH_REDIS_REST_URL (invalid URL or port)")
        if not self.GOOGLE_CLIENT_ID.strip():
            missing.append("GOOGLE_CLIENT_ID")
        if not self.COOKIE_SECURE:
            missing.append("COOKIE_SECURE (must be true in production)")
        if self.ALLOW_DEV_MOCK_LOGIN:
            missing.append("ALLOW_DEV_MOCK_LOGIN (must be false in production)")

        app_key, app_err = self._validate_https_origin(self.APP_ORIGIN, "APP_ORIGIN")
        if app_err:
            missing.append(app_err)

        if self.LECTURE_STORAGE_BACKEND == "local":
            missing.append("LECTURE_STORAGE_BACKEND (must be 'worker_assets' or 's3' in production)")
        elif self.LECTURE_STORAGE_BACKEND == "s3":
            if (
                not self.LECTURE_S3_ENDPOINT.strip()
                or not self.LECTURE_S3_BUCKET.strip()
                or not self.LECTURE_S3_ACCESS_KEY_ID.strip()
                or not self.LECTURE_S3_SECRET_ACCESS_KEY.strip()
            ):
                missing.append("LECTURE_S3_* (required only when LECTURE_STORAGE_BACKEND=s3)")
            else:
                try:
                    parsed_s3 = urlparse(self.LECTURE_S3_ENDPOINT.strip())
                    _ = parsed_s3.port
                    if parsed_s3.scheme != "https" or not parsed_s3.hostname:
                        missing.append("LECTURE_S3_ENDPOINT (must be a valid https:// URL in production)")
                except ValueError:
                    missing.append("LECTURE_S3_ENDPOINT (invalid URL or port)")

        if self.OPENAI_MODERATION_ENABLED is True and not self.OPENAI_API_KEY.strip():
            missing.append("OPENAI_API_KEY (required when OPENAI_MODERATION_ENABLED=true)")

        if self.SMOKE_CLIENT_SECRET.strip() and len(self.SMOKE_CLIENT_SECRET.strip()) < 32:
            missing.append("SMOKE_CLIENT_SECRET (min 32 chars when set)")

        if self.SERVER_TIMING_DEBUG_TOKEN.strip() and len(self.SERVER_TIMING_DEBUG_TOKEN.strip()) < 24:
            missing.append("SERVER_TIMING_DEBUG_TOKEN (min 24 chars when set)")

        if self.SENTRY_DSN.strip():
            try:
                parsed_sentry = urlparse(self.SENTRY_DSN.strip())
                _ = parsed_sentry.port
                if parsed_sentry.scheme != "https" or not parsed_sentry.hostname:
                    missing.append("SENTRY_DSN (must be a valid https:// DSN in production)")
            except ValueError:
                missing.append("SENTRY_DSN (invalid URL or port)")
            if importlib.util.find_spec("sentry_sdk") is None:
                missing.append(
                    "SENTRY_DSN (sentry-sdk is not installed in api/requirements.txt; "
                    "add pinned sentry-sdk[fastapi] or unset SENTRY_DSN)"
                )

        if len((self.CONTENT_CAPABILITY_SECRET or "").strip()) < 32:
            missing.append("CONTENT_CAPABILITY_SECRET (min 32 chars)")

        c_key, c_err = self._validate_https_origin(self.CONTENT_ORIGIN, "CONTENT_ORIGIN")
        if c_err:
            missing.append("CONTENT_ORIGIN (must be a separate non-localhost https:// origin from APP_ORIGIN)")
        elif app_key is not None and c_key == app_key:
            missing.append("CONTENT_ORIGIN (must be a separate non-localhost https:// origin from APP_ORIGIN)")
        return missing

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            ENVIRONMENT=_env_nonempty_str(
                "ENVIRONMENT", _env_nonempty_str("VERCEL_ENV", "development")
            ).lower(),
            GOOGLE_CLIENT_ID=_env_str("GOOGLE_CLIENT_ID", ""),
            GOOGLE_ALLOWED_HD=_env_nonempty_str("GOOGLE_ALLOWED_HD", "sst.scaler.com"),
            ALLOW_DEV_MOCK_LOGIN=_env_bool("ALLOW_DEV_MOCK_LOGIN", False),
            SPECIAL_EMAILS=_env_str("SPECIAL_EMAILS", ""),
            TOTAL_TERMS=_env_int("CURRICULUM_TOTAL_TERMS", 16),
            TERMS_PER_YEAR=_env_int("CURRICULUM_TERMS_PER_YEAR", 4),
            ACADEMIC_START_MONTH=_env_int("CURRICULUM_START_MONTH", 7),
            JWT_PRIVATE_KEY_B64=_env_str("JWT_PRIVATE_KEY_B64", ""),
            JWT_PUBLIC_KEY_B64=_env_str("JWT_PUBLIC_KEY_B64", ""),
            JWT_ISSUER=_env_nonempty_str("JWT_ISSUER", "sst-study-platform"),
            JWT_AUDIENCE=_env_nonempty_str("JWT_AUDIENCE", "sst-students"),
            ACCESS_TOKEN_EXPIRE_MINUTES=_env_int("ACCESS_TOKEN_EXPIRE_MINUTES", 15),
            REFRESH_TOKEN_EXPIRE_DAYS=_env_int("REFRESH_TOKEN_EXPIRE_DAYS", 7),
            REFRESH_ROTATION_GRACE_SECONDS=_env_int("REFRESH_ROTATION_GRACE_SECONDS", 10),
            ABSOLUTE_SESSION_EXPIRE_DAYS=_env_int("ABSOLUTE_SESSION_EXPIRE_DAYS", 30),
            MONGODB_URI=_env_str("MONGODB_URI", ""),
            MONGODB_DB_NAME=_env_nonempty_str("MONGODB_DB_NAME", "sst_study"),
            SMOKE_CLIENT_SECRET=_env_str("SMOKE_CLIENT_SECRET", ""),
            SENTRY_DSN=_env_str("SENTRY_DSN", ""),
            SENTRY_TRACES_SAMPLE_RATE=_env_float("SENTRY_TRACES_SAMPLE_RATE", 0.0),
            UPSTASH_REDIS_REST_URL=_env_str("UPSTASH_REDIS_REST_URL", ""),
            UPSTASH_REDIS_REST_TOKEN=_env_str("UPSTASH_REDIS_REST_TOKEN", ""),
            OPENAI_API_KEY=_env_str("OPENAI_API_KEY", ""),
            OPENAI_MODERATION_ENABLED=_env_opt_bool("OPENAI_MODERATION_ENABLED"),
            MODERATION_UNAVAILABLE_POLICY=_env_nonempty_str("MODERATION_UNAVAILABLE_POLICY", "quarantine"),  # type: ignore[arg-type]
            RATE_LIMIT_NONCE_MAX=_env_int("RATE_LIMIT_NONCE_MAX", 60),
            RATE_LIMIT_NONCE_WINDOW=_env_int("RATE_LIMIT_NONCE_WINDOW", 60),
            RATE_LIMIT_LOGIN_MAX=_env_int("RATE_LIMIT_LOGIN_MAX", 15),
            RATE_LIMIT_LOGIN_WINDOW=_env_int("RATE_LIMIT_LOGIN_WINDOW", 60),
            RATE_LIMIT_REFRESH_MAX=_env_int("RATE_LIMIT_REFRESH_MAX", 30),
            RATE_LIMIT_REFRESH_WINDOW=_env_int("RATE_LIMIT_REFRESH_WINDOW", 60),
            RATE_LIMIT_COMMENT_MAX=_env_int("RATE_LIMIT_COMMENT_MAX", 10),
            RATE_LIMIT_COMMENT_WINDOW=_env_int("RATE_LIMIT_COMMENT_WINDOW", 60),
            RATE_LIMIT_COMMENT_VOTE_MAX=_env_int("RATE_LIMIT_COMMENT_VOTE_MAX", 60),
            RATE_LIMIT_COMMENT_VOTE_WINDOW=_env_int("RATE_LIMIT_COMMENT_VOTE_WINDOW", 60),
            RATE_LIMIT_COMMENT_REPORT_MAX=_env_int("RATE_LIMIT_COMMENT_REPORT_MAX", 10),
            RATE_LIMIT_COMMENT_REPORT_WINDOW=_env_int("RATE_LIMIT_COMMENT_REPORT_WINDOW", 60),
            RATE_LIMIT_QUIZ_SAVE_MAX=_env_int("RATE_LIMIT_QUIZ_SAVE_MAX", 60),
            RATE_LIMIT_QUIZ_SAVE_WINDOW=_env_int("RATE_LIMIT_QUIZ_SAVE_WINDOW", 60),
            RATE_LIMIT_QUIZ_RESET_MAX=_env_int("RATE_LIMIT_QUIZ_RESET_MAX", 15),
            RATE_LIMIT_QUIZ_RESET_WINDOW=_env_int("RATE_LIMIT_QUIZ_RESET_WINDOW", 60),
            RATE_LIMIT_PROFILE_UPDATE_MAX=_env_int("RATE_LIMIT_PROFILE_UPDATE_MAX", 15),
            RATE_LIMIT_PROFILE_UPDATE_WINDOW=_env_int("RATE_LIMIT_PROFILE_UPDATE_WINDOW", 60),
            RATE_LIMIT_ANNOTATION_WRITE_MAX=_env_int("RATE_LIMIT_ANNOTATION_WRITE_MAX", 60),
            RATE_LIMIT_ANNOTATION_WRITE_WINDOW=_env_int("RATE_LIMIT_ANNOTATION_WRITE_WINDOW", 60),
            RATE_LIMIT_COLLECTION_WRITE_MAX=_env_int("RATE_LIMIT_COLLECTION_WRITE_MAX", 20),
            RATE_LIMIT_COLLECTION_WRITE_WINDOW=_env_int("RATE_LIMIT_COLLECTION_WRITE_WINDOW", 60),
            MAX_ANNOTATIONS_PER_USER=_env_int("MAX_ANNOTATIONS_PER_USER", 5000),
            MAX_ANNOTATIONS_PER_LECTURE=_env_int("MAX_ANNOTATIONS_PER_LECTURE", 500),
            MAX_ANNOTATION_COLLECTIONS_PER_USER=_env_int("MAX_ANNOTATION_COLLECTIONS_PER_USER", 50),
            AUTO_QUARANTINE_REPORT_THRESHOLD=_env_int("AUTO_QUARANTINE_REPORT_THRESHOLD", 5),
            AUTO_QUARANTINE_WINDOW_HOURS=_env_int("AUTO_QUARANTINE_WINDOW_HOURS", 2),
            APP_ORIGIN=_env_nonempty_str("APP_ORIGIN", "http://localhost:5173"),
            COOKIE_SECURE=_env_bool("COOKIE_SECURE", False),
            COOKIE_SAMESITE="strict",
            ENABLE_SERVER_TIMING=_env_opt_bool("ENABLE_SERVER_TIMING"),
            SERVER_TIMING_DEBUG_TOKEN=_env_str("SERVER_TIMING_DEBUG_TOKEN", ""),
            LECTURE_STORAGE_BACKEND=_env_nonempty_str("LECTURE_STORAGE_BACKEND", "local"),  # type: ignore[arg-type]
            LECTURE_STORAGE_LOCAL_DIR=_env_nonempty_str("LECTURE_STORAGE_LOCAL_DIR", ".local_storage/lectures"),
            LECTURE_WORKER_ASSETS_DIR=_env_nonempty_str("LECTURE_WORKER_ASSETS_DIR", "infra/cloudflare-worker/public"),
            LECTURE_S3_ENDPOINT=_env_str("LECTURE_S3_ENDPOINT", ""),
            LECTURE_S3_BUCKET=_env_str("LECTURE_S3_BUCKET", ""),
            LECTURE_S3_ACCESS_KEY_ID=_env_str("LECTURE_S3_ACCESS_KEY_ID", ""),
            LECTURE_S3_SECRET_ACCESS_KEY=_env_str("LECTURE_S3_SECRET_ACCESS_KEY", ""),
            LECTURE_S3_REGION=_env_nonempty_str("LECTURE_S3_REGION", "auto"),
            CONTENT_ORIGIN=_env_nonempty_str("CONTENT_ORIGIN", "http://127.0.0.1:8001"),
            CONTENT_CAPABILITY_SECRET=_env_str("CONTENT_CAPABILITY_SECRET", ""),
            CONTENT_CAPABILITY_TTL_SECONDS=_env_int("CONTENT_CAPABILITY_TTL_SECONDS", 900),
        )


settings = Settings.from_env()


def get_settings() -> Settings:
    return settings
