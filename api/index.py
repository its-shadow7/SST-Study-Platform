import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders

from api.core.collections import Collections
from api.core.config import settings
from api.core.logging_config import configure_logging, redact_sensitive_text
from api.core.moderation_providers import close_moderation_clients
from api.core.security import is_dev_mock_login_allowed
from api.core.upstash import close_upstash_clients
from api.core.database import (
    close_mongo_client,
    ensure_in_memory_seeded,
    ensure_mongo_indexes,
    get_mongo_db,
    in_memory_store,
    seed_initial_notes,
    verify_mongo_connection,
)
from api.core.dependencies import (
    get_current_student,
    get_user_max_allowed_term,
    require_note_access,
    shutdown_db_read_executor,
)
from api.core.timing import (
    reset_request_timer,
    should_expose_server_timing,
    start_request_timer,
)
from api.core.upstash import is_upstash_configured, post_upstash_command_async
from api.repositories import RepositoryBundle, get_repositories
from api.schemas.note import StudentNoteResponse
from api.routes import (
    auth_router,
    notes_router,
    comments_router,
    quizzes_router,
    moderation_router,
    notifications_router,
    content_delivery_router,
    annotations_router,
)

configure_logging(json_logs=settings.is_production, level=logging.INFO)
logger = logging.getLogger("api.main")


def _scrub_sentry_value(val):
    if isinstance(val, str):
        return redact_sensitive_text(val)
    if isinstance(val, dict):
        sensitive_keys = {
            "authorization",
            "proxy-authorization",
            "cookie",
            "set-cookie",
            "x-csrf-token",
            "x-smoke-secret",
            "x-debug-timing",
            "x-api-key",
            "x-amz-security-token",
            "access_token",
            "refresh_token",
            "csrf_token",
            "id_token",
            "password",
            "secret",
            "token",
        }
        return {
            k: ("[REDACTED]" if str(k).lower() in sensitive_keys else _scrub_sentry_value(v))
            for k, v in val.items()
        }
    if isinstance(val, list):
        return [_scrub_sentry_value(item) for item in val]
    return val


def _scrub_sentry_event(event, _hint):
    if not isinstance(event, dict):
        return event
    event.pop("user", None)
    request_data = event.get("request")
    if isinstance(request_data, dict):
        request_data.pop("cookies", None)
        headers = request_data.get("headers")
        if isinstance(headers, dict):
            for key in list(headers.keys()):
                if key.lower() in {
                    "authorization",
                    "proxy-authorization",
                    "cookie",
                    "set-cookie",
                    "x-csrf-token",
                    "x-smoke-secret",
                    "x-debug-timing",
                    "x-api-key",
                    "x-amz-security-token",
                }:
                    headers[key] = "[REDACTED]"
                elif isinstance(headers[key], str):
                    headers[key] = redact_sensitive_text(headers[key])
        for req_field in ("url", "query_string", "data"):
            if req_field in request_data:
                request_data[req_field] = _scrub_sentry_value(request_data[req_field])

    for top_field in ("message", "logentry", "breadcrumbs", "exception"):
        if top_field in event:
            event[top_field] = _scrub_sentry_value(event[top_field])
    return event


if settings.SENTRY_DSN:
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=settings.SENTRY_DSN,
            environment=settings.ENVIRONMENT,
            traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
            send_default_pii=False,
            before_send=_scrub_sentry_event,
        )
    except ImportError:
        logger.error(
            "SENTRY_DSN is set but sentry-sdk is not installed in api/requirements.txt; "
            "Sentry error tracking is disabled."
        )


def _init_dev_startup(db) -> None:
    """Initializes local/dev database indexes and fixture catalogue inside worker threadpool."""
    if db is not None:
        ensure_mongo_indexes(db)
        seed_initial_notes(db)
    else:
        ensure_in_memory_seeded()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan context manager:
    - Validates production configuration invariants (fail-closed).
    - Verifies MongoDB connection in production without running runtime DDL or fixture seeding
      (run `python scripts/seed_db.py` / `npm run bootstrap` during deployment instead).
    - In local development, initializes indexes/fixtures cleanly for convenience.
    """
    missing = settings.validate_production_invariants()
    if missing:
        msg = f"Invalid or incomplete production configuration: {', '.join(missing)}"
        logger.critical(msg)
        raise RuntimeError(msg)

    if settings.is_production:
        try:
            await run_in_threadpool(verify_mongo_connection)
        except Exception as exc:
            msg = f"Production startup aborted: MongoDB connectivity ping failed ({exc})."
            logger.critical(msg)
            raise RuntimeError(msg) from exc
        logger.info(
            "Production startup ready: MongoDB ping verified; skipping runtime index DDL and fixture seeding "
            "(handled explicitly via scripts/seed_db.py)."
        )
    else:
        db = await run_in_threadpool(get_mongo_db)
        try:
            await run_in_threadpool(_init_dev_startup, db)
            logger.info("Development startup initialization completed.")
        except Exception as exc:
            logger.warning("Development startup initialization encountered a warning: %s", exc)
    try:
        yield
    finally:
        for cleanup_name, cleanup_fn in (
            ("moderation HTTP client", close_moderation_clients),
            ("Upstash HTTP clients", close_upstash_clients),
        ):
            try:
                await cleanup_fn()
            except Exception as exc:
                logger.warning("Cleanup error closing %s: %s", cleanup_name, exc)
        try:
            await run_in_threadpool(close_mongo_client)
        except Exception as exc:
            logger.warning("Cleanup error closing MongoDB client: %s", exc)
        try:
            await run_in_threadpool(shutdown_db_read_executor)
        except Exception as exc:
            logger.warning("Cleanup error shutting down DB read executor: %s", exc)


app = FastAPI(
    title="SST Study Platform API",
    version="1.1",
    docs_url=None if settings.is_deployed else "/api/docs",
    openapi_url=None if settings.is_deployed else "/api/openapi.json",
    lifespan=lifespan,
)

_DEV_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
)


def get_cors_allowed_origins(cfg=None) -> list[str]:
    """
    Resolves CORS allowed origins dynamically from runtime settings.
    - Deployed (production/staging/Vercel): allows strictly the configured APP_ORIGIN (never localhost or '*').
    - Local development: allows APP_ORIGIN plus local development origins.
    """
    active = cfg or settings
    origins: list[str] = []
    app_origin = (getattr(active, "APP_ORIGIN", "") or "").strip().rstrip("/")
    if app_origin and app_origin != "*":
        origins.append(app_origin)
    if not (getattr(active, "is_deployed", False) or getattr(active, "is_production", False)):
        for dev_origin in _DEV_CORS_ORIGINS:
            if dev_origin not in origins:
                origins.append(dev_origin)
    return origins


class EnvironmentAwareCORSMiddleware(CORSMiddleware):
    """Evaluates CORS origin policy dynamically against current production/dev settings."""

    def is_allowed_origin(self, origin: str) -> bool:
        clean = (origin or "").strip().rstrip("/")
        if not clean or clean == "*":
            return False
        return clean in get_cors_allowed_origins()


# --- Request-ID & Structured Access Logging Middleware ---
_SAFE_REQ_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _get_or_create_request_id(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    if existing:
        return existing
    incoming = (request.headers.get("x-request-id") or "").strip()
    req_id = incoming if _SAFE_REQ_ID_RE.match(incoming) else str(uuid.uuid4())
    request.state.request_id = req_id
    return req_id


_MAX_API_BODY_BYTES = 2 * 1024 * 1024  # 2 MiB


def _apply_security_headers(response) -> None:
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if settings.is_production:
        headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )


def _body_too_large_response(req_id: str) -> JSONResponse:
    resp = JSONResponse(
        status_code=413,
        content={
            "error": "PAYLOAD_TOO_LARGE",
            "message": "Request body exceeds maximum allowed size (2 MiB).",
            "request_id": req_id,
        },
    )
    resp.headers["X-Request-ID"] = req_id
    _apply_security_headers(resp)
    return resp


def _bad_content_length_response(req_id: str) -> JSONResponse:
    resp = JSONResponse(
        status_code=400,
        content={
            "error": "BAD_REQUEST",
            "message": "Invalid or conflicting Content-Length header.",
            "request_id": req_id,
        },
    )
    resp.headers["X-Request-ID"] = req_id
    _apply_security_headers(resp)
    return resp


class ApiBodyLimitMiddleware:
    """ASGI middleware enforcing a streaming 2 MiB cap on /api/* write bodies."""

    def __init__(self, app, max_bytes: int = _MAX_API_BODY_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        method = (scope.get("method") or "").upper()
        path = scope.get("path") or ""
        if method not in ("POST", "PUT", "PATCH", "DELETE") or not path.startswith("/api/"):
            await self.app(scope, receive, send)
            return

        raw_headers = scope.get("headers") or []
        req_headers = {k.lower(): v for k, v in raw_headers}
        existing_req_id = (scope.get("state") or {}).get("request_id")
        if existing_req_id:
            req_id = str(existing_req_id)
        else:
            req_id_raw = (req_headers.get(b"x-request-id") or b"").decode("latin-1").strip()
            req_id = req_id_raw if _SAFE_REQ_ID_RE.match(req_id_raw) else str(uuid.uuid4())
            scope.setdefault("state", {})["request_id"] = req_id

        cl_values = [
            v.decode("latin-1").strip()
            for k, v in raw_headers
            if k.lower() == b"content-length"
        ]
        if cl_values:
            parsed_cls: list[int] = []
            for raw_val in cl_values:
                if not raw_val or not raw_val.isascii() or not raw_val.isdigit():
                    await _bad_content_length_response(req_id)(scope, receive, send)
                    return
                parsed_cls.append(int(raw_val))
            if len(set(parsed_cls)) > 1:
                await _bad_content_length_response(req_id)(scope, receive, send)
                return
            if parsed_cls[0] > self.max_bytes:
                await _body_too_large_response(req_id)(scope, receive, send)
                return

        chunks: list[bytes] = []
        total_bytes = 0
        more_body = True
        while more_body:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            if msg_type != "http.request":
                break
            chunk = message.get("body", b"")
            total_bytes += len(chunk)
            if total_bytes > self.max_bytes:
                await _body_too_large_response(req_id)(scope, receive, send)
                return
            chunks.append(chunk)
            more_body = bool(message.get("more_body", False))

        buffered_body = b"".join(chunks)
        sent_buffered = False

        async def replay_receive():
            nonlocal sent_buffered
            if not sent_buffered:
                sent_buffered = True
                return {"type": "http.request", "body": buffered_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


class RequestContextLoggingMiddleware:
    """Pure ASGI middleware setting request_id, security headers, Server-Timing, and access logs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        raw_headers = scope.get("headers") or []
        req_headers = {k.lower(): v for k, v in raw_headers}
        existing_req_id = (scope.get("state") or {}).get("request_id")
        if existing_req_id:
            req_id = str(existing_req_id)
        else:
            incoming = (req_headers.get(b"x-request-id") or b"").decode("latin-1").strip()
            req_id = incoming if _SAFE_REQ_ID_RE.match(incoming) else str(uuid.uuid4())
        scope.setdefault("state", {})["request_id"] = req_id

        timer, timer_token = start_request_timer()
        start = time.perf_counter()
        captured_status: int | None = None
        request_obj = Request(scope)

        async def wrapped_send(message):
            nonlocal captured_status
            if message.get("type") == "http.response.start":
                captured_status = int(message.get("status", 200))
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = req_id
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
                if settings.is_production:
                    headers.setdefault(
                        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                    )
                if should_expose_server_timing(request_obj, settings):
                    headers["Server-Timing"] = timer.format_server_timing(duration_ms)
            await send(message)

        try:
            await self.app(scope, receive, wrapped_send)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            timings_dict = timer.to_log_dict(duration_ms)
            reset_request_timer(timer_token)
            logger.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": req_id,
                        "method": scope.get("method", ""),
                        "path": scope.get("path", ""),
                        "status_code": captured_status if captured_status is not None else 499,
                        "duration_ms": duration_ms,
                        "timings": timings_dict,
                    }
                ),
                extra={"request_id": req_id},
            )


app.add_middleware(ApiBodyLimitMiddleware, max_bytes=_MAX_API_BODY_BYTES)
app.add_middleware(RequestContextLoggingMiddleware)


# Registered last so CORS wraps outermost around logging, body-limit, and responses.
app.add_middleware(
    EnvironmentAwareCORSMiddleware,
    allow_origins=get_cors_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


# --- Common JSON Error Response Handlers ---
@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    request_id = _get_or_create_request_id(request)
    error_code = (
        "UNAUTHORIZED"
        if exc.status_code == 401
        else (
            "FORBIDDEN"
            if exc.status_code == 403
            else (
                    "NOT_FOUND"
                    if exc.status_code == 404
                    else (
                        "CONFLICT"
                        if exc.status_code == 409
                        else (
                            "UNPROCESSABLE_ENTITY"
                            if exc.status_code == 422
                            else (
                                "TOO_MANY_REQUESTS"
                                if exc.status_code == 429
                                else (
                                    "SERVICE_UNAVAILABLE"
                                    if exc.status_code == 503
                                    else "BAD_REQUEST"
                                )
                            )
                        )
                    )
            )
        )
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": error_code,
            "message": str(exc.detail),
            "request_id": request_id,
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    request_id = _get_or_create_request_id(request)
    sanitized_errors = [
        {k: v for k, v in err.items() if k != "input"}
        for err in exc.errors()
    ]
    logger.warning("Validation error [req_id=%s]: %s", request_id, sanitized_errors)
    err_msgs = [
        f"{'.'.join(str(loc) for loc in err.get('loc', []))}: {err.get('msg')}"
        for err in sanitized_errors
    ]
    summary_msg = "; ".join(err_msgs) if err_msgs else "The request payload failed validation."
    return JSONResponse(
        status_code=422,
        content={
            "error": "VALIDATION_ERROR",
            "message": summary_msg,
            "request_id": request_id,
            "details": jsonable_encoder(sanitized_errors),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    request_id = _get_or_create_request_id(request)
    logger.error("Unhandled server exception [req_id=%s]: %s", request_id, exc, exc_info=True)
    resp = JSONResponse(
        status_code=500,
        content={
            "error": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected server error occurred. Please try again later.",
            "request_id": request_id,
        },
    )
    resp.headers["X-Request-ID"] = request_id
    _apply_security_headers(resp)
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if origin and origin in get_cors_allowed_origins():
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Credentials"] = "true"
        resp.headers.setdefault("Vary", "Origin")
    return resp


# ==============================================================================
# Health & Readiness Check Endpoints
# ==============================================================================

@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "service": "sst-study-platform",
        "time": datetime.now(timezone.utc).isoformat(),
    }


def _check_mongo_readiness() -> tuple[bool, str, bool, str]:
    """
    Synchronous MongoDB ping + lightweight approved-catalogue check executed in the worker threadpool.
    Returns (mongo_ok, mongo_status, catalogue_ok, catalogue_status).
    """
    db = get_mongo_db()
    if db is None:
        return False, "unavailable", False, "unavailable"
    try:
        db.command("ping")
    except Exception:
        return False, "error", False, "unavailable"
    try:
        has_catalogue = db[Collections.NOTES].find_one(
            {"approval_status": "approved"}, {"_id": 1}
        ) is not None
        return True, "ok", has_catalogue, ("ok" if has_catalogue else "empty")
    except Exception:
        return True, "ok", False, "error"


@app.get("/api/health/ready")
async def readiness_check():
    """Deep readiness probe checking MongoDB, Redis, and approved lecture catalogue presence."""
    has_mongo = bool((settings.MONGODB_URI or "").strip())
    mongo_status = "in_memory"
    mongo_ok = True
    catalogue_status = "in_memory"
    catalogue_ok = True

    if settings.is_production or has_mongo:
        mongo_ok, mongo_status, catalogue_ok, catalogue_status = await run_in_threadpool(
            _check_mongo_readiness
        )
    else:
        await run_in_threadpool(ensure_in_memory_seeded)
        catalogue_ok = any(
            n.get("approval_status", "approved") == "approved"
            for n in in_memory_store.notes.values()
        )
        catalogue_status = "ok" if catalogue_ok else "empty"

    redis_status = "in_memory"
    redis_ok = True
    if settings.is_production or is_upstash_configured():
        if not is_upstash_configured():
            redis_ok = False
            redis_status = "unconfigured"
        else:
            try:
                pong = await post_upstash_command_async(["PING"], timeout=3.0)
                if str(pong).upper() == "PONG":
                    redis_status = "ok"
                else:
                    redis_ok = False
                    redis_status = "unexpected_response"
            except Exception:
                redis_ok = False
                redis_status = "unavailable"

    all_ready = mongo_ok and redis_ok and catalogue_ok
    payload = {
        "status": "ready" if all_ready else "degraded",
        "service": "sst-study-platform",
        "checks": {
            "mongodb": mongo_status,
            "redis": redis_status,
            "catalogue": catalogue_status,
        },
        "time": datetime.now(timezone.utc).isoformat(),
    }
    if not all_ready:
        return JSONResponse(status_code=503, content=payload)
    return payload


@app.get("/api/curriculum/config")
async def get_curriculum_config():
    """Exposes non-sensitive curriculum bounds and domain metadata to the frontend."""
    return {
        "total_terms": settings.TOTAL_TERMS,
        "terms_per_year": settings.TERMS_PER_YEAR,
        "academic_start_month": settings.ACADEMIC_START_MONTH,
        "allowed_domain": settings.GOOGLE_ALLOWED_HD or "sst.scaler.com",
        "allow_dev_mock_login": is_dev_mock_login_allowed(),
    }


# ==============================================================================
# Backward-compatibility routes for /data/ paths
# ==============================================================================

@app.get("/data/notes-index.json")
def get_legacy_notes_index(
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool) enforcing term and publication filters for /api/notes."""
    is_elevated = user.get("role") in ("moderator", "admin")
    max_term = None if is_elevated else get_user_max_allowed_term(user)
    return repos.notes.list_notes(max_allowed_term=max_term, include_drafts=False)


@app.get("/data/notes/{note_id}.json", response_model=StudentNoteResponse)
def get_legacy_note_content(
    note_id: str,
    user: dict = Depends(get_current_student),
    repos: RepositoryBundle = Depends(get_repositories),
):
    """Synchronous handler (threadpool) enforcing term, publication rules, and student-safe quiz fields."""
    doc = require_note_access(note_id, user, repos)
    return StudentNoteResponse(**doc)


# Mount domain routers
app.include_router(auth_router)
app.include_router(notes_router)
app.include_router(comments_router)
app.include_router(quizzes_router)
app.include_router(moderation_router)
app.include_router(notifications_router)
app.include_router(content_delivery_router)
app.include_router(annotations_router)
