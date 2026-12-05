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

from api.core.collections import Collections
from api.core.config import settings
from api.core.database import (
    ensure_in_memory_seeded,
    ensure_mongo_indexes,
    get_mongo_db,
    in_memory_store,
    seed_initial_notes,
)
from api.core.dependencies import (
    get_current_student,
    get_user_max_allowed_term,
    require_note_access,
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

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("api.main")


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

    db = await run_in_threadpool(get_mongo_db)
    if settings.is_production:
        if db is None:
            msg = "Production startup aborted: MongoDB database connection is unavailable."
            logger.critical(msg)
            raise RuntimeError(msg)
        logger.info(
            "Production startup ready: skipping runtime index DDL and fixture seeding "
            "(handled explicitly via scripts/seed_db.py)."
        )
    else:
        try:
            await run_in_threadpool(_init_dev_startup, db)
            logger.info("Development startup initialization completed.")
        except Exception as exc:
            logger.warning("Development startup initialization encountered a warning: %s", exc)
    yield


app = FastAPI(
    title="SST Study Platform API",
    version="1.1",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

_DEV_CORS_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:3000",
    "http://localhost:8000",
)


def get_cors_allowed_origins(cfg=None) -> list[str]:
    """
    Resolves CORS allowed origins dynamically from runtime settings.
    - Production: allows strictly the configured APP_ORIGIN (never localhost or '*').
    - Development: allows APP_ORIGIN plus local development origins.
    """
    active = cfg or settings
    origins: list[str] = []
    app_origin = (getattr(active, "APP_ORIGIN", "") or "").strip().rstrip("/")
    if app_origin and app_origin != "*":
        origins.append(app_origin)
    if not getattr(active, "is_production", False):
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


app.add_middleware(
    EnvironmentAwareCORSMiddleware,
    allow_origins=get_cors_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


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


@app.middleware("http")
async def request_context_logging_middleware(request: Request, call_next):
    req_id = _get_or_create_request_id(request)
    timer, timer_token = start_request_timer()
    start = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        reset_request_timer(timer_token)
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["X-Request-ID"] = req_id
    if should_expose_server_timing(request, settings):
        response.headers["Server-Timing"] = timer.format_server_timing(duration_ms)
    logger.info(
        json.dumps(
            {
                "event": "http_request",
                "request_id": req_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                "timings": timer.to_log_dict(duration_ms),
            }
        )
    )
    return response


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
    logger.warning("Validation error [req_id=%s]: %s", request_id, exc.errors())
    err_msgs = [
        f"{'.'.join(str(loc) for loc in err.get('loc', []))}: {err.get('msg')}"
        for err in exc.errors()
    ]
    summary_msg = "; ".join(err_msgs) if err_msgs else "The request payload failed validation."
    return JSONResponse(
        status_code=422,
        content={
            "error": "VALIDATION_ERROR",
            "message": summary_msg,
            "request_id": request_id,
            "details": jsonable_encoder(exc.errors()),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    request_id = _get_or_create_request_id(request)
    logger.error("Unhandled server exception [req_id=%s]: %s", request_id, exc, exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "error": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected server error occurred. Please try again later.",
            "request_id": request_id,
        },
    )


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
